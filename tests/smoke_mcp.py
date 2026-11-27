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
                assert {t.name for t in listed.tools} == {"read_settings", "update_settings", "get_policy", "update_chat_settings", "reset_chat_settings", "set_chat_enabled", "save_note", "read_notes"}
                initial = await session.call_tool("read_settings", {})
                assert initial.structuredContent["values"]["detail_level"] == 3
                assert not Path(root, "state.sqlite3").exists()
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
        print("PASS: initialize, native settings capability, 8 tools, independent global/chat settings, reset/isolation, per-chat disable/reenable, temporary override, invalid input, note write/read")


if __name__ == "__main__":
    asyncio.run(check())
