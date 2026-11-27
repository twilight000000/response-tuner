from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile
import unittest

from core import DEFAULTS, Store


class ChatSettingsTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name) / "data"
        self.store = Store(self.root)

    def tearDown(self):
        self.tmp.cleanup()

    def test_two_chats_persist_independently_with_partial_updates(self):
        self.store.update_chat_preferences("chat_a", {"defense_reduction": 4, "detail_level": 2})
        self.store.update_chat_preferences("chat_b", {"defense_reduction": 1, "detail_level": 4})
        self.store.update_chat_preferences("chat_a", {"detail_level": 0})
        fresh = Store(self.root)
        self.assertEqual(fresh.get_chat_preferences("chat_a"), {"defense_reduction": 4, "detail_level": 0})
        self.assertEqual(fresh.get_chat_preferences("chat_b"), {"defense_reduction": 1, "detail_level": 4})
        self.assertEqual(fresh.get_policy(chat_id="new_chat")["values"], DEFAULTS)
        self.assertEqual(fresh.get_preferences(), DEFAULTS)

    def test_inheritance_and_temporary_precedence(self):
        self.store.update_chat_preferences("a", {"detail_level": 3})
        self.store.update_preferences({"defense_reduction": 1, "detail_level": 4})
        saved = self.store.get_policy(chat_id="a")
        self.assertEqual(saved["values"], DEFAULTS | {"defense_reduction": 1})
        self.assertEqual(saved["sources"]["detail_level"], "chat")
        self.assertEqual(saved["sources"]["defense_reduction"], "global")
        temp = self.store.get_policy({"detail_level": 0}, chat_id="a")
        self.assertEqual(temp["values"]["detail_level"], 0)
        self.assertEqual(temp["sources"]["detail_level"], "temporary")
        self.assertEqual(self.store.get_policy(chat_id="a"), saved)
        self.assertEqual(self.store.get_policy(chat_id="b")["values"]["detail_level"], 4)

    def test_reset_follows_current_and_future_defaults_preserving_other_state(self):
        self.store.update_preferences({"detail_level": 1})
        self.store.update_chat_preferences("a", {"detail_level": 4})
        self.store.update_chat_preferences("b", {"detail_level": 0})
        self.store.set_chat_enabled("a", False)
        note = self.store.save_note("a", "scope", "说明", "保留的补充说明")
        result = self.store.reset_chat_preferences("a")
        self.assertEqual(result["chat_overrides"], {})
        self.assertEqual(result["values"]["detail_level"], 1)
        self.assertFalse(result["enabled"])
        self.assertEqual(result["policy"], "")
        self.assertEqual(self.store.get_chat_preferences("b"), {"detail_level": 0})
        self.assertIn("保留的补充说明", Path(note["path"]).read_text(encoding="utf-8"))
        self.store.update_preferences({"detail_level": 2})
        self.assertEqual(self.store.get_policy(chat_id="a")["values"]["detail_level"], 2)
        self.assertEqual(self.store.get_policy(chat_id="b")["values"]["detail_level"], 0)
        self.assertEqual(self.store.reset_chat_preferences("a")["chat_overrides"], {})

    def test_changes_do_not_reenable_a_closed_chat(self):
        self.store.set_chat_enabled("a", False)
        result = self.store.update_chat_preferences("a", {"detail_level": 4})
        self.assertFalse(result["enabled"])
        self.assertEqual(result["policy"], "")
        self.store.set_chat_enabled("a", True)
        self.assertEqual(self.store.get_policy(chat_id="a")["values"]["detail_level"], 4)

    def test_invalid_settings_do_not_mutate_or_create_state(self):
        for chat_id, patch in (("../bad", {"detail_level": 2}), ("", {"detail_level": 2}), ("a", {}), ("a", {"detail_level": True}), ("a", {"detail_level": 5}), ("a", {"defense_reduction": -1}), ("a", {"notes_destination": "独立文档"})):
            with self.subTest(chat_id=chat_id, patch=patch), self.assertRaises(ValueError):
                self.store.update_chat_preferences(chat_id, patch)
        with self.assertRaises(ValueError):
            self.store.reset_chat_preferences("../bad")
        self.store.reset_chat_preferences("absent")
        self.assertFalse(self.root.exists())

    def test_concurrent_writes_preserve_each_chat_and_each_axis(self):
        self.store.update_preferences({"detail_level": 3})
        updates = [("a", {"detail_level": 1}), ("a", {"defense_reduction": 4}), ("b", {"detail_level": 4}), ("b", {"defense_reduction": 0})]
        with ThreadPoolExecutor() as pool:
            list(pool.map(lambda args: Store(self.root).update_chat_preferences(*args), updates))
        self.assertEqual(self.store.get_chat_preferences("a"), {"detail_level": 1, "defense_reduction": 4})
        self.assertEqual(self.store.get_chat_preferences("b"), {"detail_level": 4, "defense_reduction": 0})

    def test_old_database_remains_read_only_until_update(self):
        self.root.mkdir()
        with closing(sqlite3.connect(self.store.db)) as db:
            db.execute("CREATE TABLE preferences (key TEXT PRIMARY KEY, value TEXT NOT NULL)")
            db.execute("INSERT INTO preferences VALUES ('detail_level','4')")
            db.execute("CREATE TABLE disabled_chats (chat_id TEXT PRIMARY KEY)")
            db.execute("INSERT INTO disabled_chats VALUES ('a')")
            db.commit()
        before = self.store.db.read_bytes()
        self.assertEqual(self.store.get_policy(chat_id="a")["values"]["detail_level"], 4)
        self.store.reset_chat_preferences("a")
        self.assertEqual(self.store.db.read_bytes(), before)
        self.store.update_chat_preferences("a", {"detail_level": 2})
        self.assertEqual(self.store.get_preferences()["detail_level"], 4)
        self.assertFalse(self.store.chat_enabled("a"))

    def test_real_hook_reads_chat_settings_on_prompt_resume_and_compact(self):
        self.store.update_chat_preferences("a", {"defense_reduction": 4, "detail_level": 1})
        script = Path(__file__).resolve().parents[1] / "hook.py"
        def invoke(chat_id, event, source="startup"):
            result = subprocess.run([sys.executable, "-X", "utf8", str(script)], input=json.dumps({"session_id": chat_id, "hook_event_name": event, "source": source}), text=True, encoding="utf-8", capture_output=True, env={**os.environ, "RESPONSE_TUNER_DATA_DIR": str(self.root)}, check=True, timeout=10)
            return json.loads(result.stdout)["hookSpecificOutput"]["additionalContext"]
        for event, source in (("UserPromptSubmit", "startup"), ("SessionStart", "resume"), ("SessionStart", "compact")):
            context = invoke("a", event, source)
            self.assertIn("详细程度 1/4", context)
            self.assertIn("减少套话 4/4", context)
            self.assertIn("详细程度：本对话单独设置", context)
        self.assertIn("详细程度 3/4", invoke("b", "UserPromptSubmit"))
        self.store.reset_chat_preferences("a")
        context = invoke("a", "UserPromptSubmit")
        self.assertIn("详细程度 3/4", context)
        self.assertIn("详细程度：跟随全局默认", context)


if __name__ == "__main__":
    unittest.main()
