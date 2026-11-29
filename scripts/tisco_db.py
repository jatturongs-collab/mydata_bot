#!/usr/bin/env python3
"""tisco_db.py - Tisco e-Research papers: download record, inbox / archive, settings, and the local receiver.

Tisco needs the owner's sign-in, so PDFs are fetched inside the signed-in browser (Claude's browser pane) and POSTed
to the receiver here, which saves them create-only in the inbox and records each one in data/tisco.db. A paper whose
Tisco file name is in tisco.db is never downloaded again (GET /seen gives the browser the list to skip).
fetch_broker --step tisco then files papers of the chosen list into the lake and moves inbox PDFs to the archive.

    python -X utf8 tisco_db.py serve      # receiver on 127.0.0.1 (free port, printed as "PORT n")
    python -X utf8 tisco_db.py import     # once: old *.json list files in the inbox -> tisco.db
    python -X utf8 tisco_db.py status
"""
import hashlib
import json
import re
import shutil
import sqlite3
import subprocess
import sys
import threading
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import quote, unquote

from common import CFG, DATA_DIR, LAKE, audit, read_list

INBOX = Path(CFG.get("tisco_inbox_dir") or LAKE / "etc" / "tisco_broker")
ARCHIVE = Path(CFG.get("tisco_archive_dir") or INBOX)
DB = DATA_DIR / "tisco.db"
PREFS = DATA_DIR / "tisco_prefs.json"
ALL_LIST = LAKE / "all-list-TH.txt"
ORIGIN = "https://online.tiscosec.com"
SCOPES = ("holdlist", "watchlist", "alllist", "stock")
DEFAULT_PREFS = {"mode": "ask", "scope": "holdlist", "tickers": []}
AUTO_EVERY = 50                     # auto mode: distribute after every N new downloads (and at the end)


def now():
    return datetime.now().isoformat(timespec="seconds")


def connect():
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    c = sqlite3.connect(DB, timeout=30)
    c.row_factory = sqlite3.Row
    c.execute("""CREATE TABLE IF NOT EXISTS papers(
        file_name TEXT PRIMARY KEY,      -- Tisco's own name, e.g. CORE26110190.pdf (the no-repeat key)
        page_code TEXT, date TEXT, ticker TEXT, title TEXT, url TEXT,
        saved_as TEXT,                   -- <date>_<TICKER>_<file_name>
        location TEXT,                   -- inbox | archive
        filed INTEGER DEFAULT 0,         -- 1 = in the lake (or a duplicate of a lake paper)
        lake_file TEXT, downloaded_at TEXT, updated_at TEXT)""")
    return c


# ---------------------------------------------------------------- settings
def prefs():
    try:
        p = {**DEFAULT_PREFS, **json.loads(PREFS.read_text(encoding="utf-8"))}
    except Exception:
        p = dict(DEFAULT_PREFS)
    if p["scope"] not in SCOPES:
        p["scope"] = "holdlist"
    return p


def save_prefs(**kw):
    p = {**prefs(), **kw}
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    PREFS.write_text(json.dumps(p, ensure_ascii=False, indent=1), encoding="utf-8")
    return p


def scope_tickers(scope=None, tickers=None):
    """The stocks papers are filed for; blacklist always removed (zone rule PENDING-3)."""
    p = prefs()
    scope = scope or p["scope"]
    if scope == "stock":
        out = [t.upper() for t in (tickers if tickers is not None else p["tickers"])]
    elif scope == "alllist":
        out = [l.split("#")[0].strip().upper() for l in ALL_LIST.read_text(encoding="utf-8").splitlines()
               if l.split("#")[0].strip()] if ALL_LIST.is_file() else []
    else:
        out = read_list(scope)
    bl = set(read_list("blacklist"))
    return {t for t in out if t and t not in bl}


# ---------------------------------------------------------------- records
def ticker_of(title):
    return re.sub(r"[^A-Za-z0-9]", "", (title or "").strip().split(" (")[0]).upper() or "UNK"


def saved_name(date, ticker, file_name):
    """Older Tisco names carry spaces ("CPN 191111.pdf"): '_' in our file name, the record keeps Tisco's own."""
    return f"{date}_{ticker}_{re.sub(r'[^A-Za-z0-9_.-]+', '_', file_name)}"


def path_of(row):
    return (INBOX if row["location"] == "inbox" else ARCHIVE) / row["saved_as"]


def record(c, file_name, page_code, date, ticker, title, url, saved_as, location="inbox"):
    c.execute("INSERT OR IGNORE INTO papers(file_name, page_code, date, ticker, title, url, saved_as, location, "
              "downloaded_at, updated_at) VALUES(?,?,?,?,?,?,?,?,?,?)",
              (file_name, page_code, date, ticker, title, url, saved_as, location, now(), now()))
    c.commit()


def seen(c):
    return [r[0] for r in c.execute("SELECT file_name FROM papers")]


def import_lists(c):
    """Old *.json list files (first 550 papers, 2026-11-21) -> tisco.db. Safe to run again."""
    n = 0
    for mf in sorted(INBOX.glob("*.json")):
        try:
            rows = json.loads(mf.read_text(encoding="utf-8"))
        except Exception:
            continue
        for it in rows if isinstance(rows, list) else []:
            if not it.get("source_file"):
                continue
            loc = "inbox" if (INBOX / it["saved_as"]).is_file() else "archive"
            before = c.total_changes
            record(c, it["source_file"], "0431", it["date"], it["ticker"].upper(), it["title"], it["url"],
                   it["saved_as"], loc)
            n += c.total_changes - before
    return n


def sha256(p):
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest()


def move_to_archive(c, row):
    """Inbox -> archive: copy, sha256 check, then remove the inbox copy. Never overwrites a different file."""
    src, dst = INBOX / row["saved_as"], ARCHIVE / row["saved_as"]
    if not src.is_file():
        return False
    ARCHIVE.mkdir(parents=True, exist_ok=True)
    if dst.exists():
        if sha256(dst) != sha256(src):
            raise RuntimeError(f"archive already has a different {dst.name}")
    else:
        tmp = dst.with_suffix(dst.suffix + ".part")
        shutil.copyfile(src, tmp)
        if sha256(tmp) != sha256(src):
            tmp.unlink(missing_ok=True)
            raise RuntimeError(f"copy of {src.name} to the archive does not match its sha256")
        tmp.replace(dst)
    src.unlink()
    c.execute("UPDATE papers SET location='archive', updated_at=? WHERE file_name=?", (now(), row["file_name"]))
    c.commit()
    return True


# ---------------------------------------------------------------- receiver
class _State:
    new = 0
    lock = threading.Lock()
    dist = None                         # running distribute subprocess


def _distribute_async(why):
    if prefs()["mode"] != "auto":
        return
    with _State.lock:
        if _State.dist and _State.dist.poll() is None:
            return                       # one at a time; the next trigger picks up what is left
        here = Path(__file__).parent
        _State.dist = subprocess.Popen([sys.executable, "-X", "utf8", str(here / "fetch_broker.py"),
                                        "--step", "tisco", "export", "--actor", "TISCO_AUTO"], cwd=str(here))
    print(f"auto distribute started ({why})", flush=True)


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def _send(self, code, obj):
        body = json.dumps(obj).encode()
        self.send_response(code)
        self.send_header("Access-Control-Allow-Origin", ORIGIN)
        self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type, X-File, X-Date, X-Title, X-Page")
        self.send_header("Access-Control-Allow-Private-Network", "true")
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(body)

    def do_OPTIONS(self):
        self._send(204, {})

    def do_GET(self):
        if self.path.startswith("/seen"):
            c = connect()
            try:
                self._send(200, seen(c))
            finally:
                c.close()
        else:
            self._send(404, {})

    def do_POST(self):
        data = self.rfile.read(int(self.headers.get("Content-Length", 0)))
        if self.path.startswith("/done"):
            audit("TISCO", "tisco download (run end)", files=_State.new, actor="CLAUDE_BROWSER")
            _distribute_async("run end")
            return self._send(200, {"new": _State.new})
        fn = self.headers.get("X-File", "")
        date = self.headers.get("X-Date", "")
        title = unquote(self.headers.get("X-Title", ""))
        page = self.headers.get("X-Page", "0431")
        fn = unquote(fn)
        m = re.fullmatch(r"(1[45]\d\d)(-\d\d-\d\d)", date)        # Tisco's "07/10/1482": B.E. converted twice
        if m:
            date = f"{int(m.group(1)) + 543}{m.group(2)}"
        if not (re.fullmatch(r"[A-Za-z0-9_.\- ]+\.pdf", fn, re.I) and re.fullmatch(r"20\d\d-\d\d-\d\d", date)
                and data[:5] == b"%PDF-"):
            return self._send(400, {"file": fn, "status": "bad"})
        t = ticker_of(title)
        name = saved_name(date, t, fn)
        c = connect()
        try:
            if c.execute("SELECT 1 FROM papers WHERE file_name=?", (fn,)).fetchone():
                return self._send(200, {"file": fn, "status": "seen"})
            INBOX.mkdir(parents=True, exist_ok=True)
            p = INBOX / name
            if not p.exists():
                with open(p, "xb") as f:
                    f.write(data)
            record(c, fn, page, date, t, title, f"{ORIGIN}/er3/Download.do?pageCode={page}&fileName={quote(fn)}", name)
        finally:
            c.close()
        _State.new += 1
        print(f"saved {name} {len(data)}", flush=True)
        if _State.new % AUTO_EVERY == 0:
            audit("TISCO", "tisco download", files=AUTO_EVERY, actor="CLAUDE_BROWSER")
            _distribute_async(f"{_State.new} new")
        self._send(200, {"file": fn, "status": "saved"})


def serve():
    c = connect()
    import_lists(c)
    c.close()
    srv = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    print("PORT", srv.server_address[1], flush=True)
    srv.serve_forever()


def status():
    c = connect()
    try:
        r = c.execute("SELECT COUNT(*) n, SUM(location='inbox') inbox, SUM(location='archive') archive, "
                      "SUM(filed) filed, MIN(date) oldest, MAX(date) newest FROM papers").fetchone()
        return dict(r)
    finally:
        c.close()


if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else "status"
    if cmd == "serve":
        serve()
    elif cmd == "import":
        c = connect(); print("imported", import_lists(c)); c.close()
    else:
        print(status())
