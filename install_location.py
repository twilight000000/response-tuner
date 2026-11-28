"""Choose a data directory for a first Windows installation; never move old data."""
import ctypes
import json
import os
from pathlib import Path, PureWindowsPath
import tempfile

from core import default_data_dir, installation_config_path


def candidate_directories(drives):
    roots = set()
    for root, drive_type in drives:
        if drive_type != 3:  # DRIVE_FIXED; excludes removable, network and optical drives.
            continue
        root = str(root).upper()
        if len(root) != 3 or root[0] not in "ABCDEFGHIJKLMNOPQRSTUVWXYZ" or root[1:] != ":\\":
            raise ValueError("Expected a Windows drive root such as F:\\")
        roots.add(root)
    return [str(PureWindowsPath(root) / "ResponseTuner") for root in sorted(roots, reverse=True)]


def windows_candidates():
    if os.name != "nt":
        raise OSError("Automatic drive selection is supported on Windows only.")
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.GetLogicalDrives.restype = ctypes.c_ulong
    kernel.GetLogicalDrives.argtypes = []
    kernel.GetDriveTypeW.restype = ctypes.c_uint
    kernel.GetDriveTypeW.argtypes = [ctypes.c_wchar_p]
    mask = kernel.GetLogicalDrives()
    if not mask:
        raise ctypes.WinError(ctypes.get_last_error())
    drives = [(f"{chr(65 + i)}:\\", kernel.GetDriveTypeW(f"{chr(65 + i)}:\\"))
              for i in range(26) if mask & (1 << i)]
    return candidate_directories(drives)


def select_data_directory(candidates, legacy_directories=()):
    existing = {Path(path).resolve() for path in legacy_directories
                if (Path(path) / "state.sqlite3").is_file()}
    if len(existing) > 1:
        raise ValueError("Multiple existing data directories found; select one with -DataDirectory.")
    if existing:
        return existing.pop()

    errors = []
    for value in candidates:
        directory = Path(value)
        if not directory.is_absolute():
            raise ValueError("The data directory must be absolute.")
        created = not directory.exists()
        try:
            directory.mkdir(parents=True, exist_ok=True)
            with tempfile.TemporaryFile(dir=directory) as probe:
                probe.write(b"response-tuner-write-check")
                probe.flush()
            return directory.resolve()
        except OSError as exc:
            errors.append(f"{directory}: {exc}")
        finally:
            if created:
                try:
                    directory.rmdir()  # Only remove an empty directory created by this probe.
                except OSError:
                    pass
    raise OSError("No writable fixed drive found. Use -DataDirectory to select a location. "
                  + "; ".join(errors))


if __name__ == "__main__":
    legacy = [installation_config_path().parent / "data" / "response-tuner", default_data_dir()]
    # ASCII JSON keeps paths with Chinese characters intact in Windows PowerShell 5.1.
    print(json.dumps(str(select_data_directory(windows_candidates(), legacy))))
