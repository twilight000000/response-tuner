import base64
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import installer_backend as setup


class ExeInstallerTests(unittest.TestCase):
    def test_upgrade_switches_only_this_marketplace(self):
        with tempfile.TemporaryDirectory() as root, patch.dict(os.environ, {"CODEX_HOME": root}), patch.object(setup, "run") as run:
            old = str(Path(root) / "old")
            new = Path(root) / "new"
            run.side_effect = [json.dumps({"marketplaces": [{"name": "response-tuner", "root": old}]}), "{}", "{}", '{"version":"0.4.0"}']
            self.assertEqual(setup.register(Path("codex.exe"), new)["version"], "0.4.0")
            self.assertEqual(run.call_args_list[1].args[0][2:], ["marketplace", "remove", "response-tuner", "--json"])

    def test_failed_upgrade_restores_old_source(self):
        with tempfile.TemporaryDirectory() as root, patch.dict(os.environ, {"CODEX_HOME": root}), patch.object(setup, "run") as run:
            old = str(Path(root) / "old")
            run.side_effect = [json.dumps({"marketplaces": [{"name": "response-tuner", "root": old}]}), "{}", RuntimeError("failed"), "{}", "{}", "{}"]
            with self.assertRaisesRegex(RuntimeError, "failed"):
                setup.register(Path("codex.exe"), Path(root) / "new")
            self.assertEqual(run.call_args_list[4].args[0][2:], ["marketplace", "add", old, "--json"])

    def test_new_user_uses_drive_selection(self):
        with tempfile.TemporaryDirectory() as root, patch.dict(os.environ, {"CODEX_HOME": root, "LOCALAPPDATA": root}, clear=True):
            selected = Path(root) / "last-drive"
            with patch.object(setup, "windows_candidates", return_value=[str(selected)]):
                self.assertEqual(setup.choose_directory(), selected.resolve())

    def test_saved_directory_is_preserved(self):
        with tempfile.TemporaryDirectory() as root, patch.dict(os.environ, {"CODEX_HOME": root}, clear=True):
            selected = str(Path(root) / "现有 data")
            setup.installation_config_path().write_text(json.dumps({"data_directory": selected}), encoding="utf-8")
            with patch.object(setup, "windows_candidates", side_effect=AssertionError("Must not reselect")):
                self.assertEqual(setup.choose_directory(), Path(selected).resolve())

    def test_environment_conflict_preserves_database(self):
        with tempfile.TemporaryDirectory() as root:
            root = Path(root)
            (root / "old").mkdir()
            db = root / "old/state.sqlite3"
            db.write_bytes(b"existing")
            with patch.dict(os.environ, {"CODEX_HOME": str(root), "RESPONSE_TUNER_DATA_DIR": str(root / "new")}, clear=True):
                setup.installation_config_path().write_text(json.dumps({"data_directory": str(root / "old")}), encoding="utf-8")
                with self.assertRaises(ValueError):
                    setup.choose_directory()
                self.assertEqual(db.read_bytes(), b"existing")

    def test_invalid_config_fails_without_replacing_it(self):
        with tempfile.TemporaryDirectory() as root, patch.dict(os.environ, {"CODEX_HOME": root}, clear=True):
            config = setup.installation_config_path()
            config.write_text('{"data_directory":"relative"}', encoding="utf-8")
            with self.assertRaises(ValueError):
                setup.choose_directory()
            self.assertEqual(config.read_text(), '{"data_directory":"relative"}')

    def test_hook_quotes_special_paths_without_cmd_expansion(self):
        command = setup.hook_command("F:/test %USERPROFILE% & 中文/python.exe", "F:/O'Brien/hook.py")
        script = base64.b64decode(command.split()[-1]).decode("utf-16-le")
        self.assertIn("'F:/test %USERPROFILE% & 中文/python.exe'", script)
        self.assertIn("'F:/O''Brien/hook.py'", script)

    def test_missing_codex_fails_before_data_selection(self):
        with patch.object(setup, "find_codex", side_effect=RuntimeError("missing")), patch.object(setup, "choose_directory") as choose:
            with self.assertRaises(RuntimeError):
                setup.install(Path("unused"), "unused")
            choose.assert_not_called()

    def test_payload_tampering_fails_before_deploy(self):
        with tempfile.TemporaryDirectory() as root:
            bundle = Path(root)
            (bundle / "payload-manifest.json").write_text(json.dumps({"files": {"changed": "invalid"}}))
            (bundle / "changed").write_text("changed")
            with patch.object(setup, "find_codex", return_value=Path("codex.exe")), patch.object(setup, "choose_directory", return_value=bundle / "data"):
                with self.assertRaises(ValueError):
                    setup.install(bundle, "unused")
                self.assertFalse((bundle / "data").exists())
