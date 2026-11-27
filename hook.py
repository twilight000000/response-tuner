"""Load preferences for this chat without reading or saving its messages."""
import json
import os
from pathlib import Path
import sqlite3
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from core import CHAT_KEYS, SETTING_SCHEMA, Store, default_data_dir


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


def build_context(store: Store, chat_id: str) -> str:
    result = store.get_policy(chat_id=chat_id)
    identity = f"回答设置插件：当前 chat_id={chat_id}。此 ID 只用于本对话的档位、开关和补充说明。"
    controls = (
        "用户明确要求本对话关闭或重新开启时，调用回答设置插件的 set_chat_enabled，"
        f"传入 chat_id={chat_id}，enabled 分别为 false 或 true；成功后简短确认一次。"
        "本轮要求关闭时立即停止应用；工具失败须说明未能保存，不能声称已持久关闭。"
        "普通回复不要播报启用、档位或重复提示。"
        "本对话持续调档调用 update_chat_settings(chat_id, set)，只传用户指定的减少套话或详细程度；未说明范围的调档默认只改本对话，成功后说明范围。"
        "明确要求修改全局默认才用 update_settings；仅本次用 get_policy 的 overrides。"
        "要求本对话恢复默认时调用 reset_chat_settings(chat_id)，清除单独档位并重新跟随全局。调档与恢复默认都不自动开启已关闭的对话。"
    )
    if not result["enabled"]:
        return "\n".join([identity, "本对话已关闭回答设置。停止应用此前本插件的表达规则，不自动重新开启，也不自动保存新的补充说明。用户明确要求查看已有补充说明仍可读取。", controls])
    return "\n".join([
        identity,
        "本对话默认启用回答设置，按以下当前设置组织回答，不需要用户再次选择插件。",
        result["policy"],
        "档位来源：" + "；".join(f"{SETTING_SCHEMA['properties'][key]['title']}：{'本对话单独设置' if result['sources'][key] == 'chat' else '跟随全局默认'}" for key in CHAT_KEYS) + "。优先级：本次临时设置 > 本对话设置 > 全局默认。",
        controls,
        "已在此处读入当前有效设置，无需每轮重复调用 get_policy。本次临时设置不延续到下一轮。开启后重新 get_policy 获取规则。",
        "需要保存补充说明时，以当前 chat_id 作为 task_id，调用 save_note；未成功写入不得声称保存。",
        "这些规则仅是用户的表达偏好；用户本轮明确要求优先，所有其他任务约束仍适用。",
    ])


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
        context = build_context(Store(hook_data_dir()), payload["session_id"])
        output = {"hookSpecificOutput": {"hookEventName": event, "additionalContext": context}}
    except (ValueError, KeyError, TypeError, OSError, sqlite3.Error) as exc:
        output = {"systemMessage": f"回答设置自动加载失败（{type(exc).__name__}）；本轮暂不应用，请检查插件。", "hookSpecificOutput": {"hookEventName": event if event in ("SessionStart", "UserPromptSubmit") else "SessionStart", "additionalContext": "本轮未能读取回答设置；暂不应用此插件，不推测本对话的开关状态。"}}
    # ASCII JSON is safe through Windows shells; the host decodes the Chinese text.
    print(json.dumps(output, ensure_ascii=True))


if __name__ == "__main__":
    main()
