"""Shared helpers for every mydata_bot script: config paths, .env reader, audit log, Telegram.
Paths come ONLY from config/config.json. Secrets come ONLY from .env and are never printed.
"""
import json, os, socket
import nowindow  # noqa: F401  (scheduled pythonw runs: child programs open no console window)
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CFG = json.loads((ROOT / "config" / "config.json").read_text(encoding="utf-8"))
LAKE = Path(os.environ.get("MYDATA_LAKE") or CFG["data_lake_dir"])   # MYDATA_LAKE: testing only
DATA_DIR = Path(os.environ.get("MYDATA_DATA") or ROOT / "data")        # MYDATA_DATA: testing only
LOG_DIR = Path(os.environ.get("MYDATA_LOGS") or ROOT / "logs")         # MYDATA_LOGS: testing only
AUDIT = LOG_DIR / "activity_audit.jsonl"
ETC = LAKE / "etc"                         # lake extras (owner 2026-11-21: _migration, sectors moved under etc\)
SECTORS_DIR = ETC / "sectors"              # sector / industry papers, <Sector>\ English names
MIGRATION_DIR = ETC / "_migration"         # migration mapping / needs_decision / rename logs


def load_env():
    """Minimal .env reader (no python-dotenv needed). Returns dict; never prints values."""
    env, f = {}, ROOT / ".env"
    if f.is_file():
        for line in f.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                k, v = line.split("=", 1)
                env[k.strip()] = v.strip().strip('"').strip("'")
    return env


def read_list(name):
    """config/<name>.txt -> tickers (uppercase), '#' comments ignored."""
    f = ROOT / "config" / f"{name}.txt"
    if not f.is_file():
        return []
    return [l.split("#")[0].strip().upper() for l in f.read_text(encoding="utf-8").splitlines() if l.split("#")[0].strip()]


def queue():
    """holdlist first, then watchlist; blacklist removed 100%."""
    bl = set(read_list("blacklist")) | set(read_list_lake_blacklist())
    out = []
    for t in read_list("holdlist") + read_list("watchlist"):
        if t not in bl and t not in out:
            out.append(t)
    return out


def read_list_lake_blacklist():
    f = LAKE / "blacklist.txt"
    if not f.is_file():
        return []
    return [l.split("#")[0].strip().upper() for l in f.read_text(encoding="utf-8").splitlines() if l.split("#")[0].strip()]


def ticker_dir(ticker, market="TH"):
    return LAKE / market / ticker.upper()


def audit(target, action, files=0, status="SUCCESS", actor="CLI_MANUAL"):
    LOG_DIR.mkdir(parents=True, exist_ok=True)
    rec = {"timestamp": datetime.now().isoformat(timespec="seconds"), "actor": actor,
           "host": socket.gethostname(), "target": target, "action": action,
           "files": files, "status": status}
    with AUDIT.open("a", encoding="utf-8") as f:
        f.write(json.dumps(rec, ensure_ascii=False) + "\n")


def telegram(text):
    """Send a message. Returns (ok, message_without_secrets)."""
    import requests
    env = load_env()
    tok, chat = env.get("TELEGRAM_BOT_TOKEN", ""), env.get("TELEGRAM_CHAT_ID", "")
    if not tok or not chat:
        return False, "TELEGRAM_BOT_TOKEN / TELEGRAM_CHAT_ID missing in .env"
    try:
        r = requests.post(f"https://api.telegram.org/bot{tok}/sendMessage",
                          data={"chat_id": chat, "text": text}, timeout=20)
        return r.ok, f"HTTP {r.status_code}"
    except Exception as e:  # never include the URL (it contains the token)
        return False, type(e).__name__


if __name__ == "__main__":
    # `python -X utf8 common.py telegram-test`
    import sys
    if sys.argv[1:] == ["telegram-test"]:
        ok, msg = telegram("MyData .env OK")
        audit("telegram", "TELEGRAM_TEST", 0, "SUCCESS" if ok else f"ERROR {msg}")
        print("sent" if ok else f"failed: {msg}")
    else:
        print("queue:", queue())


def pid_alive(pid):
    """True if a process with this PID is running (safe on Windows: never signals the process)."""
    try:
        pid = int(pid)
    except (TypeError, ValueError):
        return False
    if pid <= 0:
        return False
    if os.name == "nt":   # os.kill(pid, 0) would END the process on Windows; ask the kernel instead
        import ctypes
        k = ctypes.windll.kernel32
        h = k.OpenProcess(0x1000, False, pid)          # PROCESS_QUERY_LIMITED_INFORMATION
        if not h:
            return False
        code = ctypes.c_ulong()
        ok = k.GetExitCodeProcess(h, ctypes.byref(code))
        k.CloseHandle(h)
        return bool(ok) and code.value == 259          # STILL_ACTIVE
    try:
        os.kill(pid, 0)
        return True
    except OSError:
        return False
