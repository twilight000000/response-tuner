import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from core import default_data_dir, installation_config_path
from hook import hook_data_dir


class InstallationTests(unittest.TestCase):
    def test_launcher_preserves_stdio_and_exit_code_with_spaced_paths(self):
        with tempfile.TemporaryDirectory(prefix="response tuner 中文 ") as root:
            root = Path(root)
            runtime = root / "runtime with spaces"
            subprocess.run([sys.executable, "-m", "venv", "--without-pip", str(runtime)], check=True, capture_output=True)
            runtime_python = runtime / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
            plugin = root / "plugin with spaces"
            plugin.mkdir()
            source = Path(__file__).resolve().parents[1]
            for name in ["core.py", "launch_server.py"]:
                shutil.copyfile(source / name, plugin / name)
            (plugin / "server.py").write_text('import sys\nprint(sys.stdin.readline().strip())\nsys.exit(7)\n', encoding="utf-8")
            env = os.environ | {"RESPONSE_TUNER_PYTHON": str(runtime_python), "RESPONSE_TUNER_DATA_DIR": str(root / "data"), "PYTHONUTF8": "1"}
            result = subprocess.run([sys.executable, "-X", "utf8", str(plugin / "launch_server.py")], input="probe 中文\n", capture_output=True, text=True, encoding="utf-8", env=env, timeout=20)
            self.assertEqual(result.returncode, 7, result.stderr)
            self.assertEqual(result.stdout.strip(), "probe 中文")

    def test_local_config_is_shared_by_hook_and_server(self):
        with tempfile.TemporaryDirectory() as root, patch.dict(os.environ, {"CODEX_HOME": root}, clear=True):
            selected = Path(root) / "data with spaces 中文"
            installation_config_path().write_text(json.dumps({"data_directory": str(selected)}), encoding="utf-8")
            self.assertEqual(default_data_dir(), selected.resolve())
            self.assertEqual(hook_data_dir(), selected.resolve())
            self.assertFalse(selected.exists())

    def test_explicit_environment_retains_priority(self):
        with tempfile.TemporaryDirectory() as root, patch.dict(os.environ, {"CODEX_HOME": root, "RESPONSE_TUNER_DATA_DIR": str(Path(root)/"explicit")}, clear=True):
            installation_config_path().write_text('{"data_directory": "invalid-relative"}', encoding="utf-8")
            self.assertEqual(default_data_dir(), (Path(root)/"explicit").resolve())

    def test_invalid_saved_path_is_reported_without_writing(self):
        with tempfile.TemporaryDirectory() as root, patch.dict(os.environ, {"CODEX_HOME": root}, clear=True):
            for value in ["relative", "", 42, None]:
                installation_config_path().write_text(json.dumps({"data_directory": value}), encoding="utf-8")
                with self.assertRaises(ValueError):
                    default_data_dir()
            self.assertEqual(list(Path(root).iterdir()), [installation_config_path()])


if __name__ == "__main__":
    unittest.main()
