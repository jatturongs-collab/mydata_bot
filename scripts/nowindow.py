"""No console windows from child programs when we run windowless (owner 2026-12-02).

The scheduled tasks run pythonw.exe (no console). Every console program it starts - LibreOffice, node, nlm, tesseract,
wsl, yt-dlp, powershell, Playwright's driver - would otherwise open its own console window on the owner's desktop.
Importing this module (common.py and fetch_set.py do) makes every subprocess.Popen in this process (subprocess.run,
asyncio subprocesses, libraries) start with CREATE_NO_WINDOW, unless the caller set creationflags itself.
Only when this process has no console: run from a terminal, children keep sharing that terminal as before.
"""
import os
import subprocess
import sys


def _windowless() -> bool:
    if os.name != "nt":
        return False
    try:
        import ctypes
        return not ctypes.windll.kernel32.GetConsoleWindow()
    except Exception:
        return False


if _windowless() and not getattr(subprocess.Popen, "_mydata_nowindow", False):
    _orig_init = subprocess.Popen.__init__

    def _init(self, *args, **kwargs):
        if not kwargs.get("creationflags"):
            kwargs["creationflags"] = subprocess.CREATE_NO_WINDOW
        _orig_init(self, *args, **kwargs)

    subprocess.Popen.__init__ = _init
    subprocess.Popen._mydata_nowindow = True
    os.environ.setdefault("MYDATA_NOWINDOW", "1")
