"""Use a portable command while retaining this installation's isolated runtime."""
import os
from pathlib import Path
import subprocess
import sys

from core import default_data_dir


if __name__ == "__main__":
    server = Path(__file__).resolve().with_name("server.py")
    default_runtime = default_data_dir() / "runtime" / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
    runtime = Path(os.environ.get("RESPONSE_TUNER_PYTHON", str(default_runtime))).resolve()
    if not runtime.is_file():
        raise FileNotFoundError("回答设置的 Python 环境不存在，请重新运行 Install.ps1。")
    command = [str(runtime), "-X", "utf8", str(server)]
    if os.name == "nt":
        # Windows execv does not quote arguments containing spaces.
        raise SystemExit(subprocess.call(command))
    os.execv(str(runtime), command)
