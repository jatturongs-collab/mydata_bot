"""Registry: remembers every item ever added (no duplicates) and 'last fetched' watermarks (fetch only what is new).
SQLite file: data/registry.db
"""
import hashlib, sqlite3
from datetime import datetime
from pathlib import Path
from common import DATA_DIR

DB = DATA_DIR / "registry.db"


def _c():
    DB.parent.mkdir(parents=True, exist_ok=True)
    c = sqlite3.connect(DB)
    c.execute("""CREATE TABLE IF NOT EXISTS items(
        source_key TEXT PRIMARY KEY, sha256 TEXT, path TEXT, kind TEXT, ticker TEXT, first_seen TEXT)""")
    c.execute("CREATE INDEX IF NOT EXISTS ix_items_sha ON items(sha256)")
    c.execute("""CREATE TABLE IF NOT EXISTS watermarks(
        source TEXT, ticker TEXT, last_value TEXT, updated TEXT, PRIMARY KEY(source, ticker))""")
    return c


def sha256_of(path) -> str:
    h = hashlib.sha256()
    with Path(path).open("rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest()


def norm_url(u: str) -> str:
    """Normalise a URL so the same page is recognised twice (no scheme/www/fragment/utm params)."""
    from urllib.parse import urlsplit, parse_qsl, urlencode
    p = urlsplit(u.strip())
    q = urlencode([(k, v) for k, v in parse_qsl(p.query) if not k.lower().startswith("utm_") and k.lower() not in {"fbclid", "si"}])
    host = p.netloc.lower().removeprefix("www.")
    return f"{host}{p.path.rstrip('/')}" + (f"?{q}" if q else "")


def find(source_key=None, sha=None):
    """Return existing (source_key, path) if this key or content hash is already registered, else None."""
    c = _c()
    if source_key:
        r = c.execute("SELECT source_key, path FROM items WHERE source_key=?", (source_key,)).fetchone()
        if r:
            return r
    if sha:
        r = c.execute("SELECT source_key, path FROM items WHERE sha256=?", (sha,)).fetchone()
        if r:
            return r
    return None


def find_live(source_key=None, sha=None):
    """find(), but only while the registered file still exists. A lake folder deleted for a fresh start leaves its
    rows behind; they must not mark the item as 'already there' (TRT 2026-12-02: filings and AGM papers skipped)."""
    c = _c()
    rows = []
    if source_key:
        rows += c.execute("SELECT source_key, path FROM items WHERE source_key=?", (source_key,)).fetchall()
    if sha:
        rows += c.execute("SELECT source_key, path FROM items WHERE sha256=?", (sha,)).fetchall()
    for r in rows:
        if r[1] and Path(r[1]).is_file():
            return r
    return None


def register(source_key, path, kind, ticker, sha=None):
    c = _c()
    c.execute("INSERT OR IGNORE INTO items VALUES(?,?,?,?,?,?)",
              (source_key, sha or sha256_of(path), str(path), kind, ticker, datetime.now().isoformat(timespec="seconds")))
    c.commit()


def get_mark(source, ticker="*"):
    r = _c().execute("SELECT last_value FROM watermarks WHERE source=? AND ticker=?", (source, ticker)).fetchone()
    return r[0] if r else None


def set_mark(source, value, ticker="*"):
    c = _c()
    c.execute("INSERT OR REPLACE INTO watermarks VALUES(?,?,?,?)",
              (source, ticker, value, datetime.now().isoformat(timespec="seconds")))
    c.commit()


if __name__ == "__main__":
    assert norm_url("https://www.youtube.com/watch?v=abc&utm_source=x#t=5") == "youtube.com/watch?v=abc"
    print("registry.py self-test OK;", DB)
