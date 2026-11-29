"""Helpers shared by the dashboard pages. Reads the same files the scripts write; runs the scripts as subprocesses."""
import csv, json, re, subprocess, sys
from datetime import date, datetime
from pathlib import Path

BOT = Path(__file__).resolve().parents[1]
SCRIPTS = BOT / "scripts"
sys.path.insert(0, str(SCRIPTS))
import common  # noqa: E402

LAKE, LOGS, CONFIG = common.LAKE, common.LOG_DIR, BOT / "config"
LIST_FILES = {"holdlist": CONFIG / "holdlist.txt", "watchlist": CONFIG / "watchlist.txt",
              "blacklist": CONFIG / "blacklist.txt", "noise_words (draft)": CONFIG / "noise_words.txt"}
_PERIOD = re.compile(r"^(\d{4}-\d{2}-\d{2})_(FS|MDA|One-Report|56-1|Oppday)_(Q[1-4]-\d{4}|FY-\d{4}|\d{4})")


def run_script(name, *args, timeout=600):
    """Run scripts/<name> with python -X utf8 and return (ok, combined_output)."""
    p = subprocess.run([sys.executable, "-X", "utf8", str(SCRIPTS / name), *map(str, args)],
                       capture_output=True, text=True, encoding="utf-8", errors="replace",
                       cwd=SCRIPTS, timeout=timeout)
    return p.returncode == 0, (p.stdout + ("\n" + p.stderr if p.stderr.strip() else "")).strip()


def start_background(name, *args, log_prefix=None):
    """Start scripts/<name> as its own process (keeps running if the page reloads). Returns (pid, log path).
    Output goes to logs/<log_prefix>_runs/<prefix>_YYYYmmdd_HHMMSS.log."""
    prefix = log_prefix or Path(name).stem
    log_dir = LOGS / f"{prefix}_runs"
    log_dir.mkdir(parents=True, exist_ok=True)
    log = log_dir / f"{prefix}_{datetime.now():%Y%m%d_%H%M%S}.log"
    flags = (subprocess.CREATE_NEW_PROCESS_GROUP | subprocess.CREATE_NO_WINDOW) if sys.platform == "win32" else 0
    with log.open("w", encoding="utf-8") as f:
        p = subprocess.Popen([sys.executable, "-X", "utf8", str(SCRIPTS / name), *map(str, args)],
                             stdout=f, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL, cwd=SCRIPTS,
                             creationflags=flags, start_new_session=sys.platform != "win32")
    (log_dir / "last.pid").write_text(f"{p.pid} {log.name}", encoding="utf-8")
    return p.pid, log


def background_running(prefix):
    """PID of the last start_background(..., log_prefix=prefix) process if it is still alive, else None."""
    try:
        pid = int((LOGS / f"{prefix}_runs" / "last.pid").read_text(encoding="utf-8").split()[0])
    except (OSError, ValueError, IndexError):
        return None
    return pid if common.pid_alive(pid) else None


def lake_stamp(ticker, market="TH"):
    """Cheap change marker for a stock: newest mtime of its lake folders, INDEX.csv and the staged pack."""
    base = LAKE / market / ticker.upper()
    paths = [base / d for d in ("filings", "transcripts", "references", "_nlm_staged")] + \
        [base / "MANIFEST.md", base / "nlm_status.json", LAKE / "INDEX.csv"]
    return max((p.stat().st_mtime for p in paths if p.exists()), default=0)


def ticker_dir_exists(ticker, market="TH"):
    return (LAKE / market / ticker.upper()).is_dir()


def nlm_running():
    return background_running("nlm")


def log_action(target, action, ok, actor="MANUAL_DASHBOARD"):
    common.audit(target, action, status="SUCCESS" if ok else "FAILED", actor=actor)


def newest_log(prefix):
    d = LOGS / f"{prefix}_runs"
    logs = sorted(d.glob(f"{prefix}_*.log")) if d.is_dir() else []
    return logs[-1] if logs else None


def tail(path, n=25):
    if not path or not Path(path).is_file():
        return ""
    return "\n".join(Path(path).read_text(encoding="utf-8", errors="replace").splitlines()[-n:])


def pid_alive(pid):
    import fetch_thaivi
    return fetch_thaivi.pid_alive(pid)


def thaivi_progress():
    """(running pid or None, last run dict or None, items list) from data\\thaivi.db (read-only)."""
    import fetch_thaivi
    import thaivi_db
    pid = fetch_thaivi.running_pid()
    c = thaivi_db.connect(readonly=True)
    if c is None:
        return pid, None, []
    try:
        run, items = thaivi_db.last_run(c)
    finally:
        c.close()
    return pid, run, items


_FS_STEP = re.compile(r"^\[(\d+)/(\d+)\] >>> .*?: (\S+) <<<")
_FS_BANNER = re.compile(r"Markdown-Centric: (\S+)\s*$")          # per-stock start banner (also single-stock runs)


def fetch_set_progress(log):
    """From a fetch_set log: {'done', 'total', 'current', 'end'}; end = the stop / failed / busy line, if any."""
    lines = Path(log).read_text(encoding="utf-8", errors="replace").splitlines() if log and Path(log).is_file() else []
    out = {"done": 0, "total": None, "current": None, "end": None, "tickers": []}
    for l in lines:
        s = l.strip()
        m = _FS_STEP.match(s)
        b = _FS_BANNER.search(s)
        if m:
            out.update(done=int(m.group(1)) - 1, total=int(m.group(2)), current=m.group(3))
            out["tickers"].append(m.group(3))
        elif b:
            out["current"] = b.group(1)
            out["tickers"].append(b.group(1))
        elif s.startswith(("[stop] Stop requested:", "[busy]")) or "ล้มเหลว" in s and s.startswith("⚠️"):
            out["end"] = s
            m = re.search(r"Stop requested: (\d+)/(\d+) done", s)
            if m:
                out.update(done=int(m.group(1)), total=int(m.group(2)))
    return out


_NS_HEAD = re.compile(r"^== (?:new_stock|update_stock|fetch_sync) (\S+) \| list=(\S+) \| NotebookLM=(\S+)")
_NS_STEP = re.compile(r"^\[step (\d+)/(\d+)\] (.+?): (START|OK|FAILED|BUSY|SKIPPED)$")


def new_stock_progress(log):
    """From a new_stock or update_stock log: {'ticker', 'list', 'nlm', 'steps': [(n, name, status)], 'total', 'end'}."""
    lines = Path(log).read_text(encoding="utf-8", errors="replace").splitlines() if log and Path(log).is_file() else []
    out = {"ticker": None, "list": None, "nlm": None, "steps": {}, "total": 6, "end": None}
    for l in lines:
        s = l.strip()
        h = _NS_HEAD.match(s)
        m = _NS_STEP.match(s)
        if h:
            out.update(ticker=h.group(1), list=h.group(2), nlm=h.group(3), steps={})    # next stock of a multi-stock run
            out["tickers"] = out.get("tickers", []) + [h.group(1)]           # every stock seen in the log
        elif m:
            out["total"] = int(m.group(2))
            out["steps"][int(m.group(1))] = (m.group(3), "RUNNING" if m.group(4) == "START" else m.group(4))
        elif s.startswith(("[done]", "[stop]", "[refused]", "[busy]")):
            out["end"] = s
    out["steps"] = [(n, *out["steps"][n]) for n in sorted(out["steps"])]
    return out


def read_jsonl(path, last=300):
    if not Path(path).is_file():
        return []
    rows = []
    for line in Path(path).read_text(encoding="utf-8").splitlines()[-last:]:
        try:
            rows.append(json.loads(line))
        except ValueError:
            pass
    return rows


def tickers_in_lake(market="TH"):
    d = LAKE / market
    return sorted(p.name for p in d.iterdir() if p.is_dir()) if d.is_dir() else []


def latest_doc(folder, kind):
    """Newest (date, period) for a document TYPE in a folder, or (None, None)."""
    best = (None, None)
    if folder.is_dir():
        for f in folder.iterdir():
            m = _PERIOD.match(f.name)
            if m and m.group(2) == kind and (best[0] is None or m.group(1) > best[0]):
                best = (m.group(1), m.group(3))
    return best


def stock_status(ticker, market="TH"):
    base = LAKE / market / ticker
    fs, mda, opp = (latest_doc(base / "filings", "FS"), latest_doc(base / "filings", "MDA"),
                    latest_doc(base / "transcripts", "Oppday"))
    refs = [f.stat().st_mtime for f in (base / "references").rglob("*") if f.is_file()] if (base / "references").is_dir() else []
    return {
        "ticker": ticker,
        "tier": "hold" if ticker in common.read_list("holdlist") else "watch" if ticker in common.read_list("watchlist") else "-",
        "latest FS": f"{fs[1]} ({fs[0]})" if fs[0] else "none",
        "latest MD&A": f"{mda[1]} ({mda[0]})" if mda[0] else "none",
        "latest Oppday": f"{opp[1]} ({opp[0]})" if opp[0] else "none",
        "references": len(refs),
        "newest reference": datetime.fromtimestamp(max(refs)).strftime("%Y-%m-%d") if refs else "-",
        "folder": base.is_dir(),
    }


def news_counts(tickers, days=7):
    import sqlite3
    db = common.DATA_DIR / "set_news.db"
    if not db.is_file() or not tickers:
        return {}
    c = sqlite3.connect(db)
    q = ",".join("?" * len(tickers))
    since = (datetime.now().date().toordinal() - days)
    since_s = date.fromordinal(since).isoformat()
    rows = c.execute(f"""SELECT s.symbol, COUNT(*), MAX(n.datetime) FROM news_symbol s JOIN news n ON n.id=s.news_id
                         WHERE s.symbol IN ({q}) AND n.datetime >= ? GROUP BY s.symbol""", [*tickers, since_s]).fetchall()
    return {r[0]: (r[1], r[2][:10]) for r in rows}


def read_csv(path):
    p = Path(path)
    if not p.is_file():
        return []
    with p.open(encoding="utf-8", newline="") as f:
        return list(csv.reader(f))


# ---------------------------------------------------------------- broker papers (fetch_broker.py, 2026-11-16)
BROKER_DB = common.DATA_DIR / "broker_research.db"
BROKER_DIGEST = common.DATA_DIR / "broker_digest.md"


def _broker_conn():
    import sqlite3
    if not BROKER_DB.is_file():
        return None
    c = sqlite3.connect(f"file:{BROKER_DB.as_posix()}?mode=ro", uri=True)     # read-only: the dashboard never writes it
    c.row_factory = sqlite3.Row
    return c


def broker_counts():
    """{ticker: (papers, newest publish date)} for papers in the lake."""
    c = _broker_conn()
    if c is None:
        return {}
    rows = c.execute("""SELECT t.ticker, COUNT(*), MAX(p.publish_date) FROM research_papers p
                        JOIN paper_tickers t ON t.paper_id=p.paper_id WHERE p.status IN ('ok','scan')
                        GROUP BY t.ticker""").fetchall()
    c.close()
    return {r[0]: (r[1], r[2]) for r in rows}


def broker_totals():
    c = _broker_conn()
    if c is None:
        return {}
    out = {"stock papers": c.execute("SELECT COUNT(*) FROM research_papers WHERE scope='ticker' AND status IN ('ok','scan')").fetchone()[0],
           "sector papers": c.execute("SELECT COUNT(*) FROM research_papers WHERE scope='sector' AND status IN ('ok','scan')").fetchone()[0],
           "stocks covered": c.execute("SELECT COUNT(DISTINCT ticker) FROM paper_tickers").fetchone()[0],
           "last 7 days": c.execute("SELECT COUNT(*) FROM research_papers WHERE status IN ('ok','scan') AND publish_date >= date('now','-7 day')").fetchone()[0]}
    c.close()
    return out


def broker_papers(ticker=None, sector=None, limit=60):
    """Newest papers of one stock (or one sector folder): date, broker, type, title, file, pages, has card."""
    c = _broker_conn()
    if c is None:
        return []
    if sector:
        rows = c.execute("""SELECT publish_date, broker, report_type, title, rel_path, n_pages, card_text IS NOT NULL
                            FROM research_papers WHERE folder_label=? AND status IN ('ok','scan')
                            ORDER BY publish_date DESC LIMIT ?""", (f"sectors/{sector}", limit)).fetchall()
    else:
        rows = c.execute("""SELECT p.publish_date, p.broker, p.report_type, p.title, p.rel_path, p.n_pages, p.card_text IS NOT NULL
                            FROM research_papers p JOIN paper_tickers t ON t.paper_id=p.paper_id
                            WHERE t.ticker=? AND p.status IN ('ok','scan')
                            ORDER BY p.publish_date DESC, p.file_name DESC LIMIT ?""", (ticker, limit)).fetchall()
    c.close()
    return [{"date": r[0], "broker": r[1], "type": r[2], "title": r[3], "file": Path(r[4]).name, "rel_path": r[4],
             "pages": r[5], "card": bool(r[6])} for r in rows]


def broker_coverage(ticker):
    """Settrade IAA as of the last snapshot: broker, analyst, rating, target price, last update (OWNER view)."""
    c = _broker_conn()
    if c is None:
        return []
    rows = c.execute("""SELECT broker, analyst, recommend, target_price, last_update_date, first_seen
                        FROM v_iaa_current WHERE ticker=? ORDER BY last_update_date DESC""", (ticker,)).fetchall()
    c.close()
    return [dict(r) for r in rows]


def broker_sectors():
    d = common.SECTORS_DIR
    return sorted(p.name for p in d.iterdir() if p.is_dir()) if d.is_dir() else []


def read_card(rel_path):
    """The .card.md beside a lake PDF, or None."""
    p = LAKE / rel_path
    card = p.with_name(p.name[:-4] + ".card.md") if p.name.lower().endswith(".pdf") else None
    return card.read_text(encoding="utf-8") if card and card.is_file() else None


# ---------------------------------------------------------------- Tools -> Migration Raw (migrate_thstock.py, 2026-11-17)
MIGRATION_MAP = common.MIGRATION_DIR / "mapping_thstock.csv"
MIGRATE_RUNS = LOGS / "migrate_runs"


def migrated_tickers():
    """Tickers that already have rows in the Thstock migration mapping."""
    rows = read_csv(MIGRATION_MAP)
    return {r[0] for r in rows[1:] if r}


def migration_candidates(market="TH"):
    """Lake stocks never migrated from Thstock."""
    done = migrated_tickers()
    return [t for t in tickers_in_lake(market) if t not in done and not t.startswith("_")]


def plan_rows(ticker):
    """logs/plan_<T>.csv as a list of dicts (status, mode, folder, new_name, origin, size, note)."""
    rows = read_csv(LOGS / f"plan_{ticker.upper()}.csv")
    return [dict(zip(rows[0], r)) for r in rows[1:]] if rows else []


def plan_exists(ticker):
    return (LOGS / f"plan_{ticker.upper()}.csv").is_file()


def latest_migrate_summary():
    """(path, list of dicts) of the newest logs/migrate_runs/summary_*.csv, or (None, [])."""
    files = sorted(MIGRATE_RUNS.glob("summary_*.csv")) if MIGRATE_RUNS.is_dir() else []
    if not files:
        return None, []
    rows = read_csv(files[-1])
    return files[-1], [dict(zip(rows[0], r)) for r in rows[1:]] if rows else []
