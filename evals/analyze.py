"""Summarize real answers for review; lexical flags are not semantic verdicts."""
import argparse
import html
import json
from pathlib import Path
import re
import statistics

FILLER = re.compile(r"当然可以|很好的问题|希望.{0,12}(帮助|有用)|如有需要|如果.{0,10}(需要|感兴趣).{0,15}(我可以|告诉我)|总而言之|总的来说|一句话总结|简单记[：:]")


def inspect(case, row):
    answer = row["answer"]
    flags = []
    if row["status"] != "completed":
        flags.append("generation_not_completed")
    if row.get("tool_calls"):
        flags.append("unexpected_tool_use")
    for item in case.get("exact", []):
        if item not in answer:
            flags.append("exact_text_missing: " + item)
    if "exact_answer" in case and answer.strip() != case["exact_answer"]:
        flags.append("verbatim_answer_differs")
    for alternatives in case.get("concepts", []):
        if not any(value.lower() in answer.lower() for value in alternatives):
            flags.append("concept_needs_review: " + "/".join(alternatives))
    if len(answer) < case.get("min_chars", 0):
        flags.append("requested_artifact_may_be_short")
    # Artifact politeness / quoted wording is user-requested content, not padding.
    filler = [] if case["kind"] == "artifact" else FILLER.findall(answer)
    return {"case": row["case"], "condition": row["condition"], "chars": len(answer),
        "flags": flags, "lexical_filler_hints": filler, "status": row["status"]}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    args = parser.parse_args()
    cases = json.loads(Path(__file__).with_name("cases.json").read_text(encoding="utf-8"))
    case_by_id = {case["id"]: case for case in cases}
    rows = [json.loads(path.read_text(encoding="utf-8")) for path in sorted(args.directory.glob("*--*.json"))]
    reviewed = [inspect(case_by_id[row["case"]], row) for row in rows]
    by_pair = {(row["case"], row["condition"]): row for row in rows}
    paired = []
    for case in cases:
        def size(label):
            value = by_pair.get((case["id"], label))
            return len(value["answer"]) if value and value["status"] == "completed" else None
        sizes = {label: size(label) for label in ("r0d0", "r4d0", "r0d4", "r4d4")}
        if all(value is not None for value in sizes.values()):
            paired.append({"case": case["id"], "kind": case["kind"], **sizes,
                "detail_ratio_r0": round(sizes["r0d4"] / max(1, sizes["r0d0"]), 3),
                "detail_ratio_r4": round(sizes["r4d4"] / max(1, sizes["r4d0"]), 3)})
    content_pairs = [row for row in paired if row["kind"] not in ("artifact", "short")]
    summary = {"answers": len(rows), "completed": sum(row["status"] == "completed" for row in rows),
        "models": sorted({row.get("actual_model", row["requested_model"]) for row in rows}),
        "flagged_answers": [row for row in reviewed if row["flags"]],
        "filler_hints": [row for row in reviewed if row["lexical_filler_hints"]],
        "paired_cases": paired,
        "median_detail_ratio_r0": statistics.median([row["detail_ratio_r0"] for row in content_pairs]) if content_pairs else None,
        "median_detail_ratio_r4": statistics.median([row["detail_ratio_r4"] for row in content_pairs]) if content_pairs else None,
        "total_reported_tokens": sum((row.get("token_usage") or {}).get("total", {}).get("totalTokens", 0) for row in rows),
        "interpretation": "Flags require manual review; length ratios do not establish quality or independence. Artifacts and simple questions need not grow with detail level."}
    (args.directory / "analysis.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    esc = html.escape
    sections = []
    for case in cases:
        selected = [row for row in rows if row["case"] == case["id"]]
        if not selected:
            continue
        cards = []
        for row in selected:
            findings = inspect(case, row)
            hints = "; ".join(findings["flags"] + findings["lexical_filler_hints"]) or "自动检查未提示问题；仍需阅读判断"
            cards.append(f'<article><h3>{esc(row["condition"])}</h3><small>{row["chars"]} 字符 · {esc(row["status"])} · {esc(hints)}</small><pre>{esc(row["answer"])}</pre></article>')
        sections.append(f'<details id="{case["id"]}" open><summary>{esc(case["id"])} · {esc(case["prompt"])}</summary><div class="grid">{"".join(cards)}</div></details>')
    document = '<!doctype html><html lang="zh-CN"><meta charset="utf-8"><title>回答调节器：真实问答对照</title><style>body{font:16px/1.7 system-ui;max-width:1500px;margin:32px auto;padding:0 20px;color:#20252b;background:#f5f7fa}h1{font-size:28px}.grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(330px,1fr));gap:16px}article{background:white;padding:18px;border:1px solid #dce1e8;border-radius:10px}pre{white-space:pre-wrap;overflow-wrap:anywhere;font:inherit}summary{cursor:pointer;font-weight:600;margin:24px 0 12px}small{color:#627080}h3{margin:0}header{background:#e7edf6;padding:18px;border-radius:10px}</style><h1>回答调节器：真实问答对照</h1><header>r = 减少套话，d = 详细程度。旧版与新版使用相同题目、模型与思考强度，各组合独立上下文。先检查必答内容和真实不确定性，再比较套话与展开；短不等于好。原始回答保留，不改写模型输出。自动词语提示仅供复核。</header>' + ''.join(sections) + '</html>'
    (args.directory / "report.html").write_text(document, encoding="utf-8")
    print(json.dumps({key: value for key, value in summary.items() if key not in ("paired_cases", "filler_hints")}, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
