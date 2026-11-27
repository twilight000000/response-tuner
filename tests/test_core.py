import concurrent.futures
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from core import DEFAULTS, DETAIL, REDUCTION, Store


class StoreTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name) / "data"
        self.store = Store(self.root)

    def tearDown(self):
        self.tmp.cleanup()

    def test_read_and_temporary_override_do_not_write(self):
        self.assertEqual(self.store.get_preferences(), DEFAULTS)
        result = self.store.get_policy({"detail_level": 0})
        self.assertEqual(result["values"]["detail_level"], 0)
        self.assertTrue(result["temporary"])
        self.assertFalse(self.root.exists())

    def test_independent_settings_persist_across_instances(self):
        self.store.update_preferences({"detail_level": 4})
        self.store.update_preferences({"defense_reduction": 1})
        values = Store(self.root).get_preferences()
        self.assertEqual((values["defense_reduction"], values["detail_level"]), (1, 4))
        self.store.get_policy({"defense_reduction": 4})
        self.assertEqual(self.store.get_preferences(), values)

    def test_all_25_combinations_preserve_both_axes_and_material_conditions(self):
        for r in range(5):
            for d in range(5):
                with self.subTest(r=r, d=d):
                    text = self.store.get_policy({"defense_reduction": r, "detail_level": d})["policy"]
                    self.assertIn(REDUCTION[r][1], text)
                    self.assertIn(DETAIL[d][1], text)
                    self.assertIn("始终在正文相关位置说明一次", text)

    def test_invalid_settings_do_not_change_state(self):
        self.store.update_preferences({"detail_level": 4})
        for bad in ({"detail_level": True}, {"defense_reduction": 5}, {"detail_level": -1}, {"detail_level": 1.5}, {"unknown": 0}, {}, {"notes_destination": "删除一切"}):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                self.store.update_preferences(bad)
        self.assertEqual(self.store.get_preferences()["detail_level"], 4)

    def test_concurrent_different_setting_updates_are_not_lost(self):
        self.store.update_preferences({"detail_level": 2})
        with concurrent.futures.ThreadPoolExecutor() as pool:
            list(pool.map(lambda item: Store(self.root).update_preferences(item), [{"defense_reduction": 4}, {"detail_level": 0}]))
        result = self.store.get_preferences()
        self.assertEqual((result["defense_reduction"], result["detail_level"]), (4, 0))

    def test_empty_note_and_missing_read_do_not_create_files(self):
        self.assertFalse(self.store.save_note("task1", "scope", "范围", "  ")["written"])
        self.assertFalse(self.store.read_notes("task1")["exists"])
        self.assertFalse(self.root.exists())

    def test_notes_update_deduplicate_and_stay_in_separate_tasks(self):
        first = self.store.save_note("task1", "scope", "范围", "第一条说明")
        again = self.store.save_note("task1", "different-key", "其他标题", "第一条说明")
        self.assertTrue(first["first_created"])
        self.assertEqual(again["status"], "unchanged")
        self.assertEqual(again["note_count"], 1)
        self.store.save_note("task1", "scope", "范围", "更新的说明")
        self.store.save_note("task1", "method", "方法", "方法说明")
        self.store.save_note("task2", "scope", "范围", "另一个任务")
        text = self.store.read_notes("task1")["content"]
        self.assertIn("更新的说明", text)
        self.assertIn("方法说明", text)
        self.assertNotIn("第一条说明", text)
        self.assertNotIn("另一个任务", text)

    def test_manual_file_changes_are_preserved(self):
        result = self.store.save_note("task1", "scope", "范围", "原内容")
        path = Path(result["path"])
        path.write_text("用户自己的修改", encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "外部修改"):
            self.store.save_note("task1", "method", "方法", "新增说明")
        self.assertEqual(path.read_text(encoding="utf-8"), "用户自己的修改")

    def test_failed_replace_rolls_back_note_and_preserves_old_document(self):
        result = self.store.save_note("task1", "scope", "范围", "原内容")
        before = Path(result["path"]).read_text(encoding="utf-8")
        with patch("core.os.replace", side_effect=PermissionError("file locked")):
            with self.assertRaises(PermissionError):
                self.store.save_note("task1", "scope", "范围", "不会保存的内容")
        self.assertEqual(Path(result["path"]).read_text(encoding="utf-8"), before)
        self.assertEqual(self.store.save_note("task1", "scope", "范围", "原内容")["status"], "unchanged")

    def test_identifiers_cannot_escape_the_owned_directory(self):
        for invalid in ("../outside", "C:\\outside", "", "a/b", "a\\b"):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                self.store.save_note(invalid, "note", "标题", "正文")
        self.assertFalse(self.root.exists())

    def test_corrupt_database_is_not_silently_reset(self):
        self.root.mkdir()
        path = self.root / "state.sqlite3"
        path.write_bytes(b"not a database")
        with self.assertRaises(Exception):
            self.store.get_preferences()
        self.assertEqual(path.read_bytes(), b"not a database")


if __name__ == "__main__":
    unittest.main()
