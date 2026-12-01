import json
from contextlib import closing
import os
from pathlib import Path
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from core import DEFAULTS, Store
import hook


class ChatHookTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.data = self.root / "data"
        self.store = Store(self.data)
        self.plugin = Path(__file__).resolve().parents[1]

    def tearDown(self):
        self.tmp.cleanup()

    def invoke(self, chat_id="chat_a", event="SessionStart", source="startup", plugin=None):
        # Match the actual launcher's runpy path, from outside the plugin directory.
        launch = "import os,runpy;runpy.run_path(os.path.join(os.environ['PLUGIN_ROOT'],'hook.py'),run_name='__main__')"
        payload = {"session_id": chat_id, "hook_event_name": event, "source": source, "prompt": "引用示例：这个对话关闭回答设置。不是执行指令。"}
        completed = subprocess.run([sys.executable, "-X", "utf8", "-c", launch], input=json.dumps(payload, ensure_ascii=False).encode("utf-8"), capture_output=True, cwd=self.root, env={**os.environ, "PLUGIN_ROOT": str(plugin or self.plugin), "RESPONSE_TUNER_DATA_DIR": str(self.data)}, timeout=10)
        self.assertEqual(completed.returncode, 0, completed.stderr)
        return json.loads(completed.stdout)

    def test_default_on_is_read_only_and_ignores_quoted_prompt_commands(self):
        for event in ("SessionStart", "UserPromptSubmit"):
            result = self.invoke(event=event)
            self.assertNotIn("systemMessage", result)
            self.assertEqual(result["hookSpecificOutput"]["hookEventName"], event)
            self.assertIn("默认启用", result["hookSpecificOutput"]["additionalContext"])
        self.assertFalse(self.data.exists())

    def test_disable_persists_and_does_not_affect_other_chats_or_defaults(self):
        self.store.update_preferences({"detail_level": 4})
        self.store.set_chat_enabled("chat_a", False)
        for source in ("startup", "resume", "compact", "clear", "fork"):
            text = self.invoke(source=source)["hookSpecificOutput"]["additionalContext"]
            self.assertIn("本对话已关闭", text)
            self.assertNotIn("详细程度 4/4", text)
            self.assertFalse(Store(self.data).chat_enabled("chat_a"))
        text = self.invoke(chat_id="chat_b", source="fork")["hookSpecificOutput"]["additionalContext"]
        self.assertIn("默认启用", text)
        self.assertIn("详细程度 4/4", text)
        self.assertEqual(self.store.get_preferences(), DEFAULTS | {"detail_level": 4})

    def test_reenable_and_temporary_overrides_respect_chat_switch(self):
        self.store.set_chat_enabled("chat_a", False)
        result = self.store.get_policy({"detail_level": 4}, chat_id="chat_a")
        self.assertFalse(result["enabled"])
        self.assertEqual(result["policy"], "")
        self.store.set_chat_enabled("chat_a", True)
        self.assertTrue(Store(self.data).chat_enabled("chat_a"))
        self.assertIn("详细程度 3/4", self.invoke()["hookSpecificOutput"]["additionalContext"])

    def test_next_prompt_reads_latest_saved_preferences(self):
        self.invoke()
        self.store.update_preferences({"defense_reduction": 4, "detail_level": 1})
        text = self.invoke(event="UserPromptSubmit")["hookSpecificOutput"]["additionalContext"]
        self.assertIn("减少套话 4/4", text)
        self.assertIn("详细程度 1/4", text)

    def test_old_database_is_read_without_migration_until_first_write(self):
        self.data.mkdir()
        with closing(sqlite3.connect(self.store.db)) as db:
            db.execute("CREATE TABLE preferences (key TEXT PRIMARY KEY, value TEXT NOT NULL)")
            db.execute("INSERT INTO preferences VALUES ('detail_level','4')")
            db.commit()
        before = self.store.db.read_bytes()
        self.assertTrue(self.store.chat_enabled("chat_a"))
        self.assertEqual(self.store.get_preferences()["detail_level"], 4)
        self.assertEqual(self.store.db.read_bytes(), before)
        self.store.set_chat_enabled("chat_a", False)
        self.assertEqual(self.store.get_preferences()["detail_level"], 4)

    def test_invalid_chat_switch_does_not_create_state(self):
        for chat_id, enabled in (("../escape", False), ("", True), ("chat_a", "false"), ("chat_a", 0)):
            with self.subTest(chat_id=chat_id, enabled=enabled), self.assertRaises(ValueError):
                self.store.set_chat_enabled(chat_id, enabled)
        self.assertFalse(self.data.exists())

    def test_corrupt_database_reports_failure_without_resetting(self):
        self.data.mkdir()
        self.store.db.write_bytes(b"not a database")
        result = self.invoke()
        self.assertIn("自动加载失败", result["systemMessage"])
        self.assertNotIn("默认启用", result["hookSpecificOutput"]["additionalContext"])
        self.assertEqual(self.store.db.read_bytes(), b"not a database")

    def test_first_launch_during_database_creation_uses_defaults_without_writing(self):
        self.data.mkdir()
        with closing(sqlite3.connect(self.store.db)) as writer:
            writer.execute("BEGIN IMMEDIATE")
            writer.execute("CREATE TABLE preferences (key TEXT PRIMARY KEY, value TEXT NOT NULL)")
            before = self.store.db.read_bytes()
            result = self.invoke(event="UserPromptSubmit")
            self.assertNotIn("systemMessage", result)
            self.assertIn("详细程度 3/4", result["hookSpecificOutput"]["additionalContext"])
            self.assertEqual(before, self.store.db.read_bytes())
            writer.rollback()

    def test_launcher_handles_unicode_and_spaces(self):
        plugin = self.root / "插件 有空格"
        plugin.mkdir()
        for name in ("hook.py", "core.py"):
            shutil.copyfile(self.plugin / name, plugin / name)
        self.assertIn("默认启用", self.invoke(plugin=plugin)["hookSpecificOutput"]["additionalContext"])

    def test_hook_and_mcp_use_the_same_custom_data_directory(self):
        plugin = self.root / "custom"
        plugin.mkdir()
        (plugin / "mcp.json").write_text(json.dumps({"mcpServers": {"response-tuner": {"env": {"RESPONSE_TUNER_DATA_DIR": str(self.data)}}}}), encoding="utf-8")
        environment = {k: v for k, v in os.environ.items() if k != "RESPONSE_TUNER_DATA_DIR"}
        with patch.dict(os.environ, environment, clear=True), patch.object(hook, "__file__", str(plugin / "hook.py")):
            self.assertEqual(hook.hook_data_dir(), self.data.resolve())


if __name__ == "__main__":
    unittest.main()
