"""thaivi_db.py - ThaiVI posts in SQLite (data\\thaivi.db), author levels, run tracking, backfill and queries.
No network. fetch_thaivi.py writes here after every fetch; the dashboard reads it.

    python -X utf8 scripts\\thaivi_db.py backfill --holdlist          # load saved JSON (data\\thaivi or Thstock, read-only)
    python -X utf8 scripts\\thaivi_db.py backfill BH,CPALL
    python -X utf8 scripts\\thaivi_db.py level 3 --since 2026-11-01    # posts of one level, all stocks, newest first
    python -X utf8 scripts\\thaivi_db.py level 1 --ticker BH --full
    python -X utf8 scripts\\thaivi_db.py author firstee
    python -X utf8 scripts\\thaivi_db.py search "ประกันสังคม" --level 3
    python -X utf8 scripts\\thaivi_db.py stats

Author levels come from config\\thaivi_authors.txt ([L1] [L3] [SKIP]; everyone else L4). They are applied when
reading, so editing the file changes every later output without rewriting the database.
A post is one row, keyed by (topic_id, post_num); board_id (the board's permanent post id) is filled when the page
is fetched and is used to recognise a post whose number shifted after an earlier post was deleted.
Likes never go down from a missed reading; likes_history gets a row only when a count changes.
"""
import argparse
import hashlib
import json
import os
import re
import sqlite3
import sys
from datetime import datetime
from pathlib import Path

import common

DB = common.DATA_DIR / "thaivi.db"
AUTHORS_FILE = common.ROOT / "config" / "thaivi_authors.txt"
BOARD_URL = "https://board.thaivi.org"
LEVEL_ORDER = ("L1", "L3", "L4")
LEVEL_LABEL = {"L1": "👑 Level 1-2 Star VIP & institutional", "L3": "💎 Level 3 Elite community",
               "L4": "👥 Level 4 General community", "ALL": "🌐 Overall (without skipped accounts)",
               "SKIP": "🚫 Skipped accounts"}
LEVEL_ICON = {"L1": "👑", "L3": "💎", "L4": "", "SKIP": "🚫"}

SCHEMA = """
CREATE TABLE IF NOT EXISTS topics(
    topic_id TEXT PRIMARY KEY, ticker TEXT, title TEXT, url TEXT, total_pages INTEGER, last_fetched TEXT);
CREATE TABLE IF NOT EXISTS posts(
    topic_id TEXT NOT NULL, post_num INTEGER NOT NULL, board_id INTEGER, ticker TEXT NOT NULL, page INTEGER,
    author TEXT, role TEXT, datetime TEXT, date_raw TEXT, likes INTEGER DEFAULT 0, comments INTEGER DEFAULT 0,
    content TEXT, content_sha TEXT, kind TEXT, first_seen TEXT, last_seen TEXT,
    PRIMARY KEY(topic_id, post_num));
CREATE UNIQUE INDEX IF NOT EXISTS ix_posts_board ON posts(board_id) WHERE board_id IS NOT NULL;
CREATE INDEX IF NOT EXISTS ix_posts_ticker ON posts(ticker, datetime);
CREATE INDEX IF NOT EXISTS ix_posts_author ON posts(author COLLATE NOCASE, datetime);
CREATE TABLE IF NOT EXISTS likes_history(topic_id TEXT, post_num INTEGER, seen_at TEXT, likes INTEGER);
CREATE TABLE IF NOT EXISTS runs(
    run_id INTEGER PRIMARY KEY AUTOINCREMENT, started TEXT, finished TEXT, actor TEXT, mode TEXT,
    total INTEGER, pid INTEGER, status TEXT, note TEXT);
CREATE TABLE IF NOT EXISTS run_items(
    run_id INTEGER, ticker TEXT, started TEXT, finished TEXT, pages_fetched INTEGER, posts INTEGER,
    new_posts INTEGER, new_l1 INTEGER, new_l3 INTEGER, lake_files INTEGER, status TEXT, note TEXT,
    PRIMARY KEY(run_id, ticker));
CREATE VIRTUAL TABLE IF NOT EXISTS posts_fts USING fts5(
    content, author, ticker, content='posts', content_rowid='rowid', tokenize='trigram');
CREATE TRIGGER IF NOT EXISTS posts_ai AFTER INSERT ON posts BEGIN
    INSERT INTO posts_fts(rowid, content, author, ticker) VALUES (new.rowid, new.content, new.author, new.ticker); END;
CREATE TRIGGER IF NOT EXISTS posts_ad AFTER DELETE ON posts BEGIN
    INSERT INTO posts_fts(posts_fts, rowid, content, author, ticker) VALUES ('delete', old.rowid, old.content, old.author, old.ticker); END;
CREATE TRIGGER IF NOT EXISTS posts_au AFTER UPDATE OF content, author, ticker ON posts BEGIN
    INSERT INTO posts_fts(posts_fts, rowid, content, author, ticker) VALUES ('delete', old.rowid, old.content, old.author, old.ticker);
    INSERT INTO posts_fts(rowid, content, author, ticker) VALUES (new.rowid, new.content, new.author, new.ticker); END;
"""

FIRSTHAND = re.compile(r'(สอบถาม\s*IR|ถาม\s*IR|IR\s*(แจ้ง|ให้ข้อมูล|บอก)|company visit|ไป\s*visit|ไปเยี่ยม|ได้มีโอกาส|'
                       r'คุยกับ(บริษัท|IR|ผู้บริหาร)|ฟังจาก\s*opp|ไปประชุม)', re.I)
REPOST = re.compile(r'(Source\s*[-:]|ที่มา\s*[:：]|https?://|บล\.|บทวิเคราะห์|ราคาเป้าหมาย|แนะนำ\s*["“]?(ซื้อ|ถือ|ขาย)|'
                    r'efinance|kaohoon|ข่าวหุ้น|มิติหุ้น|ทันหุ้น|กรุงเทพธุรกิจ|ประชาชาติ|IQ สำนัก|SEC News|\*คำเตือน)', re.I)


# ---------------------------------------------------------------- author levels
def load_levels(path=None):
    """{casefolded name: 'L1' | 'L3' | 'SKIP'}; the first section a name appears in wins."""
    f = Path(path or AUTHORS_FILE)
    out, sec = {}, None
    if not f.is_file():
        return out
    for line in f.read_text(encoding="utf-8").splitlines():
        s = line.split("#")[0].strip()
        if not s:
            continue
        m = re.fullmatch(r"\[(L1|L3|SKIP)\]", s, re.I)
        if m:
            sec = m.group(1).upper()
        elif sec:
            out.setdefault(s.casefold(), sec)
    return out


def level_of(author, levels):
    return levels.get((author or "").casefold(), "L4")


def post_kind(content):
    c = content or ""
    if FIRSTHAND.search(c):
        return "member-firsthand"
    if REPOST.search(c[:600]):
        return "repost"
    return "member-reply" if "เขียน:" in c[:400] else "member"


def post_link(topic_id, post_num=None, board_id=None):
    if board_id:
        return f"{BOARD_URL}/viewtopic.php?p={board_id}#p{board_id}"
    start = ((int(post_num) - 1) // 30) * 30 if post_num else 0
    return f"{BOARD_URL}/viewtopic.php?t={topic_id}&start={start}"


# ---------------------------------------------------------------- connection + writes
def connect(path=None, readonly=False):
    p = Path(path or DB)
    if readonly:
        if not p.is_file():
            return None
        c = sqlite3.connect(f"file:{p.as_posix()}?mode=ro", uri=True, timeout=10)
    else:
        p.parent.mkdir(parents=True, exist_ok=True)
        c = sqlite3.connect(p, timeout=30)
        c.execute("PRAGMA journal_mode=WAL")      # the dashboard reads while a fetch writes
        c.executescript(SCHEMA)
    c.row_factory = sqlite3.Row
    return c


def _sha(text):
    return hashlib.sha1((text or "").encode("utf-8")).hexdigest()


def _now():
    return datetime.now().isoformat(timespec="seconds")


def upsert_posts(c, ticker, topic, posts, seen_at=None):
    """Save one thread's posts. Returns the posts that were not in the database before (dicts as given).
    topic: {topic_id, title, base_url, total_pages}. Each post: post_num, author, likes, ... and optional board_id."""
    seen_at = seen_at or _now()
    T, tid = ticker.upper(), str(topic["topic_id"])
    c.execute("""INSERT INTO topics VALUES(?,?,?,?,?,?) ON CONFLICT(topic_id) DO UPDATE SET ticker=excluded.ticker,
                 title=excluded.title, url=excluded.url, total_pages=excluded.total_pages,
                 last_fetched=excluded.last_fetched""",
              (tid, T, topic.get("title"), topic.get("base_url"), topic.get("total_pages"), seen_at))
    new = []
    for p in sorted(posts, key=lambda x: int(x["post_num"])):
        pn, bid = int(p["post_num"]), p.get("board_id")
        bid = int(bid) if bid else None
        content = p.get("content", "") or ""
        if bid:   # a known post now at another number: an earlier post was deleted on the board
            moved = c.execute("SELECT post_num FROM posts WHERE board_id=?", (bid,)).fetchone()
            if moved and moved[0] != pn:
                c.execute("DELETE FROM posts WHERE topic_id=? AND post_num=?", (tid, pn))
                c.execute("UPDATE posts SET post_num=? WHERE board_id=?", (pn, bid))
        row = c.execute("SELECT likes, board_id FROM posts WHERE topic_id=? AND post_num=?", (tid, pn)).fetchone()
        if row is not None and row["board_id"] and bid and row["board_id"] != bid:
            c.execute("DELETE FROM posts WHERE topic_id=? AND post_num=?", (tid, pn))   # a different post took this number
            row = None
        likes = int(p.get("likes") or 0)
        if row is None:
            c.execute("""INSERT INTO posts(topic_id, post_num, board_id, ticker, page, author, role, datetime, date_raw,
                         likes, comments, content, content_sha, kind, first_seen, last_seen)
                         VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                      (tid, pn, bid, T, p.get("page"), p.get("author", ""), p.get("role", ""), p.get("datetime"),
                       p.get("date", ""), likes, int(p.get("comments") or 0), content, _sha(content),
                       post_kind(content), seen_at, seen_at))
            if likes:
                c.execute("INSERT INTO likes_history VALUES(?,?,?,?)", (tid, pn, seen_at, likes))
            new.append(p)
        else:
            best = max(likes, row["likes"] or 0)    # a missed reading never lowers a count
            c.execute("""UPDATE posts SET board_id=COALESCE(?, board_id), ticker=?, page=?, author=?, role=?,
                         datetime=COALESCE(?, datetime), date_raw=?, likes=?, comments=MAX(comments, ?),
                         content=?, content_sha=?, kind=?, last_seen=? WHERE topic_id=? AND post_num=?""",
                      (bid, T, p.get("page"), p.get("author", ""), p.get("role", ""), p.get("datetime"),
                       p.get("date", ""), best, int(p.get("comments") or 0), content, _sha(content),
                       post_kind(content), seen_at, tid, pn))
            if best != (row["likes"] or 0):
                c.execute("INSERT INTO likes_history VALUES(?,?,?,?)", (tid, pn, seen_at, best))
    c.commit()
    return new


def known_likes(c, topic_id):
    return {r[0]: r[1] for r in c.execute("SELECT post_num, likes FROM posts WHERE topic_id=? AND likes>0", (str(topic_id),))}


def ticker_posts(c, ticker):
    return [dict(r) for r in c.execute("SELECT * FROM posts WHERE ticker=? ORDER BY topic_id, post_num", (ticker.upper(),))]


# ---------------------------------------------------------------- run tracking (dashboard progress)
def start_run(c, actor, mode, total, pid=None):
    cur = c.execute("INSERT INTO runs(started, actor, mode, total, pid, status) VALUES(?,?,?,?,?,?)",
                    (_now(), actor, mode, total, pid or os.getpid(), "RUNNING"))
    c.commit()
    return cur.lastrowid


def item_start(c, run_id, ticker):
    c.execute("INSERT OR REPLACE INTO run_items(run_id, ticker, started, status) VALUES(?,?,?,?)",
              (run_id, ticker, _now(), "RUNNING"))
    c.commit()


def item_done(c, run_id, ticker, status, pages_fetched=0, posts=0, new_posts=0, new_l1=0, new_l3=0,
              lake_files=0, note=""):
    c.execute("""UPDATE run_items SET finished=?, status=?, pages_fetched=?, posts=?, new_posts=?, new_l1=?, new_l3=?,
                 lake_files=?, note=? WHERE run_id=? AND ticker=?""",
              (_now(), status, pages_fetched, posts, new_posts, new_l1, new_l3, lake_files, note[:300], run_id, ticker))
    c.commit()


def finish_run(c, run_id, status, note=""):
    c.execute("UPDATE runs SET finished=?, status=?, note=? WHERE run_id=?", (_now(), status, note[:300], run_id))
    c.commit()


def last_run(c):
    r = c.execute("SELECT * FROM runs ORDER BY run_id DESC LIMIT 1").fetchone()
    if not r:
        return None, []
    items = [dict(x) for x in c.execute("SELECT * FROM run_items WHERE run_id=? ORDER BY started", (r["run_id"],))]
    return dict(r), items


# ---------------------------------------------------------------- queries
def query(c, level=None, author=None, text=None, since=None, ticker=None, limit=50, include_skip=False):
    """Posts newest first, each with 'level'. level: 'L1' | 'L3' | 'L4' (applied from the config file)."""
    levels = load_levels()
    where, args = [], []
    if author:
        where.append("p.author = ? COLLATE NOCASE")
        args.append(author)
    if since:
        where.append("p.datetime >= ?")
        args.append(since)
    if ticker:
        where.append("p.ticker = ?")
        args.append(ticker.upper())
    if level:
        names = [n for n, l in levels.items() if l == level]
        if level == "L4":
            skip = [n for n, l in levels.items() if l in ("L1", "L3", "SKIP")]
            if skip:
                where.append(f"lower(p.author) NOT IN ({','.join('?' * len(skip))})")
                args += skip
        else:
            if not names:
                return []
            where.append(f"lower(p.author) IN ({','.join('?' * len(names))})")
            args += names
    src = "posts p"
    if text:
        if len(text) >= 3:   # trigram index needs 3+ characters
            src = "posts p JOIN posts_fts f ON f.rowid = p.rowid"
            where.append("posts_fts MATCH ?")
            args.append('"' + text.replace('"', '""') + '"')
        else:
            where.append("p.content LIKE ?")
            args.append(f"%{text}%")
    sql = f"SELECT p.* FROM {src}" + (" WHERE " + " AND ".join(where) if where else "") + \
          " ORDER BY p.datetime DESC, p.post_num DESC LIMIT ?"
    out = []
    for r in c.execute(sql, [*args, int(limit) * 3 if not include_skip else int(limit)]):
        d = dict(r)
        d["level"] = level_of(d["author"], levels)
        if d["level"] == "SKIP" and not include_skip and level is None:
            continue
        out.append(d)
        if len(out) >= limit:
            break
    return out


def fmt_post(p, full=False, width=300):
    icon = LEVEL_ICON.get(p.get("level", ""), "")
    head = (f"[{p['ticker']}] #{p['post_num']} · {(p.get('datetime') or '')[:16].replace('T', ' ')} · "
            f"{icon + ' ' if icon else ''}{p['author']} · 👍 {p.get('likes', 0)}")
    body = (p.get("content") or "").strip()
    if not full:
        body = re.sub(r"\s+", " ", body)[:width] + ("…" if len(body) > width else "")
    return f"{head}\n{post_link(p['topic_id'], p['post_num'], p.get('board_id'))}\n{body}\n"


# ---------------------------------------------------------------- backfill (no network)
def _json_source(ticker):
    import fetch_thaivi as F
    own = F.posts_file(ticker)
    if own.is_file():
        return own
    base = F.THSTOCK / ticker.upper()
    for parts in F.OLD_FOLDERS:
        found = sorted(base.joinpath(*parts).glob("*_posts_data.json")) if base.joinpath(*parts).is_dir() else []
        if found:
            return found[0]
    return None


def backfill(tickers, actor="CLI_MANUAL"):
    """Load saved posts JSON into the database and seed the page cache (read-only sources). Returns {ticker: n}."""
    import fetch_thaivi as F
    c = connect()
    done = {}
    for T in tickers:
        src = _json_source(T)
        if not src:
            print(f"[skip] {T}: no saved ThaiVI JSON", flush=True)
            common.audit(T, "THAIVI_BACKFILL", 0, "SKIP no saved JSON", actor)
            continue
        try:
            F.seed_from_thstock(T)
            d = json.loads(src.read_text(encoding="utf-8"))
            posts = d.get("posts", []) if isinstance(d, dict) else d
            tid = str(d.get("topic_id") or "") if isinstance(d, dict) else ""
            if not tid:
                m = re.search(r"[?&]t=(\d+)", d.get("base_url", "") if isinstance(d, dict) else "")
                tid = m.group(1) if m else f"unknown-{T}"
            topic = {"topic_id": tid, "title": d.get("title", T), "base_url": d.get("base_url"),
                     "total_pages": d.get("total_pages")}
            new = upsert_posts(c, T, topic, posts, seen_at=d.get("fetched_at") or _now())
            done[T] = len(new)
            print(f"[+] {T}: {len(posts)} posts read, {len(new)} new in the database  <- {src}", flush=True)
            common.audit(T, "THAIVI_BACKFILL", len(new), "SUCCESS", actor)
        except Exception as e:  # one bad file must not stop the rest
            print(f"[-] {T}: {type(e).__name__}: {e}", flush=True)
            common.audit(T, "THAIVI_BACKFILL", 0, f"ERROR {type(e).__name__}", actor)
    c.close()
    return done


def stats(c):
    levels = load_levels()
    rows = c.execute("SELECT ticker, COUNT(*) n, MAX(datetime) last, SUM(board_id IS NOT NULL) ids FROM posts GROUP BY ticker ORDER BY ticker").fetchall()
    by_level = {"L1": 0, "L3": 0, "L4": 0, "SKIP": 0}
    for (a, n) in c.execute("SELECT author, COUNT(*) FROM posts GROUP BY author"):
        by_level[level_of(a, levels)] += n
    return [dict(r) for r in rows], by_level


def split_tickers(text):
    """'BH,CPALL, vih' -> ['BH', 'CPALL', 'VIH'] (commas, semicolons or spaces)."""
    return [t for t in re.split(r"[,;\s]+", (text or "").upper()) if t]


def main():
    ap = argparse.ArgumentParser(description="ThaiVI SQLite: backfill and queries (no network)")
    sub = ap.add_subparsers(dest="cmd", required=True)
    b = sub.add_parser("backfill")
    b.add_argument("tickers", nargs="*", help="BH,CPALL or BH CPALL")
    b.add_argument("--holdlist", action="store_true")
    b.add_argument("--watchlist", action="store_true")
    b.add_argument("--actor", default="CLI_MANUAL")
    for name in ("level", "author", "search"):
        s = sub.add_parser(name)
        s.add_argument("value", help={"level": "1 | 3 | 4", "author": "ThaiVI user name", "search": "text"}[name])
        s.add_argument("--since")
        s.add_argument("--ticker")
        s.add_argument("--limit", type=int, default=30)
        s.add_argument("--full", action="store_true", help="whole post text")
        if name != "level":
            s.add_argument("--level", choices=["1", "3", "4"])
    sub.add_parser("stats")
    a = ap.parse_args()

    if a.cmd == "backfill":
        tickers = [t for x in a.tickers for t in split_tickers(x)]
        if a.holdlist:
            tickers += common.read_list("holdlist")
        if a.watchlist:
            tickers += common.read_list("watchlist")
        bl = set(common.read_list("blacklist")) | set(common.read_list_lake_blacklist())
        tickers = [t for i, t in enumerate(tickers) if t not in bl and t not in tickers[:i]]
        if not tickers:
            ap.error("give tickers, --holdlist or --watchlist")
        done = backfill(tickers, a.actor)
        print(f"[SUCCESS] THAIVI_BACKFILL: {len(done)}/{len(tickers)} tickers, {sum(done.values())} posts added")
        return 0
    c = connect()
    if a.cmd == "stats":
        rows, by_level = stats(c)
        for r in rows:
            print(f"{r['ticker']:8s} {r['n']:6d} posts  last {str(r['last'])[:10]}  board ids {r['ids']}")
        print(f"\n{len(rows)} tickers | " + " | ".join(f"{LEVEL_LABEL[k]}: {v}" for k, v in by_level.items()))
        return 0
    kw = dict(since=a.since, ticker=a.ticker, limit=a.limit)
    if a.cmd == "level":
        kw["level"] = "L" + a.value.lstrip("Ll")
    elif a.cmd == "author":
        kw["author"] = a.value
    else:
        kw["text"] = a.value
    if getattr(a, "level", None) and a.cmd != "level":
        kw["level"] = "L" + a.level
    rows = query(c, **kw)
    for p in rows:
        print(fmt_post(p, full=a.full))
    print(f"[{len(rows)} posts]")
    return 0


if __name__ == "__main__":
    sys.exit(main())
