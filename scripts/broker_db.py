#!/usr/bin/env python3
"""broker_db.py (ported from C:/ai/script/fetch_paper/brdb.py, 2026-11-16) — SQLite store for broker research papers and Settrade IAA consensus history."""

import json
import os
import sqlite3
from datetime import datetime
from pathlib import Path

EXTRACT_VERSION: int = 1

SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS research_papers(
  paper_id INTEGER PRIMARY KEY, file_hash TEXT NOT NULL UNIQUE, text_sig TEXT,
  file_name TEXT NOT NULL, rel_path TEXT NOT NULL, folder_label TEXT,
  scope TEXT NOT NULL CHECK(scope IN ('ticker','sector','other')),
  broker TEXT, publish_date TEXT, date_source TEXT, report_type TEXT, title TEXT, lang TEXT,
  source_url TEXT, status TEXT NOT NULL, text_from TEXT, n_pages INTEGER, n_chars INTEGER,
  card_text TEXT, extract_version INTEGER NOT NULL, created_at TEXT NOT NULL, updated_at TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS ix_papers_path ON research_papers(rel_path);
CREATE TABLE IF NOT EXISTS paper_tickers(
  paper_id INTEGER NOT NULL REFERENCES research_papers(paper_id), ticker TEXT NOT NULL,
  is_primary INTEGER NOT NULL DEFAULT 1, PRIMARY KEY(paper_id, ticker));
CREATE INDEX IF NOT EXISTS ix_pt_ticker ON paper_tickers(ticker);
CREATE TABLE IF NOT EXISTS paper_pages(
  paper_id INTEGER NOT NULL REFERENCES research_papers(paper_id), page_no INTEGER NOT NULL,
  text TEXT NOT NULL, PRIMARY KEY(paper_id, page_no));
"""

FTS_TRIGRAM_SQL = """
CREATE VIRTUAL TABLE IF NOT EXISTS paper_pages_fts USING fts5(
  text, content='paper_pages', content_rowid='rowid', tokenize='trigram');
"""

FTS_UNICODE_SQL = """
CREATE VIRTUAL TABLE IF NOT EXISTS paper_pages_fts USING fts5(
  text, content='paper_pages', content_rowid='rowid', tokenize='unicode61');
"""

SCHEMA_TAIL_SQL = """
CREATE TRIGGER IF NOT EXISTS paper_pages_ai AFTER INSERT ON paper_pages BEGIN
  INSERT INTO paper_pages_fts(rowid, text) VALUES (new.rowid, new.text); END;
CREATE TABLE IF NOT EXISTS iaa_consensus_history(
  id INTEGER PRIMARY KEY, ticker TEXT NOT NULL, broker TEXT NOT NULL, analyst TEXT,
  recommend TEXT, target_price REAL, last_update_date TEXT, research_url TEXT,
  raw_json TEXT NOT NULL, first_seen TEXT NOT NULL, last_seen TEXT NOT NULL,
  gone_since TEXT);
CREATE INDEX IF NOT EXISTS ix_iaa_tb ON iaa_consensus_history(ticker, broker, id);
CREATE TABLE IF NOT EXISTS iaa_summary_history(
  ticker TEXT NOT NULL, snapshot_date TEXT NOT NULL, total_coverage INTEGER, buy INTEGER, hold INTEGER,
  sell INTEGER, last_price REAL, median_tp REAL, average_tp REAL, raw_json TEXT NOT NULL,
  PRIMARY KEY(ticker, snapshot_date));
CREATE VIEW IF NOT EXISTS v_iaa_current AS
  SELECT h.* FROM iaa_consensus_history h
  WHERE h.gone_since IS NULL
    AND h.id = (SELECT MAX(id) FROM iaa_consensus_history x WHERE x.ticker=h.ticker AND x.broker=h.broker);
"""


def default_db_path() -> Path:
    """mydata_bot/data/broker_research.db (MYDATA_DATA moves it for tests)."""
    from common import DATA_DIR
    return DATA_DIR / "broker_research.db"


def init_schema(conn: sqlite3.Connection) -> None:
    conn.executescript(SCHEMA_SQL)
    try:
        conn.executescript(FTS_TRIGRAM_SQL)
    except sqlite3.OperationalError:
        conn.executescript(FTS_UNICODE_SQL)
    conn.executescript(SCHEMA_TAIL_SQL)
    conn.commit()


def fts_tokenizer(conn: sqlite3.Connection) -> str:
    row = conn.execute(
        "SELECT sql FROM sqlite_master WHERE type='table' AND name='paper_pages_fts'"
    ).fetchone()
    if row and "trigram" in (row[0] or "").lower():
        return "trigram"
    return "unicode61"


def connect(path: str | Path | None = None) -> sqlite3.Connection:
    db_path = Path(path) if path is not None else default_db_path()
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(db_path))
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL;")
    conn.execute("PRAGMA synchronous=NORMAL;")
    conn.execute("PRAGMA foreign_keys=ON;")
    init_schema(conn)
    return conn


def backup(conn: sqlite3.Connection, dest: str | Path) -> Path:
    dest_path = Path(dest)
    dest_path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = Path(str(dest_path) + ".tmp")
    if tmp_path.exists():
        tmp_path.unlink()
    conn.commit()
    escaped_tmp = str(tmp_path).replace("'", "''")
    conn.execute(f"VACUUM INTO '{escaped_tmp}'")
    os.replace(tmp_path, dest_path)
    return dest_path


def to_num(v) -> float | None:
    if v is None:
        return None
    if isinstance(v, (int, float)):
        return float(v)
    if isinstance(v, str):
        s = v.strip().replace(",", "")
        if not s or s in ("-", "N/A", "n/a", "null", "None"):
            return None
        try:
            return float(s)
        except ValueError:
            return None
    return None


def record_iaa(conn: sqlite3.Connection, ticker: str, consensuses: list[dict], snapshot_date: str) -> dict[str, int]:
    counts = {"new": 0, "changed": 0, "unchanged": 0, "skipped": 0, "gone": 0}
    if not consensuses:
        return counts

    t = ticker.strip().upper()
    deduped: dict[str, dict] = {}
    for entry in consensuses:
        b = (entry.get("brokerName") or "").strip() if isinstance(entry.get("brokerName"), str) else ""
        if not b:
            counts["skipped"] += 1
            continue
        deduped[b] = entry

    with conn:
        for b, entry in deduped.items():
            analyst = entry.get("analystName")
            recommend = entry.get("recommend")
            target_price = to_num(entry.get("targetPrice"))
            last_update_date = entry.get("lastUpdateDate")
            raw_url = entry.get("lastResearchURL") or entry.get("fullResearchURL")
            research_url = raw_url.replace(r"\u002F", "/") if isinstance(raw_url, str) and raw_url else None
            raw_json = json.dumps(entry, ensure_ascii=False, sort_keys=True)

            latest = conn.execute(
                "SELECT id, analyst, recommend, target_price, last_update_date, research_url, gone_since "
                "FROM iaa_consensus_history WHERE ticker=? AND broker=? ORDER BY id DESC LIMIT 1",
                (t, b),
            ).fetchone()

            if latest is None or latest["gone_since"] is not None:
                conn.execute(
                    "INSERT INTO iaa_consensus_history(ticker, broker, analyst, recommend, target_price, "
                    "last_update_date, research_url, raw_json, first_seen, last_seen, gone_since) "
                    "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, NULL)",
                    (t, b, analyst, recommend, target_price, last_update_date, research_url, raw_json, snapshot_date, snapshot_date),
                )
                counts["new"] += 1
            else:
                same = (
                    latest["analyst"] == analyst
                    and latest["recommend"] == recommend
                    and latest["target_price"] == target_price
                    and latest["last_update_date"] == last_update_date
                    and latest["research_url"] == research_url
                )
                if same:
                    conn.execute(
                        "UPDATE iaa_consensus_history SET last_seen=?, raw_json=? WHERE id=?",
                        (snapshot_date, raw_json, latest["id"]),
                    )
                    counts["unchanged"] += 1
                else:
                    conn.execute(
                        "INSERT INTO iaa_consensus_history(ticker, broker, analyst, recommend, target_price, "
                        "last_update_date, research_url, raw_json, first_seen, last_seen, gone_since) "
                        "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, NULL)",
                        (t, b, analyst, recommend, target_price, last_update_date, research_url, raw_json, snapshot_date, snapshot_date),
                    )
                    counts["changed"] += 1

        # Mark brokers absent from this non-empty snapshot as gone
        active_rows = conn.execute(
            "SELECT id, broker FROM iaa_consensus_history h "
            "WHERE h.ticker=? AND h.gone_since IS NULL "
            "AND h.id = (SELECT MAX(id) FROM iaa_consensus_history x WHERE x.ticker=h.ticker AND x.broker=h.broker)",
            (t,),
        ).fetchall()
        for row in active_rows:
            if row["broker"] not in deduped:
                conn.execute(
                    "UPDATE iaa_consensus_history SET gone_since=? WHERE id=?",
                    (snapshot_date, row["id"]),
                )
                counts["gone"] += 1

    return counts


def record_iaa_summary(conn: sqlite3.Connection, ticker: str, summary: dict, snapshot_date: str) -> None:
    if not summary:
        return
    t = ticker.strip().upper()
    total_cov = to_num(summary.get("total_coverage"))
    buy = to_num(summary.get("buy_count"))
    hold = to_num(summary.get("hold_count"))
    sell = to_num(summary.get("sell_count"))
    last_price = to_num(summary.get("last_price"))
    median_tp = to_num(summary.get("median_target_price"))
    average_tp = to_num(summary.get("average_target_price"))
    raw_json = json.dumps(summary, ensure_ascii=False, sort_keys=True)

    with conn:
        conn.execute(
            "INSERT INTO iaa_summary_history(ticker, snapshot_date, total_coverage, buy, hold, sell, "
            "last_price, median_tp, average_tp, raw_json) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?) "
            "ON CONFLICT(ticker, snapshot_date) DO UPDATE SET "
            "total_coverage=excluded.total_coverage, buy=excluded.buy, hold=excluded.hold, "
            "sell=excluded.sell, last_price=excluded.last_price, median_tp=excluded.median_tp, "
            "average_tp=excluded.average_tp, raw_json=excluded.raw_json",
            (
                t,
                snapshot_date,
                int(total_cov) if total_cov is not None else None,
                int(buy) if buy is not None else None,
                int(hold) if hold is not None else None,
                int(sell) if sell is not None else None,
                last_price,
                median_tp,
                average_tp,
                raw_json,
            ),
        )


def paper_hashes(conn: sqlite3.Connection) -> set[str]:
    return {r[0] for r in conn.execute("SELECT file_hash FROM research_papers")}


def upsert_paper(conn: sqlite3.Connection, meta: dict, pages: list[str] | None) -> tuple[int, bool]:
    file_hash = meta["file_hash"]
    now = datetime.now().isoformat(timespec="seconds")

    with conn:
        existing = conn.execute(
            "SELECT paper_id, card_text FROM research_papers WHERE file_hash=?",
            (file_hash,),
        ).fetchone()

        if existing is not None:
            paper_id = existing["paper_id"]
            card_val = meta.get("card_text") if meta.get("card_text") is not None else existing["card_text"]
            conn.execute(
                "UPDATE research_papers SET "
                "text_sig=?, file_name=?, rel_path=?, folder_label=?, scope=?, broker=?, "
                "publish_date=?, date_source=?, report_type=?, title=?, lang=COALESCE(?, lang), "
                "source_url=?, status=?, text_from=?, n_pages=?, n_chars=?, card_text=?, "
                "extract_version=?, updated_at=? "
                "WHERE paper_id=?",
                (
                    meta.get("text_sig"),
                    meta["file_name"],
                    meta["rel_path"],
                    meta.get("folder_label"),
                    meta["scope"],
                    meta.get("broker"),
                    meta.get("publish_date"),
                    meta.get("date_source"),
                    meta.get("report_type"),
                    meta.get("title"),
                    meta.get("lang"),
                    meta.get("source_url"),
                    meta["status"],
                    meta.get("text_from"),
                    meta.get("n_pages"),
                    meta.get("n_chars"),
                    card_val,
                    EXTRACT_VERSION,
                    now,
                    paper_id,
                ),
            )
            if meta["status"] == "ok":
                conn.execute(
                    "UPDATE research_papers SET status='superseded', updated_at=? WHERE rel_path=? AND paper_id != ?",
                    (now, meta["rel_path"], paper_id),
                )
            return int(paper_id), False

        if pages is None:
            raise ValueError("pages must not be None when inserting a new paper")

        cur = conn.execute(
            "INSERT INTO research_papers("
            "file_hash, text_sig, file_name, rel_path, folder_label, scope, broker, "
            "publish_date, date_source, report_type, title, lang, source_url, status, "
            "text_from, n_pages, n_chars, card_text, extract_version, created_at, updated_at"
            ") VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                file_hash,
                meta.get("text_sig"),
                meta["file_name"],
                meta["rel_path"],
                meta.get("folder_label"),
                meta["scope"],
                meta.get("broker"),
                meta.get("publish_date"),
                meta.get("date_source"),
                meta.get("report_type"),
                meta.get("title"),
                meta.get("lang"),
                meta.get("source_url"),
                meta["status"],
                meta.get("text_from"),
                meta.get("n_pages"),
                meta.get("n_chars"),
                meta.get("card_text"),
                EXTRACT_VERSION,
                now,
                now,
            ),
        )
        paper_id = int(cur.lastrowid)

        for idx, page_txt in enumerate(pages, 1):
            conn.execute(
                "INSERT INTO paper_pages(paper_id, page_no, text) VALUES (?, ?, ?)",
                (paper_id, idx, page_txt),
            )

        tickers = meta.get("tickers") or []
        for idx, tk in enumerate(tickers):
            conn.execute(
                "INSERT OR IGNORE INTO paper_tickers(paper_id, ticker, is_primary) VALUES (?, ?, ?)",
                (paper_id, tk.upper(), 1 if idx == 0 else 0),
            )

        conn.execute(
            "UPDATE research_papers SET status='superseded', updated_at=? WHERE rel_path=? AND paper_id != ?",
            (now, meta["rel_path"], paper_id),
        )

        return paper_id, True


