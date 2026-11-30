"""Real, isolated Codex Q&A. Opt in explicitly; uses the signed-in account's quota."""
from __future__ import annotations

import argparse
from concurrent.futures import ThreadPoolExecutor, as_completed
from contextlib import contextmanager
import hashlib
import json
import os
from pathlib import Path
import queue
import shutil
import subprocess
import sys
import tempfile
import threading
import time

PLUGIN = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PLUGIN))
from core import DEFAULTS, policy

BASE = "你是帮助用户的中文助手。准确回答当前问题，遵守用户要求的格式。题目都是静态样例，无需检索，不执行命令或读取文件。"


class Client:
    def __init__(self, home: Path, log: Path):
        self.pending = {}
        self.events = queue.Queue()
        self.sequence = 0
        self.lock = threading.Lock()
        self.stderr = log.open("w", encoding="utf-8")
        self.proc = subprocess.Popen([shutil.which("codex"), "app-server", "--stdio"],
            cwd=home, env={**os.environ, "CODEX_HOME": str(home)}, stdin=subprocess.PIPE,
            stdout=subprocess.PIPE, stderr=self.stderr, text=True, encoding="utf-8",
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        threading.Thread(target=self._read, daemon=True).start()
        try:
            self.call("initialize", {"clientInfo": {"name": "response_tuner_eval", "version": "0.5.0"},
                "capabilities": {"experimentalApi": True}})
            self.send({"method": "initialized"})
        except Exception:
            self.close()
            raise

    def send(self, value):
        with self.lock:
            self.proc.stdin.write(json.dumps(value, ensure_ascii=False) + "\n")
            self.proc.stdin.flush()

    def _read(self):
        for line in self.proc.stdout:
            try:
                event = json.loads(line)
            except json.JSONDecodeError:
                continue
            waiter = self.pending.get(event.get("id")) if "method" not in event else None
            if waiter is not None:
                waiter.put(event)
            else:
                self.events.put(event)

    def call(self, method, params, timeout=60):
        with self.lock:
            self.sequence += 1
            request_id = self.sequence
            response = queue.Queue()
            self.pending[request_id] = response
        self.send({"id": request_id, "method": method, "params": params})
        try:
            result = response.get(timeout=timeout)
            if "error" in result:
                raise RuntimeError(str(result["error"]))
            return result["result"]
        finally:
            self.pending.pop(request_id, None)

    def close(self):
        self.proc.stdin.close()
        try:
            self.proc.wait(timeout=10)
        except subprocess.TimeoutExpired:
            self.proc.terminate()
            self.proc.wait(timeout=10)
        self.proc.stdout.close()
        self.stderr.close()


@contextmanager
def isolated_home(account_home: Path):
    # Credentials stay in the account's temporary area, never in an output report.
    parent = account_home / ".tmp"
    parent.mkdir(parents=True, exist_ok=True)
    home = Path(tempfile.mkdtemp(prefix="response-tuner-eval-", dir=parent)).resolve()
    auth = home / "auth.json"
    original = account_home / "auth.json"
    if not original.is_file():
        raise RuntimeError("This runner needs an existing Codex auth.json; it never asks for or prints a token.")
    try:
        shutil.copyfile(original, auth)
        (home / "config.toml").write_text(
            'cli_auth_credentials_store = "file"\nweb_search = "disabled"\n'
            '[features]\napps = false\nplugins = false\nremote_plugin = false\n'
            'shell_tool = false\nunified_exec = false\nshell_snapshot = false\n'
            'skill_search = false\nskip_host_skill_discovery = true\n', encoding="utf-8")
        yield home
    finally:
        # Only remove the exact temporary credential, not the account or whole directory.
        if auth.parent.resolve() != home or not home.is_relative_to(parent.resolve()):
            raise RuntimeError("Unexpected temporary credential path")
        auth.unlink(missing_ok=True)


def answer_one(home, output, case, label, instructions, model, effort):
    key = case["id"] + "--" + label
    target = output / (key + ".json")
    prompt_hash = hashlib.sha256((BASE + instructions + case["prompt"] + model + effort).encode()).hexdigest()
    if target.exists():
        cached = json.loads(target.read_text(encoding="utf-8"))
        if cached.get("prompt_hash") == prompt_hash and cached.get("status") == "completed":
            return cached
    client = Client(home, output / (key + ".log"))
    started = time.monotonic()
    record = {"case": case["id"], "condition": label, "requested_model": model, "effort": effort,
        "prompt": case["prompt"], "policy": instructions, "base_instructions": BASE,
        "prompt_hash": prompt_hash, "method": "isolated ephemeral Codex app-server; policy supplied as developer instructions",
        "tool_calls": [], "answer": "", "status": "pending"}
    try:
        thread = client.call("thread/start", {"cwd": str(home), "ephemeral": True, "model": model,
            "approvalPolicy": "never", "sandbox": "read-only", "baseInstructions": BASE,
            "developerInstructions": instructions, "config": {"web_search": "disabled", "features": {"shell_tool": False, "unified_exec": False, "plugins": False}}})
        record["thread_id"] = thread["thread"]["id"]
        record["actual_model"] = thread.get("model", model)
        turn = client.call("turn/start", {"threadId": record["thread_id"], "effort": effort,
            "input": [{"type": "text", "text": case["prompt"]}]})
        turn_id = turn["turn"]["id"]
        deadline = time.monotonic() + 180
        while time.monotonic() < deadline:
            event = client.events.get(timeout=max(.1, deadline - time.monotonic()))
            method, params = event.get("method"), event.get("params", {})
            if "id" in event and method:
                client.send({"id": event["id"], "error": {"code": -32000, "message": "Evaluation does not authorize tools or approvals."}})
                record["tool_calls"].append(method)
            if method == "thread/tokenUsage/updated":
                record["token_usage"] = params.get("tokenUsage")
            if method == "item/completed":
                item = params.get("item", {})
                if item.get("type") == "agentMessage":
                    record["answer"] = item.get("text", "")
                elif item.get("type") in ("commandExecution", "mcpToolCall", "webSearch", "dynamicToolCall"):
                    record["tool_calls"].append(item.get("type"))
            if method == "turn/completed" and params.get("turn", {}).get("id") == turn_id:
                record["status"] = params["turn"]["status"]
                record["error"] = params["turn"].get("error")
                break
        else:
            record["status"] = "timeout"
    except Exception as exc:
        record["status"] = "error"
        record["error"] = str(exc)
    finally:
        client.close()
        record["seconds"] = round(time.monotonic() - started, 2)
        record["chars"] = len(record["answer"])
        target.write_text(json.dumps(record, ensure_ascii=False, indent=2), encoding="utf-8")
    return record


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--account-home", type=Path, default=Path(os.environ.get("CODEX_HOME", str(Path.home() / ".codex"))))
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--model")
    parser.add_argument("--effort", default="medium")
    parser.add_argument("--workers", type=int, choices=range(1, 5), default=3)
    parser.add_argument("--cases", default="", help="Comma-separated case IDs; empty means all 20")
    parser.add_argument("--conditions", default="r0d0,r4d0,r0d4,r4d4,new-r3d2")
    parser.add_argument("--baseline", type=Path, help="Frozen old policies.json; enables old-r3d2")
    parser.add_argument("--inspect", action="store_true", help="List available models without generating answers")
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=True)
    cases = json.loads((PLUGIN / "evals/cases.json").read_text(encoding="utf-8"))
    if args.cases:
        ids = set(args.cases.split(","))
        cases = [case for case in cases if case["id"] in ids]
        if {case["id"] for case in cases} != ids:
            raise ValueError("Unknown case ID")
    conditions = {}
    for name in args.conditions.split(","):
        if name == "off":
            conditions[name] = ""
        elif name == "old-r3d2":
            if not args.baseline:
                raise ValueError("old-r3d2 needs --baseline")
            conditions[name] = json.loads(args.baseline.read_text(encoding="utf-8"))["policies_inline"]["r3d2"]
        else:
            pair = name.removeprefix("new-")
            if len(pair) != 4 or pair[0] != "r" or pair[2] != "d" or pair[1] not in "01234" or pair[3] not in "01234":
                raise ValueError("Invalid condition")
            conditions[name] = policy(DEFAULTS | {"defense_reduction": int(pair[1]), "detail_level": int(pair[3]), "notes_destination": "文末附注"})
    with isolated_home(args.account_home.resolve()) as home:
        if args.inspect:
            client = Client(home, args.output / "inspect.log")
            try:
                data, cursor = [], None
                while True:
                    result = client.call("model/list", {"limit": 100, "cursor": cursor})
                    data.extend(result["data"])
                    cursor = result.get("nextCursor")
                    if not cursor:
                        break
                clean = [{k: model.get(k) for k in ("id", "model", "displayName", "isDefault", "defaultReasoningEffort", "supportedReasoningEfforts")} for model in data]
                (args.output / "models.json").write_text(json.dumps(clean, ensure_ascii=False, indent=2), encoding="utf-8")
                print(json.dumps(clean, ensure_ascii=False), flush=True)
            finally:
                client.close()
            return
        if not args.model:
            raise ValueError("Choose a model explicitly after --inspect")
        jobs = [(case, name, instructions) for case in cases for name, instructions in conditions.items()]
        # Different question/setting pairs have separate ephemeral contexts.
        with ThreadPoolExecutor(max_workers=args.workers) as pool:
            futures = [pool.submit(answer_one, home, args.output, case, name, instructions, args.model, args.effort) for case, name, instructions in jobs]
            completed = []
            for future in as_completed(futures):
                record = future.result()
                completed.append(record)
                print(json.dumps({k: record[k] for k in ("case", "condition", "status", "chars", "seconds")}, ensure_ascii=False), flush=True)
        summary = {"model": args.model, "effort": args.effort, "cases": len(cases), "conditions": list(conditions),
            "completed": sum(r["status"] == "completed" for r in completed), "total": len(completed),
            "limits": "Controlled policy Q&A; not proof of native hook loading, UI behavior, cross-model quality or token savings."}
        (args.output / "run-summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
        print(json.dumps(summary, ensure_ascii=False), flush=True)


if __name__ == "__main__":
    main()
