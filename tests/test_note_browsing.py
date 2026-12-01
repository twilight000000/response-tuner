import hashlib
import json
from contextlib import closing
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

import core
from core import Store


class NoteBrowsingTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name) / "data"
        self.store = Store(self.root)

    def tearDown(self):
        self.tmp.cleanup()

    def hashes(self):
        return {str(p.relative_to(self.root)): hashlib.sha256(p.read_bytes()).hexdigest()
                for p in self.root.rglob("*") if p.is_file()}

    def test_empty_reads_do_not_create_a_directory_or_database(self):
        self.assertEqual(self.store.list_notes("a")["status"], "empty")
        self.assertEqual(self.store.read_notes("a", "topic")["status"], "empty")
        self.assertFalse(self.store.read_notes("a")["exists"])
        self.assertFalse(self.root.exists())

    def test_directory_does_not_expand_content_and_selected_topic_is_verbatim(self):
        content = "第一段。\n\n```text\n  literal: 2.50 ms\n```\n\n1. 保留限定。"
        self.store.save_note("a", "one", "同名", content)
        self.store.save_note("a", "two", "同名", "另一个主题的原文")
        listed = self.store.list_notes("a")
        self.assertEqual(listed["topics"], [
            {"number": 1, "note_key": "one", "title": "同名"},
            {"number": 2, "note_key": "two", "title": "同名"}])
        self.assertNotIn("content", listed)
        self.assertEqual(self.store.read_notes("a", "one")["content"], content)
        self.assertIn("另一个主题", self.store.read_notes("a")["content"])

    def test_displayed_number_keeps_its_key_after_a_new_earlier_topic(self):
        self.store.save_note("a", "b", "B", "旧第一条")
        self.store.save_note("a", "c", "C", "旧第二条")
        selected = self.store.list_notes("a")["topics"][1]["note_key"]
        self.store.save_note("a", "a", "A", "新第一条")
        self.assertEqual(self.store.read_notes("a", selected)["content"], "旧第二条")

    def test_paging_is_bounded_and_keeps_global_numbers(self):
        for key in ("a", "b", "c"):
            self.store.save_note("chat", key, key, key)
        first = self.store.list_notes("chat", limit=2)
        second = self.store.list_notes("chat", offset=first["next_offset"], limit=2)
        self.assertEqual([t["number"] for t in second["topics"]], [3])
        self.assertIsNone(second["next_offset"])
        self.assertEqual(self.store.list_notes("chat", offset=20)["topics"], [])

    def test_title_lookup_checks_current_duplicates_without_exposing_a_guessed_body(self):
        self.store.save_note("a", "one", "背景", "第一个正文")
        self.assertEqual(self.store.read_notes("a", title="背景")["content"], "第一个正文")
        self.store.save_note("a", "two", "背景", "第二个正文")
        self.store.save_note("b", "one", "背景", "其他对话正文")
        before = self.hashes()
        ambiguous = self.store.read_notes("a", title="背景")
        self.assertEqual(ambiguous["status"], "ambiguous")
        self.assertNotIn("content", ambiguous)
        self.assertEqual([t["note_key"] for t in ambiguous["topics"]], ["one", "two"])
        self.assertEqual(self.store.read_notes("a", "two")["content"], "第二个正文")
        self.assertEqual(self.store.read_notes("b", title="背景")["content"], "其他对话正文")
        self.assertEqual(self.store.read_notes("a", title="不存在")["status"], "not_found")
        self.assertEqual(self.hashes(), before)

    def test_invalid_title_or_conflicting_selectors_do_not_create_files(self):
        for title in ("", "  ", "a\nb", "x" * 121, 3):
            with self.subTest(title=title), self.assertRaises(ValueError):
                self.store.read_notes("a", title=title)
        with self.assertRaises(ValueError):
            self.store.read_notes("a", note_key="one", title="背景")
        self.assertFalse(self.root.exists())

    def test_invalid_identifiers_and_paging_do_not_create_files(self):
        for kwargs in ({"offset": -1}, {"offset": True}, {"limit": 101}, {"limit": 0}, {"limit": 1.5}):
            with self.subTest(kwargs=kwargs), self.assertRaises(ValueError):
                self.store.list_notes("a", **kwargs)
        for key in ("../outside", "a/b", ""):
            with self.subTest(key=key), self.assertRaises(ValueError):
                self.store.read_notes("a", key)
        with self.assertRaises(ValueError):
            self.store.list_notes("../outside")
        self.assertFalse(self.root.exists())

    def test_reads_do_not_change_settings_switches_or_files_and_do_not_leak(self):
        self.store.update_preferences({"detail_level": 4})
        self.store.update_chat_preferences("a", {"detail_level": 0, "defense_reduction": 4})
        self.store.update_chat_preferences("b", {"defense_reduction": 1})
        self.store.set_chat_enabled("a", False)
        self.store.save_note("a", "same", "同主题", "A独有")
        self.store.save_note("b", "same", "同主题", "B独有")
        before = self.hashes()
        self.assertEqual(self.store.list_notes("a")["note_count"], 1)
        self.assertEqual(self.store.read_notes("a", "same")["content"], "A独有")
        self.assertEqual(self.store.read_notes("b", "same")["content"], "B独有")
        self.assertNotIn("B独有", self.store.read_notes("a")["content"])
        self.assertEqual(self.store.read_notes("a", "absent")["status"], "not_found")
        self.assertFalse(self.store.chat_enabled("a"))
        self.assertEqual(self.hashes(), before)

    def test_manual_changes_never_return_stale_index_content(self):
        saved = self.store.save_note("a", "one", "主题", "旧正文")
        path = Path(saved["path"])
        path.write_text("# 用户改过的全文\n\n新的正文", encoding="utf-8")
        before = self.hashes()
        for result in (self.store.list_notes("a"), self.store.read_notes("a", "one"), self.store.read_notes("a", title="主题")):
            self.assertEqual(result["status"], "modified")
            self.assertNotIn("content", result)
        self.assertEqual(self.store.list_notes("a")["topics"], [])
        self.assertEqual(self.store.read_notes("a")["content"], path.read_text(encoding="utf-8"))
        self.assertEqual(self.hashes(), before)

    def test_unindexed_file_is_readable_in_full_without_creating_database(self):
        target = self.store.note_path("a")
        target.parent.mkdir(parents=True)
        target.write_text("独立保存的旧附注", encoding="utf-8")
        self.assertEqual(self.store.list_notes("a")["status"], "modified")
        self.assertEqual(self.store.read_notes("a")["content"], "独立保存的旧附注")
        self.assertFalse(self.store.db.exists())

    def test_missing_indexed_file_is_distinct_from_empty_and_not_recreated(self):
        saved = self.store.save_note("a", "one", "主题", "正文")
        Path(saved["path"]).unlink()
        before = self.hashes()
        for result in (self.store.list_notes("a"), self.store.read_notes("a", "one"), self.store.read_notes("a", title="主题")):
            self.assertEqual(result["status"], "missing")
            self.assertFalse(result["exists"])
            self.assertNotIn("content", result)
        self.assertEqual(self.store.list_notes("b")["status"], "empty")
        self.assertFalse(self.store.note_path("a").exists())
        self.assertEqual(self.hashes(), before)

    def test_change_flags_distinguish_add_update_and_duplicate(self):
        first = self.store.save_note("a", "one", "主题", "正文")
        self.assertEqual((first["changed"], first["change"]), (True, "added"))
        repeat = self.store.save_note("a", "one", "主题", "正文")
        self.assertEqual((repeat["changed"], repeat["change"]), (False, "unchanged"))
        duplicate = self.store.save_note("a", "two", "另一标题", "正文")
        self.assertEqual((duplicate["changed"], duplicate["note_key"], duplicate["title"]), (False, "one", "主题"))
        changed = self.store.save_note("a", "one", "新标题", "新正文")
        self.assertEqual((changed["changed"], changed["change"]), (True, "updated"))

    def test_write_failure_keeps_index_and_file_in_sync(self):
        self.store.save_note("a", "one", "主题", "原正文")
        before = self.hashes()
        with patch("core.os.replace", side_effect=PermissionError("file locked")):
            with self.assertRaises(PermissionError):
                self.store.save_note("a", "one", "主题", "不会保存")
        self.assertEqual(self.store.read_notes("a", "one")["content"], "原正文")
        self.assertEqual(self.hashes(), before)

    def test_preexisting_v05_schema_and_markdown_read_without_migration(self):
        self.root.mkdir()
        with closing(sqlite3.connect(self.store.db)) as db:
            db.execute("CREATE TABLE notes (task_id TEXT NOT NULL, note_key TEXT NOT NULL, title TEXT NOT NULL, content TEXT NOT NULL, digest TEXT NOT NULL, PRIMARY KEY(task_id,note_key))")
            db.execute("INSERT INTO notes VALUES (?,?,?,?,?)", ("legacy", "scope", "范围", "旧版本内容", "old-digest"))
            db.commit()
        target = self.store.note_path("legacy")
        target.parent.mkdir(parents=True)
        target.write_text("# 补充说明\n\n任务：`legacy`\n\n## 范围\n\n旧版本内容\n", encoding="utf-8")
        before = self.hashes()
        self.assertEqual(self.store.list_notes("legacy")["status"], "ready")
        self.assertEqual(self.store.read_notes("legacy", "scope")["content"], "旧版本内容")
        self.assertEqual(self.hashes(), before)

    def test_bom_is_not_content_and_is_preserved_through_update(self):
        self.store.save_note("a", "one", "步骤", "一\r\n二")
        path = self.store.note_path("a")
        original = b"\xef\xbb\xbf" + path.read_bytes()
        path.write_bytes(original)
        self.assertEqual(self.store.list_notes("a")["status"], "ready")
        self.assertEqual(self.store.save_note("a", "one", "步骤", "一\n二")["change"], "unchanged")
        self.assertEqual(path.read_bytes(), original)
        self.store.save_note("a", "two", "日期", "明天")
        self.assertTrue(path.read_bytes().startswith(b"\xef\xbb\xbf#"))
        self.assertFalse(self.store.read_notes("a")["content"].startswith("\ufeff"))
        modified = path.read_bytes().replace("明天".encode(), "后天".encode())
        path.write_bytes(modified)
        self.assertEqual(self.store.list_notes("a")["status"], "modified")
        with self.assertRaisesRegex(ValueError, "外部修改"):
            self.store.save_note("a", "two", "日期", "今天")
        self.assertEqual(path.read_bytes(), modified)

    def test_converging_topics_keep_ids_and_report_all_other_duplicates(self):
        for key, content in (("a", "第一\r\n段"), ("b", "第二段"), ("c", "第三段")):
            self.store.save_note("a", key, "备注", content)
        updated = self.store.save_note("a", "b", "备注", "第一\n段")
        self.assertEqual(updated["duplicate_topics"], [{"number": 1, "note_key": "a", "title": "备注"}])
        before = self.hashes()
        self.assertEqual(self.store.save_note("a", "b", "备注", "第一\r段")["change"], "unchanged")
        self.assertEqual(self.hashes(), before)
        updated = self.store.save_note("a", "c", "备注", "第一\r段")
        self.assertEqual([t["note_key"] for t in updated["duplicate_topics"]], ["a", "b"])
        self.assertEqual([t["note_key"] for t in self.store.list_notes("a")["topics"]], ["a", "b", "c"])

    def test_long_read_transaction_and_failed_commit_leave_exact_original(self):
        self.store.save_note("a", "one", "步骤", "旧正文")
        target = self.store.note_path("a")
        target.write_bytes(b"\xef\xbb\xbf" + target.read_bytes().replace(b"\n", b"\r\n"))
        original = self.hashes()
        connect = self.store._connect

        def short_timeout():
            db = connect()
            db.execute("PRAGMA busy_timeout=50")
            return db

        with closing(sqlite3.connect(self.store.db)) as reader:
            reader.execute("BEGIN")
            reader.execute("SELECT * FROM notes").fetchall()
            with patch.object(self.store, "_connect", side_effect=short_timeout), self.assertRaises(sqlite3.OperationalError):
                self.store.save_note("a", "one", "步骤", "新正文")
        self.assertEqual(self.hashes(), original)
        self.assertEqual(self.store.list_notes("a")["status"], "ready")

        class CommitFailure(sqlite3.Connection):
            def commit(connection):
                raise sqlite3.OperationalError("simulated commit failure")

        def failing_connection():
            return sqlite3.connect(self.store.db, isolation_level=None, factory=CommitFailure)

        with patch.object(self.store, "_connect", side_effect=failing_connection), self.assertRaisesRegex(sqlite3.Error, "commit failure"):
            self.store.save_note("a", "one", "步骤", "新正文")
        self.assertEqual(self.hashes(), original)
        self.assertEqual(self.store.save_note("a", "one", "步骤", "新正文")["change"], "updated")

    def interrupt_writer(self, chat, when):
        script = """
import os, sys
from pathlib import Path
from core import Store
store = Store(Path(sys.argv[1]))
chat, when = sys.argv[2:]
target = store.note_path(chat)
replace, unlink = os.replace, Path.unlink
def interrupted_replace(src, dest):
    if dest == target and when == "before-file":
        os._exit(72)
    replace(src, dest)
    if dest == target and when == "after-file":
        os._exit(72)
def interrupted_unlink(path, *args, **kwargs):
    if path.name == ".response-tuner-pending.json" and when == "after-commit":
        os._exit(72)
    return unlink(path, *args, **kwargs)
os.replace, Path.unlink = interrupted_replace, interrupted_unlink
store.save_note(chat, "one", "步骤", "新正文")
"""
        child = subprocess.run([sys.executable, "-B", "-X", "utf8", "-c", script, str(self.root), chat, when],
                               cwd=Path(core.__file__).parent, capture_output=True, timeout=20)
        self.assertEqual(child.returncode, 72, child.stderr.decode("utf-8", errors="replace"))

    def test_interrupted_saves_resume_and_reads_leave_the_receipt_untouched(self):
        for when, expected in (("before-file", "旧正文"), ("after-file", "新正文"), ("after-commit", "新正文")):
            with self.subTest(when=when):
                self.store.save_note(when, "one", "步骤", "旧正文")
                self.interrupt_writer(when, when)
                reopened = Store(self.root)
                receipt = reopened._pending_path(reopened.note_path(when))
                original_receipt = receipt.read_bytes()
                staged = receipt.with_name(json.loads(original_receipt)["stage"])
                self.assertEqual(reopened.list_notes(when)["status"], "ready")
                self.assertEqual(reopened.read_notes(when, "one")["content"], expected)
                self.assertIn(expected, reopened.read_notes(when)["content"])
                self.assertEqual(receipt.read_bytes(), original_receipt)
                self.assertEqual(reopened.save_note(when, "two", "下一步", "去书店")["change"], "added")
                self.assertFalse(receipt.exists())
                self.assertFalse(staged.exists())
                self.assertEqual(reopened.read_notes(when, "one")["content"], expected)
                self.assertEqual(reopened.list_notes(when)["note_count"], 2)

    def test_real_edit_after_interruption_or_legacy_mismatch_is_never_adopted(self):
        self.store.save_note("a", "one", "步骤", "旧正文")
        self.interrupt_writer("a", "after-file")
        path = self.store.note_path("a")
        manual = path.read_bytes().replace("新正文".encode(), "手改内容".encode())
        path.write_bytes(manual)
        for with_receipt in (True, False):
            with self.subTest(with_receipt=with_receipt):
                if not with_receipt:
                    self.store._pending_path(path).unlink()
                self.assertEqual(self.store.list_notes("a")["status"], "modified")
                with self.assertRaisesRegex(ValueError, "外部修改"):
                    self.store.save_note("a", "two", "补充", "新说明")
                self.assertIn("手改内容", self.store.read_notes("a")["content"])
                self.assertEqual(path.read_bytes(), manual)

    def test_exact_explicit_retry_repairs_legacy_index_without_touching_markdown(self):
        self.store.save_note("a", "one", "周计划", "周一")
        self.store.save_note("a", "two", "次日", "周三")
        target = self.store.note_path("a")
        new_body = "周二\r\n开门"
        legacy = self.store.render("a", [("one", "周计划", new_body), ("two", "次日", "周三")])
        raw = b"\xef\xbb\xbf" + legacy.encode("utf-8")
        target.write_bytes(raw)
        stamp = target.stat().st_mtime_ns
        self.assertEqual(self.store.list_notes("a")["status"], "modified")
        with self.assertRaisesRegex(ValueError, "外部修改"):
            self.store.save_note("a", "three", "新增说明", "周四")
        restored = self.store.save_note("a", "one", "周计划", new_body)
        self.assertEqual(restored["change"], "index_repaired")
        self.assertEqual(self.store.read_notes("a", "one")["content"], new_body)
        self.assertEqual(self.store.read_notes("a", "two")["content"], "周三")
        before = self.hashes()
        self.assertEqual(self.store.save_note("a", "one", "周计划", new_body)["change"], "unchanged")
        self.assertEqual(self.hashes(), before)
        self.assertEqual((target.read_bytes(), target.stat().st_mtime_ns), (raw, stamp))
        target.write_bytes(raw.replace("周二".encode(), "周五".encode()).replace("周三".encode(), "周六".encode()))
        edits = self.hashes()
        with self.assertRaisesRegex(ValueError, "外部修改"):
            self.store.save_note("a", "one", "周计划", new_body.replace("周二", "周五"))
        self.assertEqual(self.hashes(), edits)

    def test_staging_cleanup_preserves_unowned_files(self):
        self.store.save_note("a", "one", "步骤", "旧正文")
        self.interrupt_writer("a", "before-file")
        target = self.store.note_path("a")
        pending = self.store._pending_path(target)
        stage = target.with_name(json.loads(pending.read_bytes())["stage"])
        # Replacement from another program with exactly the same bytes still belongs to it.
        replacement = target.with_name("my-file")
        replacement.write_bytes(stage.read_bytes())
        replacement.replace(stage)
        untouched = target.parent / ".response-tuner-work" / "pending.tmp"
        untouched.parent.mkdir()
        untouched.write_bytes(b"keep")
        self.store.save_note("a", "two", "下一步", "去书店")
        self.assertTrue(stage.is_file())
        self.assertEqual(untouched.read_bytes(), b"keep")


if __name__ == "__main__":
    unittest.main()
