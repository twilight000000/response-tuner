# Windows EXE build

Build on Windows x64 using Python 3.12 and the Windows .NET Framework C# compiler:

```powershell
python installer/build.py F:/build/response-tuner-0.5.0
```

The output directory must be new. The builder downloads the official Python 3.12.10 embeddable distribution, verifies its pinned SHA256, installs the versions in `requirements-windows.lock`, preserves bundled license files, and embeds the payload in `ResponseTuner-Setup.exe`. End users need neither this build toolchain nor Python, Git or a separate CLI installation. The EXE is unsigned; `SHA256SUMS.txt` records the final artifact hash.

The installer discovers the current user's Microsoft Store Codex package, or an existing `codex.exe` on PATH. It runs that host's supported local marketplace commands. Generated machine paths belong only to the local installation, not the distributable source. Registration keeps the `response-tuner@response-tuner` identity. Changed hooks still require host trust review.

Verification performed: unit tests, restricted system-only PATH with no Python or Git discoverable, isolated CODEX_HOME, actual desktop Codex CLI registration, cached-plugin MCP and hook calls, upgrade and repeat installation with preserved data. This is dependency-isolation testing on an existing Windows machine, not a clean Windows VM or another physical PC. A fresh-OS test remains outstanding.

For an existing installation, run the new EXE without uninstalling first. The installer reuses the saved data location and leaves the preferences database and notes in place. Program files are installed into a versioned application directory. The two hook commands can change with that path, so review their trust state after restarting Codex.

For unattended verification the EXE accepts `--quiet`; set `CODEX_HOME` to a disposable test directory and `RESPONSE_TUNER_SETUP_REPORT` to a result JSON path. Use a disposable data location or verify that the automatically selected drive contains no existing user data before cleaning up. Do not delete a real user's ResponseTuner directory.
