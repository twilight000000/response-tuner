"""Offline Windows installer backend, executed only by the bundled Python."""
import base64
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tomllib
import uuid

from core import default_data_dir, installation_config_path
from install_location import select_data_directory, windows_candidates


def run(command):
    result = subprocess.run(command, capture_output=True, text=True, encoding="utf-8", errors="replace",
                            timeout=120, creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0)
    if result.returncode:
        raise RuntimeError((result.stderr or result.stdout or "Command failed").strip())
    return result.stdout.strip()


def find_codex():
    powershell = Path(os.environ["SystemRoot"]) / "System32/WindowsPowerShell/v1.0/powershell.exe"
    script = "[Console]::OutputEncoding=[Text.UTF8Encoding]::new(); Get-AppxPackage OpenAI.Codex | ForEach-Object { Join-Path $_.InstallLocation 'app/resources/codex.exe' }"
    locations = run([str(powershell), "-NoProfile", "-Command", script]).splitlines()
    command = shutil.which("codex.exe")
    if command:
        locations.append(command)
    for value in locations:
        path = Path(value.strip())
        if path.is_file():
            run([str(path), "plugin", "marketplace", "add", "--help"])
            return path
    raise RuntimeError("未找到支持插件的 Codex。请先安装或更新 Windows 版 Codex，再运行本安装包。")


def choose_directory():
    config = installation_config_path()
    if os.environ.get("RESPONSE_TUNER_DATA_DIR"):
        chosen = default_data_dir()
        if config.exists():
            saved = json.loads(config.read_text(encoding="utf-8-sig")).get("data_directory")
            if saved and Path(saved).resolve() != chosen and (Path(saved) / "state.sqlite3").exists():
                raise ValueError("环境变量与已有数据库位置冲突，请保留原数据位置后重试。")
        return chosen
    if config.exists():
        return default_data_dir()
    return select_data_directory(windows_candidates(), [config.parent / "data/response-tuner", default_data_dir()])


def hook_command(python, hook):
    # Encoded PowerShell avoids cmd.exe expansion of %, &, and non-ASCII paths.
    quote = lambda value: "'" + str(value).replace("'", "''") + "'"
    script = "& " + quote(python) + " -X utf8 " + quote(hook) + "; exit $LASTEXITCODE"
    return "powershell.exe -NoProfile -NonInteractive -EncodedCommand " + base64.b64encode(script.encode("utf-16-le")).decode("ascii")


def register(codex, destination):
    prefix = [str(codex), "plugin"]
    listing = json.loads(run(prefix + ["marketplace", "list", "--json"]))
    previous = next((item["root"] for item in listing["marketplaces"] if item["name"] == "response-tuner"), None)
    previous_source = previous
    host_config = installation_config_path().with_name("config.toml")
    if previous and host_config.exists():
        saved = tomllib.loads(host_config.read_text(encoding="utf-8-sig")).get("marketplaces", {}).get("response-tuner", {})
        previous_source = saved.get("source", previous)
    switch = previous and Path(previous).resolve() != destination.resolve()
    if switch:
        run(prefix + ["marketplace", "remove", "response-tuner", "--json"])
    try:
        run(prefix + ["marketplace", "add", str(destination), "--json"])
        return json.loads(run(prefix + ["add", "response-tuner@response-tuner", "--json"]))
    except Exception as original:
        if switch:
            # Restore a usable old source if registering this release fails.
            try:
                run(prefix + ["marketplace", "remove", "response-tuner", "--json"])
            except Exception:
                pass
            try:
                run(prefix + ["marketplace", "add", previous_source, "--json"])
                run(prefix + ["add", "response-tuner@response-tuner", "--json"])
            except Exception as restore:
                raise RuntimeError(str(original) + "\n恢复旧插件源也失败：" + str(restore)) from original
        raise


def install(bundle, report_path):
    codex = find_codex()  # Fail before deployment when the host cannot install plugins.
    data = choose_directory()
    config = installation_config_path()
    manifest = json.loads((bundle / "payload-manifest.json").read_text(encoding="utf-8"))
    for name, digest in manifest["files"].items():
        path = (bundle / name).resolve()
        if not path.is_relative_to(bundle.resolve()) or hashlib.sha256(path.read_bytes()).hexdigest() != digest:
            raise ValueError("安装包文件校验失败：" + name)
    version = json.loads((bundle / "plugin/.codex-plugin/plugin.json").read_text(encoding="utf-8"))["version"]
    fingerprint = hashlib.sha256((bundle / "payload-manifest.json").read_bytes()).hexdigest()[:12]
    destination = data / "application" / (version + "-" + fingerprint)
    marker = destination / "payload-manifest.json"
    if destination.exists():
        if not marker.is_file() or marker.read_bytes() != (bundle / "payload-manifest.json").read_bytes():
            raise ValueError("安装目录已有其他内容，已保留原文件：" + str(destination))
        for name, digest in manifest["files"].items():
            if name in {"plugin/mcp.json", "plugin/.mcp.json", "plugin/hooks/hooks.json"}:
                continue
            target = destination / name
            if not target.is_file() or hashlib.sha256(target.read_bytes()).hexdigest() != digest:
                raise ValueError("已安装文件已改变，原文件已保留：" + str(target))
    else:
        destination.parent.mkdir(parents=True, exist_ok=True)
        staging = destination.with_name(destination.name + ".partial-" + uuid.uuid4().hex)
        try:
            shutil.copytree(bundle, staging)
            staging.rename(destination)
        finally:
            if staging.exists() and staging.parent.resolve() == destination.parent.resolve():
                shutil.rmtree(staging)
    python = destination / "runtime/python.exe"
    plugin = destination / "plugin"
    run([str(python), "-X", "utf8", "-c", "import mcp,sqlite3,core; print('ok')"])
    connection = {"mcpServers": {"response-tuner": {"command": str(python), "args": ["-X", "utf8", str(plugin / "server.py")], "cwd": str(plugin)}}}
    for name in ["mcp.json", ".mcp.json"]:
        (plugin / name).write_text(json.dumps(connection, ensure_ascii=False, indent=2), encoding="utf-8")
    hooks = json.loads((plugin / "hooks/hooks.json").read_text(encoding="utf-8"))
    for groups in hooks["hooks"].values():
        for group in groups:
            for entry in group["hooks"]:
                entry["command"] = hook_command(python, plugin / "hook.py")
    (plugin / "hooks/hooks.json").write_text(json.dumps(hooks, ensure_ascii=False, indent=2), encoding="utf-8")
    marketplace = destination / ".agents/plugins/marketplace.json"
    marketplace.parent.mkdir(parents=True, exist_ok=True)
    marketplace.write_text(json.dumps({"name": "response-tuner", "interface": {"displayName": "Response Tuner · 回答调节器"}, "plugins": [{"name": "response-tuner", "source": {"source": "local", "path": "./plugin"}, "policy": {"installation": "AVAILABLE", "authentication": "ON_INSTALL"}, "category": "Productivity"}]}, ensure_ascii=False, indent=2), encoding="utf-8")
    config.parent.mkdir(parents=True, exist_ok=True)
    # Only this plugin's small location file changes; database and notes are never copied or rewritten.
    if not config.exists() or json.loads(config.read_text(encoding="utf-8-sig"))["data_directory"] != str(data):
        temporary = config.with_suffix("." + uuid.uuid4().hex + ".tmp")
        temporary.write_text(json.dumps({"data_directory": str(data)}, ensure_ascii=False), encoding="utf-8")
        os.replace(temporary, config)
    registered = register(codex, destination)
    report = {"version": version, "data_directory": str(data), "application_directory": str(destination), "codex": str(codex), "registration": registered, "requires_hook_trust": True}
    Path(report_path).write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print("安装完成。数据目录：" + str(data) + "\n请重启 Codex，在 设置 → Hooks 中审阅并信任 SessionStart 和 UserPromptSubmit 两个钩子。")


if __name__ == "__main__":
    try:
        install(Path(__file__).resolve().parent.parent, sys.argv[1])
    except Exception as exc:
        print(str(exc), file=sys.stderr)
        sys.exit(1)
