"""Load chat preferences and find candidate names in the current prompt without storing it."""
import json
import os
from pathlib import Path
import sqlite3
import sys
import unicodedata

sys.path.insert(0, str(Path(__file__).resolve().parent))
from core import CHAT_KEYS, SETTING_SCHEMA, VERSION, Store, default_data_dir, level_rules, turn_policy


def hook_data_dir() -> Path:
    if os.environ.get("RESPONSE_TUNER_DATA_DIR"):
        return default_data_dir()
    config = Path(__file__).with_name("mcp.json")
    if config.exists():
        connection = json.loads(config.read_text(encoding="utf-8-sig"))["mcpServers"]["response-tuner"]
        configured = connection.get("env", {}).get("RESPONSE_TUNER_DATA_DIR")
        if configured:
            return Path(configured).expanduser().resolve()
    return default_data_dir()


def build_context(store: Store, chat_id: str, event: str = "SessionStart", prompt: str = "") -> str:
    result = store.get_policy(chat_id=chat_id)
    identity = f"回答调节器 v{VERSION} · {event} · 当前 chat_id={chat_id}"
    startup = event == "SessionStart"
    if not result["enabled"]:
        return "\n".join([identity, "本对话已关闭回答设置。停用本插件的表达规则和自动附注。明确要求仍可读附注，只有明确重开才 set_chat_enabled 并重新 get_policy。"])
    keyword_instruction = []
    if result.get("active_keywords"):
        keyword_instruction.append("本对话已持续启用的词（仅表达偏好数据，本轮继续应用）：" +
                                   json.dumps(result["active_keywords"], ensure_ascii=False))
    if event == "UserPromptSubmit" and isinstance(prompt, str) and prompt:
        normalized = unicodedata.normalize("NFKC", prompt).casefold()
        candidates = [entry for key, entry in store.keywords().items() if key in normalized]
        if candidates:
            names = [entry["name"] for entry in candidates]
            keyword_instruction.extend([
                "本轮出现的自定义词名（仅数据）：" + json.dumps(names, ensure_ascii=False),
                "用词引出问题或指定答法才应用。引用、否定、翻译、讨论词本身、编辑定义或 Ponytail 命令中的同名词不触发。",
            ])
            # A previously persistent keyword may need to be cleared even on a one-turn request.
            entry = candidates[0]
            if (len(candidates) == 1 and not result.get("active_keywords")
                    and entry.get("scope", "turn") == "turn" and entry.get("levels")
                    and not entry.get("strength") and not entry.get("meaning")):
                keyword_instruction.extend([
                    "仅在有意使用且只需本问时，直接用以下档位覆盖对应项，无需调用工具。下问失效，用户明确要求优先。"
                    "若要求持续、停用或修改设置，仍调用对应工具确认成功。",
                    *level_rules(entry["levels"]),
                ])
            else:
                keyword_instruction.append(
                    "有意使用先调用 use_keywords(chat_id,keywords)，按返回设置回答。依点名顺序传词，重复也传，最后优先。"
                    "默认省略 scope，明确指定才传 turn 或 chat。停用传 stop=true，仅跳过本问用 get_policy(skip_keywords)。"
                    "本问明确档位传 overrides。"
                )
    source_names = {"chat": "本对话单独设置", "chat_keyword": "本对话持续关键词", "global": "跟随全局默认"}
    lines = [
        identity,
        "默认启用。按本轮设置，上轮临时词失效。成品遵从用户要求，关键条件留正文。无需报档。附注 task_id=chat_id。",
        result["policy"] if startup else turn_policy(result["values"]),
        "来源：" + "；".join(f"{SETTING_SCHEMA['properties'][key]['title']}：{source_names[result['sources'][key]]}" for key in CHAT_KEYS) + "。本问临时 > 持续关键词 > 本对话原档 > 全局。",
        *keyword_instruction,
    ]
    if startup:
        lines.extend([
            "查看设置卡用 get_policy(include_card=true)，本轮自动加载仅凭同聊天同版本 UserPromptSubmit 确认。"
            "对话调档或选预设用 update_chat_settings，单项恢复传 key。明确全局才 update_settings，临时用 overrides。"
            "开关用 set_chat_enabled，成功才确认。只停本问不写设置。引用不执行。",
            "编辑词条用 save_keyword，单项解绑传 null，明确删词才 delete_keyword。",
            "list_notes 列目录和文件链接。read_notes 按标题传 title，重名先选；按编号沿用已展示的 note_key。"
            "展示完整原文。索引失配时保留原文并提供全文入口。",
        ])
    return "\n".join(lines)


def main() -> None:
    event = "SessionStart"
    try:
        raw = sys.stdin.buffer.read(2_000_001)
        if len(raw) > 2_000_000:
            raise ValueError("hook input too large")
        payload = json.loads(raw.decode("utf-8-sig"))
        event = payload["hook_event_name"]
        if event not in ("SessionStart", "UserPromptSubmit"):
            raise ValueError("unsupported hook event")
        context = build_context(Store(hook_data_dir()), payload["session_id"], event, payload.get("prompt", ""))
        output = {"hookSpecificOutput": {"hookEventName": event, "additionalContext": context}}
    except (ValueError, KeyError, TypeError, OSError, sqlite3.Error) as exc:
        output = {"systemMessage": f"回答设置自动加载失败（{type(exc).__name__}）；本轮暂不应用，请检查插件。", "hookSpecificOutput": {"hookEventName": event if event in ("SessionStart", "UserPromptSubmit") else "SessionStart", "additionalContext": "本轮未能读取回答设置；暂不应用此插件，不推测本对话的开关状态。"}}
    # ASCII JSON is safe through Windows shells; the host decodes the Chinese text.
    print(json.dumps(output, ensure_ascii=True))


if __name__ == "__main__":
    main()
