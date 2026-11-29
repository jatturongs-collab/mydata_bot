r"""news_status.py - what is NEW per stock, for the News status board and the daily run summary (owner 2026-11-21).

A flag is lit from the moment an item arrives until the owner presses "mark seen" for that stock + flag.

    python -X utf8 scripts\news_status.py              # holdlist: lit flags per stock (text)
    python -X utf8 scripts\news_status.py --list watchlist

Sources (read-only):
  lake files   data/registry.db items(path, ticker, first_seen) under <lake>/TH/<T>/{filings,transcripts,references}
  News         data/set_news.db news + news_symbol (SET announcements)
  IR           data/ir_web/<T>/plan.csv rows with status NEW (dry run found them; waiting for --apply)
Seen marks     data/news_status.db seen(ticker, flag, seen_at). On first use everything already there counts as seen.
"""
import argparse, csv, re, sqlite3, sys
from datetime import datetime
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import common                                   # noqa: E402

FLAGS = ("News", "FS", "Opp", "ThaiVI", "Broker", "Jump+", "One", "IR", "Other")
LAYERS = ("filings", "transcripts", "references")
TYPE_FLAG = {"FS": "FS", "MDA": "FS", "One-Report": "One", "Oppday": "Opp", "JUMP-plus": "Jump+",
             "BROKER": "Broker", "THAIVI": "ThaiVI", "NEWS": "News", "IR": "IR"}
DERIVED = {"MANIFEST.md", "manifest.json", "broker_research.md"}
DOC_EXT = {".pdf", ".docx", ".xlsx", ".xls", ".pptx", ".doc"}


def _db():
    return common.DATA_DIR / "news_status.db"


def _registry_db():
    return common.DATA_DIR / "registry.db"


def _news_db():
    return common.DATA_DIR / "set_news.db"


def _ir_dir():
    return common.DATA_DIR / "ir_web"


def now():
    return datetime.now().isoformat(timespec="seconds")


def ts(s):
    """Comparable local timestamp 'YYYY-MM-DDTHH:MM:SS' (drops a +07:00 suffix)."""
    return (s or "")[:19].replace(" ", "T")


# ---------------------------------------------------------------- classification
def flag_of(name):
    """File name -> flag, or None for derived files. Name standard: YYYY-MM-DD_<TYPE>_..."""
    if name in DERIVED or name.endswith(".card.md"):
        return None
    parts = name.split("_")
    return TYPE_FLAG.get(parts[1], "Other") if len(parts) > 1 else "Other"


def item_key(name, flag):
    """Files that belong to one document collapse to one item: twins (.pdf + .txt) and a ThaiVI run (8 files)."""
    stem = re.sub(r"\.[^.]+$", "", name)
    if flag == "ThaiVI":
        return f"ThaiVI {name[:10]}"
    return stem


# ---------------------------------------------------------------- seen marks
def _seen_conn():
    p = _db()
    p.parent.mkdir(parents=True, exist_ok=True)
    c = sqlite3.connect(p)
    c.execute("CREATE TABLE IF NOT EXISTS seen(ticker TEXT, flag TEXT, seen_at TEXT, PRIMARY KEY(ticker, flag))")
    c.execute("CREATE TABLE IF NOT EXISTS meta(k TEXT PRIMARY KEY, v TEXT)")
    if not c.execute("SELECT 1 FROM meta WHERE k='baseline'").fetchone():
        c.execute("INSERT INTO meta VALUES ('baseline', ?)", (now(),))     # first use: all older items count as seen
        c.commit()
    return c


def seen_marks():
    """-> (baseline, {(ticker, flag): seen_at})"""
    c = _seen_conn()
    try:
        base = c.execute("SELECT v FROM meta WHERE k='baseline'").fetchone()[0]
        return base, {(t, f): s for t, f, s in c.execute("SELECT ticker, flag, seen_at FROM seen")}
    finally:
        c.close()


def mark_seen(ticker, flag=None, when=None):
    """Mark one flag (or all flags) of a stock as seen now."""
    when = when or now()
    c = _seen_conn()
    try:
        for f in ([flag] if flag else FLAGS):
            c.execute("INSERT INTO seen VALUES (?, ?, ?) ON CONFLICT(ticker, flag) DO UPDATE SET seen_at=excluded.seen_at",
                      (ticker.upper(), f, when))
        c.commit()
    finally:
        c.close()
    common.audit(ticker.upper(), "NEWS_STATUS_SEEN", 0, "SUCCESS", actor="DASHBOARD")


# ---------------------------------------------------------------- items per source
def lake_items(tickers, since):
    """{(T, flag): {key: {'when','title','path'}}} for lake files first seen after `since`."""
    out = {}
    if not _registry_db().is_file() or not tickers:
        return out
    c = sqlite3.connect(f"file:{_registry_db()}?mode=ro", uri=True)
    try:
        q = ",".join("?" * len(tickers))
        rows = c.execute(f"SELECT path, ticker, MIN(first_seen) FROM items WHERE ticker IN ({q}) AND first_seen > ? "
                         "GROUP BY path, ticker", (*tickers, since)).fetchall()
    finally:
        c.close()
    base = common.LAKE / "TH"
    for path, t, first in rows:
        p = Path(path.replace("/mnt/d/", "D:/")) if path else None
        try:
            rel = p.relative_to(base / t)
        except (ValueError, TypeError):
            continue
        if not rel.parts or rel.parts[0] not in LAYERS or any(x.startswith("_") for x in rel.parts[:-1]):
            continue
        f = flag_of(p.name)
        if not f:
            continue
        if f == "Other" and any(x.lower().startswith("broker") for x in rel.parts[1:-1]):
            f = "Broker"                                    # e.g. references\broker_pdf\2026-10-21_KS.txt
        k = item_key(p.name, f)
        cur = out.setdefault((t, f), {}).get(k)
        if cur is None or (p.suffix.lower() in DOC_EXT and Path(cur["path"]).suffix.lower() not in DOC_EXT):
            out[(t, f)][k] = {"when": ts(first), "title": k, "path": str(p)}
    return out


def news_items(tickers, since):
    out = {}
    if not _news_db().is_file() or not tickers:
        return out
    c = sqlite3.connect(f"file:{_news_db()}?mode=ro", uri=True)
    try:
        q = ",".join("?" * len(tickers))
        rows = c.execute(f"SELECT s.symbol, n.id, n.datetime, n.headline, n.url FROM news n JOIN news_symbol s "
                         f"ON s.news_id=n.id WHERE s.symbol IN ({q}) AND substr(n.datetime,1,19) > ?",
                         (*tickers, ts(since))).fetchall()
    finally:
        c.close()
    for t, nid, when, head, url in rows:
        out.setdefault((t, "News"), {})[nid] = {"when": ts(when), "title": head, "path": url}
    return out


def ir_items(tickers):
    """NEW rows of each stock's last IR dry run; 'when' = plan.csv time (rows wait until --apply)."""
    out = {}
    for t in tickers:
        plan = _ir_dir() / t / "plan.csv"
        if not plan.is_file():
            continue
        when = datetime.fromtimestamp(plan.stat().st_mtime).isoformat(timespec="seconds")
        with plan.open(encoding="utf-8-sig", newline="") as h:
            for r in csv.DictReader(h):
                if r.get("status") == "NEW":
                    key = r.get("sha256") or r.get("url")
                    out.setdefault((t, "IR"), {})[key] = {"when": when, "title": f"{r.get('date', '')} {r.get('title_en') or r.get('title_th') or ''} (waiting to apply)".strip(),
                                                          "path": r.get("url", "")}
    return out


# ---------------------------------------------------------------- the board
def flags_for(tickers):
    """{T: {flag: [items newest first]}} - only items newer than that stock + flag's seen mark (or the baseline)."""
    tickers = [t.upper() for t in tickers]
    base, seen = seen_marks()
    oldest = min([base, *seen.values()]) if seen else base
    found = {}
    for part in (lake_items(tickers, oldest), news_items(tickers, oldest), ir_items(tickers)):
        for k, v in part.items():
            found.setdefault(k, {}).update(v)
    board = {t: {f: [] for f in FLAGS} for t in tickers}
    for (t, f), items in found.items():
        mark = seen.get((t, f), base)
        new = [i for i in items.values() if i["when"] > mark]
        if t in board:
            board[t][f] = sorted(new, key=lambda i: i["when"], reverse=True)
    return board


def rows_of(tickers, per_row=10):
    """Split a list into rows of `per_row` (40 stocks -> 4 rows)."""
    return [tickers[i:i + per_row] for i in range(0, len(tickers), per_row)]


def summary(board):
    """'BH FS 1, CPALL Broker 3' for lit flags (Telegram / log)."""
    parts = [f"{t} {f} {len(v)}" for t, fl in board.items() for f, v in fl.items() if v]
    return ", ".join(parts)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--list", default="holdlist", choices=("holdlist", "watchlist", "queue"))
    a = ap.parse_args()
    tickers = common.queue() if a.list == "queue" else common.read_list(a.list)
    board = flags_for(tickers)
    for t, fl in board.items():
        lit = [f"{f}:{len(v)}" for f, v in fl.items() if v]
        if lit:
            print(f"{t:8} {' '.join(lit)}")
    print(f"{sum(1 for fl in board.values() if any(fl.values()))} of {len(board)} stocks have something new")


if __name__ == "__main__":
    main()
