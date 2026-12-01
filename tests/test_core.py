import concurrent.futures
import os
from pathlib import Path
import tempfile
import threading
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

    def test_multiline_note_can_be_browsed_saved_again_and_updated(self):
        for chat, newline in (("lf", "\n"), ("crlf", "\r\n"), ("cr", "\r")):
            with self.subTest(chat=chat):
                body = newline.join(("第一段", "", "    12.5 ms"))
                self.store.save_note(chat, "one", "步骤", body)
                path = self.store.note_path(chat)
                original = path.read_bytes()
                self.assertEqual(self.store.list_notes(chat)["status"], "ready")
                self.assertEqual(self.store.read_notes(chat, title="步骤")["content"], body)
                self.assertEqual(self.store.save_note(chat, "one", "步骤", body)["change"], "unchanged")
                self.assertEqual(path.read_bytes(), original)
                self.assertEqual(self.store.save_note(chat, "two", "备注", "下一条")["change"], "added")
                self.assertEqual(self.store.save_note(chat, "one", "步骤", body + "。")["change"], "updated")
                self.assertEqual(self.store.read_notes(chat, "one")["content"], body + "。")

    def test_readers_wait_for_file_and_index_to_finish_updating(self):
        self.store.save_note("a", "one", "示例", "旧正文")
        replaced, release = threading.Event(), threading.Event()
        real_replace = os.replace

        def pause_after_replace(src, dest):
            real_replace(src, dest)
            replaced.set()
            if not release.wait(5):
                raise TimeoutError("test did not release writer")

        with patch("core.os.replace", side_effect=pause_after_replace), concurrent.futures.ThreadPoolExecutor(4) as pool:
            writer = pool.submit(self.store.save_note, "a", "one", "示例", "新正文")
            try:
                self.assertTrue(replaced.wait(5))
                reads = [pool.submit(self.store.list_notes, "a"), pool.submit(self.store.read_notes, "a", "one"),
                         pool.submit(self.store.read_notes, "a")]
                done, _ = concurrent.futures.wait(reads, timeout=0.2)
                self.assertFalse(done)
            finally:
                release.set()
            self.assertEqual(writer.result()["change"], "updated")
            self.assertEqual(reads[0].result()["status"], "ready")
            self.assertEqual(reads[1].result()["content"], "新正文")
            self.assertIn("新正文", reads[2].result()["content"])

    def test_crlf_file_with_real_edit_remains_protected(self):
        self.store.save_note("a", "one", "步骤", "第一段\r\n    第二段")
        path = self.store.note_path("a")
        # An editor can use CRLF for the entire Markdown file, including headings.
        original = path.read_text(encoding="utf-8").replace("\n", "\r\n").encode("utf-8")
        path.write_bytes(original)
        self.assertEqual(self.store.list_notes("a")["status"], "ready")
        edited = original.replace(b"    ", b"  ")
        path.write_bytes(edited)
        self.assertEqual(self.store.read_notes("a", "one")["status"], "modified")
        with self.assertRaisesRegex(ValueError, "外部修改"):
            self.store.save_note("a", "two", "另一条", "新内容")
        self.assertEqual(path.read_bytes(), edited)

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


    def test_note_keeps_whitespace_and_deduplicates_only_newline_style(self):
        original = "\n    first  \r\n\tsecond\rthird  \r\n"
        self.store.save_note("a", "code", "代码", original)
        target = self.store.note_path("a")
        before = self.store.db.read_bytes(), target.read_bytes(), target.stat().st_mtime_ns
        normalized = original.replace("\r\n", "\n").replace("\r", "\n")
        for key, text in (("code", normalized), ("alias", normalized.replace("\n", "\r"))):
            result = self.store.save_note("a", key, "代码", text)
            self.assertEqual((result["change"], result["note_key"], result["note_count"]),
                             ("unchanged", "code", 1))
        self.assertEqual(self.store.read_notes("a", title="代码")["content"], original)
        self.assertIn(original.encode(), target.read_bytes())
        self.assertEqual((self.store.db.read_bytes(), target.read_bytes(), target.stat().st_mtime_ns), before)
        self.assertEqual(self.store.save_note("a", "code", "新标题", normalized)["change"], "updated")
        self.assertEqual(self.store.read_notes("a", "code")["content"], original)
        self.assertEqual(self.store.save_note("a", "code", "新标题", normalized.rstrip())["change"], "updated")
        self.assertEqual(self.store.save_note("a", "blank", "空", " \r\n\t")["status"], "empty")


if __name__ == "__main__":
    unittest.main()

