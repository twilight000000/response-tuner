"""Exercise the real stdio protocol in an isolated, temporary data directory."""
import asyncio
import json
import os
import shutil
from pathlib import Path
import sys
import tempfile

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client


async def check():
    with tempfile.TemporaryDirectory() as root:
        plugin = Path(__file__).resolve().parents[1]
        connection = json.loads((plugin / ".mcp.json").read_text(encoding="utf-8"))["mcpServers"]["response-tuner"]
        params = StdioServerParameters(command=shutil.which(connection["command"]) or connection["command"], args=connection["args"], cwd=str((plugin / connection.get("cwd", ".")).resolve()), env={**os.environ, **connection.get("env", {}), "RESPONSE_TUNER_DATA_DIR": root, "RESPONSE_TUNER_PYTHON": sys.executable})
        async with stdio_client(params) as (read, write):
            async with ClientSession(read, write) as session:
                initialized = await session.initialize()
                assert initialized.capabilities.experimental["openai/settings"]["readTool"] == "read_settings"
                listed = await session.list_tools()
                assert {t.name for t in listed.tools} == {"read_settings", "update_settings", "get_policy", "update_chat_settings", "reset_chat_settings", "set_chat_enabled", "save_note", "read_notes", "list_notes"}
                initial = await session.call_tool("read_settings", {})
                assert initial.structuredContent["values"]["detail_level"] == 3
                card = await session.call_tool("get_policy", {"chat_id": "smoke_a", "include_card": True})
                assert card.structuredContent["card"]["mcp_version"] == initialized.serverInfo.version
                assert card.structuredContent["card"]["turn_hook_status"] == "unverified"
                assert not card.structuredContent["card"]["notes_file_exists"]
                assert not Path(root, "state.sqlite3").exists()
                for invalid in ({"chat_id": "smoke_a"}, {"chat_id": "smoke_a", "preset": "未知"}):
                    assert (await session.call_tool("update_chat_settings", invalid)).isError
                assert not Path(root, "state.sqlite3").exists()
                named_preset = await session.call_tool("update_chat_settings", {"chat_id": "smoke_a", "preset": "快速看"})
                assert named_preset.structuredContent["chat_overrides"] == {"defense_reduction": 3, "detail_level": 0}
                tuned = await session.call_tool("update_chat_settings", {"chat_id": "smoke_a", "preset": "深入讲", "set": {"defense_reduction": 1}})
                assert tuned.structuredContent["chat_overrides"] == {"defense_reduction": 1, "detail_level": 4}
                assert (await session.call_tool("reset_chat_settings", {"chat_id": "smoke_a", "key": "typo"})).isError
                single_reset = await session.call_tool("reset_chat_settings", {"chat_id": "smoke_a", "key": "detail_level"})
                assert single_reset.structuredContent["chat_overrides"] == {"defense_reduction": 1}
                changed = await session.call_tool("update_settings", {"set": {"defense_reduction": 4}})
                assert changed.structuredContent["values"]["detail_level"] == 3
                policy = await session.call_tool("get_policy", {"chat_id": "smoke_a", "overrides": {"detail_level": 4}})
                assert "详细程度 4/4" in policy.structuredContent["policy"]
                chat_a = await session.call_tool("update_chat_settings", {"chat_id": "smoke_a", "set": {"defense_reduction": 0, "detail_level": 2}})
                assert chat_a.structuredContent["values"]["detail_level"] == 2
                await session.call_tool("update_chat_settings", {"chat_id": "smoke_b", "set": {"detail_level": 4}})
                same_a = await session.call_tool("get_policy", {"chat_id": "smoke_a"})
                assert same_a.structuredContent["values"]["detail_level"] == 2
                reset_a = await session.call_tool("reset_chat_settings", {"chat_id": "smoke_a"})
                assert reset_a.structuredContent["chat_overrides"] == {} and reset_a.structuredContent["values"]["detail_level"] == 3
                same_b = await session.call_tool("get_policy", {"chat_id": "smoke_b"})
                assert same_b.structuredContent["values"]["detail_level"] == 4
                invalid_chat = await session.call_tool("update_chat_settings", {"chat_id": "smoke_b", "set": {"detail_level": True}})
                assert invalid_chat.isError
                closed = await session.call_tool("set_chat_enabled", {"chat_id": "smoke_a", "enabled": False})
                assert not closed.structuredContent["enabled"]
                disabled = await session.call_tool("get_policy", {"chat_id": "smoke_a", "overrides": {"detail_level": 0}})
                assert not disabled.structuredContent["enabled"] and disabled.structuredContent["policy"] == ""
                another = await session.call_tool("get_policy", {"chat_id": "smoke_b"})
                assert another.structuredContent["enabled"]
                reopened = await session.call_tool("set_chat_enabled", {"chat_id": "smoke_a", "enabled": True})
                assert reopened.structuredContent["enabled"]
                bad = await session.call_tool("update_settings", {"set": {"detail_level": 8}})
                assert bad.isError
                note = await session.call_tool("save_note", {"task_id": "smoke", "note_key": "scope", "title": "非关键补充", "content": "这是一条测试附注。"})
                assert note.structuredContent["written"]
                read_back = await session.call_tool("read_notes", {"task_id": "smoke"})
                assert "测试附注" in read_back.structuredContent["content"]
                directory = await session.call_tool("list_notes", {"task_id": "smoke"})
                topic = directory.structuredContent["topics"][0]
                assert topic["note_key"] == "scope" and "content" not in topic
                single = await session.call_tool("read_notes", {"task_id": "smoke", "note_key": topic["note_key"]})
                assert single.structuredContent["content"] == "这是一条测试附注。"
                named = await session.call_tool("read_notes", {"task_id": "smoke", "title": "非关键补充"})
                assert named.structuredContent["content"] == single.structuredContent["content"]
                repeated = await session.call_tool("save_note", {"task_id": "smoke", "note_key": "scope", "title": "非关键补充", "content": "这是一条测试附注。"})
                assert repeated.structuredContent["changed"] is False
        print("PASS: initialize, 9 tools, settings card, shortcuts and fine tuning, single/all reset, independent global/chat settings, switch isolation, temporary overrides, invalid input, note write/directory/topic/full/unchanged")


if __name__ == "__main__":
    asyncio.run(check())
