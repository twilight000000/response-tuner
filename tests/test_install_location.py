import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

from install_location import candidate_directories, select_data_directory, windows_candidates


class InstallLocationFixture(unittest.TestCase):
    def setUp(self):
        self.source = Path(__file__).resolve().parents[1]
        self.temporary = tempfile.TemporaryDirectory(dir=self.source, prefix="install-test-")
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name).resolve()
        assert self.root.is_relative_to(self.source)


class InstallLocationTests(InstallLocationFixture):
    def test_fixed_drives_are_deduplicated_and_sorted_by_letter(self):
        drives = [("C:\\", 3), ("Z:\\", 2), ("f:\\", 3), ("Y:\\", 4),
                  ("X:\\", 5), ("D:\\", 3), ("F:\\", 3)]
        self.assertEqual(candidate_directories(drives),
                         ["F:\\ResponseTuner", "D:\\ResponseTuner", "C:\\ResponseTuner"])

    def test_non_root_drive_path_is_rejected(self):
        with self.assertRaises(ValueError):
            candidate_directories([("F:\\private", 3)])

    def test_selects_first_writable_candidate_and_removes_its_probe(self):
        f_drive, d_drive = self.root / "F", self.root / "D"
        self.assertEqual(select_data_directory([f_drive, d_drive]), f_drive)
        self.assertFalse(f_drive.exists())
        self.assertFalse(d_drive.exists())

    def test_unwritable_candidate_falls_back_without_touching_existing_files(self):
        unavailable = self.root / "F"
        unavailable.write_text("A file prevents directory creation", encoding="utf-8")
        available = self.root / "D"
        available.mkdir()
        marker = available / "keep.txt"
        marker.write_text("Keep existing content", encoding="utf-8")
        self.assertEqual(select_data_directory([unavailable, available]), available)
        self.assertEqual(list(available.iterdir()), [marker])
        self.assertEqual(marker.read_text(encoding="utf-8"), "Keep existing content")
        self.assertTrue(unavailable.is_file())

    def test_no_writable_candidate_reports_failure(self):
        unavailable = self.root / "F"
        unavailable.write_text("occupied", encoding="utf-8")
        for candidates in ([], [unavailable]):
            with self.assertRaisesRegex(OSError, "No writable fixed drive"):
                select_data_directory(candidates)

    def test_relative_candidate_is_rejected(self):
        with self.assertRaises(ValueError):
            select_data_directory(["relative"])

    def test_existing_database_keeps_its_location(self):
        legacy = self.root / "old data 中文"
        legacy.mkdir()
        database = legacy / "state.sqlite3"
        database.write_bytes(b"existing data must be preserved")
        newest_drive = self.root / "Z"
        self.assertEqual(select_data_directory([newest_drive], [legacy, legacy]), legacy)
        self.assertFalse(newest_drive.exists())
        self.assertEqual(database.read_bytes(), b"existing data must be preserved")

    def test_new_drive_does_not_hide_a_previous_fixed_drive_installation(self):
        new, old = [self.root / drive / "ResponseTuner" for drive in ("Z", "F")]
        old.mkdir(parents=True)
        (old / "state.sqlite3").write_bytes(b"existing")
        self.assertEqual(select_data_directory([new, old]), old)
        self.assertFalse(new.exists())
        new.mkdir(parents=True)
        (new / "state.sqlite3").write_bytes(b"second installation")
        with self.assertRaisesRegex(ValueError, "Multiple existing"):
            select_data_directory([new, old])

    def test_multiple_legacy_databases_require_an_explicit_choice(self):
        folders = [self.root / "old-a", self.root / "old-b"]
        for folder in folders:
            folder.mkdir()
            (folder / "state.sqlite3").write_bytes(b"keep")
        with self.assertRaisesRegex(ValueError, "Multiple existing"):
            select_data_directory([self.root / "F"], folders)


@unittest.skipUnless(os.name == "nt" and shutil.which("powershell"), "Windows PowerShell required")
class PowerShellLocationTests(InstallLocationFixture):
    def setUp(self):
        super().setUp()
        self.codex_root = self.root / "codex home 中文"
        self.codex_root.mkdir()
        self.config = self.codex_root / "response-tuner.json"
        self.environment = os.environ.copy()
        self.environment.pop("RESPONSE_TUNER_DATA_DIR", None)
        self.environment.update(CODEX_HOME=str(self.codex_root), LOCALAPPDATA=str(self.root / "appdata"))
        # Exercise the actual installer's selection and conflict guards without installing dependencies.
        source = (self.source / "Install.ps1").read_text(encoding="utf-8")
        source = source.split("$runtime =", 1)[0]
        source = source.replace("$pluginRoot = [IO.Path]::GetFullPath($PSScriptRoot)",
                                "$pluginRoot = '" + str(self.source).replace("'", "''") + "'")
        source += "\n[Console]::OutputEncoding = New-Object Text.UTF8Encoding($false)\n"
        source += "@{ data_directory = $dataRoot } | ConvertTo-Json -Compress\n"
        self.entry = self.root / "select.ps1"
        self.entry.write_text(source, encoding="utf-8-sig")

    def run_selection(self, *arguments):
        return subprocess.run(["powershell", "-NoProfile", "-File", str(self.entry),
                               "-Python", sys.executable, "-RuntimeOnly", *arguments],
                              capture_output=True, text=True, encoding="utf-8", errors="replace",
                              env=self.environment, timeout=30)

    def save_location(self, path):
        self.config.write_text(json.dumps({"data_directory": str(path)}), encoding="utf-8")

    def selected(self, result):
        self.assertEqual(result.returncode, 0, result.stderr)
        return Path(json.loads(result.stdout)["data_directory"])

    def test_first_install_uses_a_real_fixed_drive(self):
        selected = self.selected(self.run_selection())
        self.assertIn(str(selected), windows_candidates())
        self.assertFalse(self.config.exists())

    def test_saved_location_is_reused_even_if_the_directory_is_absent(self):
        saved = self.root / "saved"
        self.save_location(saved)
        self.assertEqual(self.selected(self.run_selection()), saved)
        self.assertFalse(saved.exists())

    def test_explicit_directory_overrides_an_empty_saved_location(self):
        self.save_location(self.root / "saved")
        requested = self.root / "requested 中文"
        self.assertEqual(self.selected(self.run_selection("-DataDirectory", str(requested))), requested)

    def test_environment_directory_is_used(self):
        requested = self.root / "environment"
        self.environment["RESPONSE_TUNER_DATA_DIR"] = str(requested)
        self.assertEqual(self.selected(self.run_selection()), requested)

    def test_explicit_directory_conflicting_with_environment_fails(self):
        self.environment["RESPONSE_TUNER_DATA_DIR"] = str(self.root / "environment")
        self.assertNotEqual(self.run_selection("-DataDirectory", str(self.root / "different")).returncode, 0)
        self.assertFalse(self.config.exists())

    def test_existing_database_prevents_silent_directory_switch(self):
        saved = self.root / "saved"
        saved.mkdir()
        database = saved / "state.sqlite3"
        database.write_bytes(b"keep")
        self.save_location(saved)
        before = self.config.read_bytes()
        self.assertNotEqual(self.run_selection("-DataDirectory", str(self.root / "different")).returncode, 0)
        self.assertEqual(self.config.read_bytes(), before)
        self.assertEqual(database.read_bytes(), b"keep")

    def test_legacy_default_directory_is_preserved_without_saved_config(self):
        legacy = self.codex_root / "data" / "response-tuner"
        legacy.mkdir(parents=True)
        (legacy / "state.sqlite3").write_bytes(b"keep")
        self.assertEqual(self.selected(self.run_selection()), legacy)

    def test_invalid_configuration_is_not_replaced(self):
        self.config.write_text("{}", encoding="utf-8")
        self.assertNotEqual(self.run_selection().returncode, 0)
        self.assertEqual(self.config.read_text(encoding="utf-8"), "{}")


if __name__ == "__main__":
    unittest.main()
