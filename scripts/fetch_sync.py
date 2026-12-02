r"""fetch_sync.py - check what raw data a stock has, flag what is missing, then fetch only what you pick.
Replaces the sidebar Quick update (update_stock.py), whose fetch_set --quick skipped MD&A and the One Report.

    python -X utf8 scripts\fetch_sync.py VIH,RJH --check            # status only (local reads, no network)
    python -X utf8 scripts\fetch_sync.py VIH --do fs,report --nlm upload
    python -X utf8 scripts\fetch_sync.py VIH,RJH,BH --do auto       # per stock: what the check says is missing
    python -X utf8 scripts\fetch_sync.py --stop                     # stop after the current step

Required (missing = 🔴 error; filing deadlines, same rule as readiness.py):
  fs      FS of the newest quarter whose deadline passed (quarter end +45 days, Q4 / annual +60 days)
  mda     MD&A of that quarter
  report  One Report of the last fiscal year, once 90 days after year end have passed (from 1 April)
Optional (never red; ⚪ = none, e.g. a company that holds no Oppday):
  oppday · thaivi · broker · news (SET news) · nlm (NotebookLM pack + notebook)

--do picks the fetches: fs / mda / report / oppday -> ONE fetch_update run (--period <expected> --case 7 --parts ...),
thaivi -> fetch_thaivi, broker -> fetch_broker consensus pack export, news -> set_news. Then always rebuild_index,
NotebookLM (--nlm upload = nlm_update --apply · preview = dry run · off), readiness.
Several stocks run one after another. One run at a time (data\fetch_sync\run.lock). A failed step does not stop the
next ones. Blacklisted stocks and stocks without a lake folder are refused (use new_stock.py).
"""
import argparse, json, os, sqlite3, sys
from datetime import date, datetime
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import common                                   # noqa: E402
import readiness as R                           # noqa: E402
import fiscal                                   # noqa: E402
from new_stock import run_step                  # noqa: E402

GREEN, YELLOW, RED, GREY = R.GREEN, R.YELLOW, R.RED, R.GREY
RUN_DIR = common.DATA_DIR / "fetch_sync"
LOCK_FILE = RUN_DIR / "run.lock"
STOP_FILE = RUN_DIR / "STOP"
REQUIRED = ("fs", "mda", "report")
OPTIONAL = ("oppday", "thaivi", "broker", "news", "nlm")
FILING_PARTS = {"fs": "fs", "mda": "fs", "report": "report", "oppday": "oppday"}   # key -> fetch_update part
NOT_DEFAULT = {"news"}                          # optional items never pre-ticked
NLM_MODES = ("upload", "preview", "off")


# ---------------------------------------------------------------- status
def required_report_year(today=None, ticker=None):
    """BE fiscal year whose One Report must be in the lake: due 90 days after a December year end (1 April);
    a non-December year (fiscal.py): 90 days after its own year end, numbered by the year it starts."""
    today = today or date.today()
    if fiscal.fy_end_month(ticker) != 12:
        from datetime import timedelta
        ends = [(p, e) for p, e in fiscal.recent_period_ends(today, ticker, 12) if p.startswith("FY")]
        for per, end in ends:
            if today >= end + timedelta(days=90):
                return int(per.split("-")[1])
    y = today.year - 1 if today >= date(today.year, 4, 1) else today.year - 2
    return y + 543


def _row(key, label, required, light, text):
    return {"key": key, "label": label, "required": required, "light": light, "text": text}


def required_rows(base, today=None):
    exp = R.expected_quarter(today, base.name)
    exp_idx, exp_txt = exp[0] * 4 + exp[1], f"Q{exp[1]}-{exp[0]}"
    out = []
    for key, kind, label in (("fs", "FS", "FS"), ("mda", "MDA", "MD&A")):
        period, d = R.latest(base / "filings", kind)
        idx = R.period_index(period)
        if idx is not None and idx >= exp_idx:
            out.append(_row(key, label, True, GREEN, f"{period} ({d}) · expected {exp_txt}"))
        else:
            out.append(_row(key, label, True, RED, f"missing {exp_txt} · newest {period or 'none'}"))
    need = required_report_year(today, base.name)
    period, d = R.latest(base / "filings", "One-Report")
    have = int(period) if period and period.isdigit() else None
    if have is not None and have >= need:
        out.append(_row("report", "One Report", True, GREEN, f"{have} ({d}) · expected {need}"))
    else:
        out.append(_row("report", "One Report", True, RED, f"missing {need} · newest {period or 'none'}"))
    if not R.latest(base / "filings", "FS")[0] and not R.latest(base / "filings", "MDA")[0]:
        out[0]["text"] += " · no filings yet: Fetch -> new stock fetches the full history (fetch_sync fetches one quarter)"
    opp = R.check_oppday(base, exp)
    out.append(_row("oppday", "Oppday", False, opp["light"] if opp["light"] != RED else YELLOW, opp["text"]))
    return out


def news_row(T):
    db = common.DATA_DIR / "set_news.db"
    newest = None
    if db.is_file():
        try:
            c = sqlite3.connect(f"file:{db.as_posix()}?mode=ro", uri=True)
            newest = c.execute("SELECT MAX(n.datetime) FROM news n JOIN news_symbol s ON s.news_id = n.id "
                               "WHERE s.symbol = ?", (T,)).fetchone()[0]
            c.close()
        except sqlite3.Error:
            pass
    if not newest:
        return _row("news", "SET news", False, GREY, "no SET news stored")
    try:
        age = (date.today() - date.fromisoformat(str(newest)[:10])).days
    except ValueError:
        age = 999
    return _row("news", "SET news", False, GREEN if age <= 30 else YELLOW, f"newest {str(newest)[:10]} ({age} d ago)")


def optional_rows(T):
    """ThaiVI, broker, SET news, NotebookLM (reads the caches; no network). Never red."""
    base = common.ticker_dir(T)
    soft = lambda light: YELLOW if light == RED else light                     # noqa: E731
    tv, br = R.check_thaivi(base, T), R.check_broker(T)
    out = [_row("thaivi", "ThaiVI", False, soft(tv["light"]), tv["text"]),
           _row("broker", "Broker", False, soft(br["light"]), br["text"]), news_row(T)]
    try:
        nl = R.check_nlm(base, T)
        light = R.worst([r["light"] for r in nl])
        out.append(_row("nlm", "NotebookLM", False, soft(light), " · ".join(r["text"] for r in nl)))
    except Exception as e:                       # a broken manifest must not hide the rest
        out.append(_row("nlm", "NotebookLM", False, YELLOW, f"cannot read NotebookLM state: {e}"))
    return out


def status(T, today=None):
    """Rows {key, label, required, light, text} for one stock (lake folder must exist)."""
    T = T.upper()
    return required_rows(common.ticker_dir(T), today) + optional_rows(T)


def errors(rows):
    return [r for r in rows if r["required"] and r["light"] == RED]


def default_choice(rows):
    """Pre-ticked fetches: every red required item, every yellow / red optional one (not SET news)."""
    return {r["key"] for r in rows if r["light"] in (RED, YELLOW) and (r["required"] or r["key"] not in NOT_DEFAULT)}


# ---------------------------------------------------------------- plan + run
def expected_period(today=None, ticker=None):
    """fetch_set --period in SET's labels: annual by the FY-end year; quarters per set_quarter_label (fiscal.py)."""
    y, q = R.expected_quarter(today, ticker)
    return fiscal.set_label(f"{'FY' if q == 4 else f'Q{q}'}-{y}", ticker)


def steps(T, chosen, nlm, actor, today=None, index=True):
    """[(name, script or None, args)] for one stock."""
    a = ["--actor", actor]
    out = []
    parts = [p for p in ("fs", "report", "oppday") if any(FILING_PARTS[k] == p for k in chosen if k in FILING_PARTS)]
    if parts:
        out.append(("fetch_update", "fetch_update.py",
                    [T, "--period", expected_period(today, T), "--case", "7", "--parts", ",".join(parts), "--nlm", "ask", *a]))
    if "thaivi" in chosen:
        out.append(("fetch_thaivi", "fetch_thaivi.py", [T, *a]))
    if "broker" in chosen:
        out.append(("fetch_broker", "fetch_broker.py", ["--step", "consensus", "pack", "export", "--ticker", T, *a]))
    if "news" in chosen:
        out.append(("set_news", "set_news.py", ["--symbol", T]))
    if index:                     # daily_run passes --no-index and rebuilds the whole lake once at the end
        out.append(("rebuild_index", "rebuild_index.py", [T]))
    if nlm == "upload":
        out.append(("notebooklm", "nlm_update.py", [T, "--apply", *a]))
    elif nlm == "preview":
        out.append(("notebooklm (preview)", "nlm_update.py", [T, *a]))
    else:
        out.append(("notebooklm", None, []))
    out.append(("readiness", "readiness.py", [T, *a]))
    return out


def refusal(T):
    if T in set(common.read_list("blacklist")) | set(common.read_list_lake_blacklist()):
        return f"{T} is on the blacklist."
    if not common.ticker_dir(T).is_dir():
        return f"{T} has no lake folder - use New stock (new_stock.py) for a stock the lake does not have yet."
    return None


def running_pid():
    try:
        pid = int(LOCK_FILE.read_text(encoding="utf-8").split()[0])
    except (OSError, ValueError, IndexError):
        return None
    return pid if common.pid_alive(pid) else None


def acquire_lock():
    if running_pid():
        return False
    RUN_DIR.mkdir(parents=True, exist_ok=True)
    LOCK_FILE.write_text(f"{os.getpid()} {datetime.now().isoformat(timespec='seconds')}", encoding="utf-8")
    STOP_FILE.unlink(missing_ok=True)
    return True


def release_lock():
    try:
        if LOCK_FILE.read_text(encoding="utf-8").split()[0] == str(os.getpid()):
            LOCK_FILE.unlink()
    except (OSError, IndexError):
        pass


def run_one(T, chosen, nlm, actor, index=True):
    """Run the plan for one stock. Returns ('done' | 'stopped', [(step, status)])."""
    rows = status(T)
    bad = errors(rows)
    print(f"== fetch_sync {T} | list=- | NotebookLM={nlm} | {datetime.now():%Y-%m-%d %H:%M}", flush=True)
    print(f"[check] " + " · ".join(f"{r['label']} {r['light']}" for r in rows), flush=True)
    for r in bad:
        print(f"[error] required {r['label']}: {r['text']}", flush=True)
    print(f"[fetch] {', '.join(sorted(chosen)) or 'nothing'}", flush=True)
    y, q = R.expected_quarter(None, T)
    print(f"[period] {'FY' if q == 4 else f'Q{q}'}-{y} (SET {expected_period(None, T)})", flush=True)
    plan = steps(T, chosen, nlm, actor, index=index)
    results = []
    for i, (name, script, args) in enumerate(plan, start=1):
        if STOP_FILE.exists():
            STOP_FILE.unlink(missing_ok=True)
            print(f"[stop] Stop requested: {i - 1}/{len(plan)} steps done for {T}", flush=True)
            return "stopped", results
        print(f"\n[step {i}/{len(plan)}] {name}: START", flush=True)
        st = "SKIPPED" if script is None else run_step(script, *args)[0]
        results.append((name, st))
        print(f"[step {i}/{len(plan)}] {name}: {st}", flush=True)
    left = errors(status(T))
    for r in left:
        print(f"[error] still missing after the run: {r['label']}: {r['text']}", flush=True)
    # SEC 403 WARNING is fine when SET news gave the FS / MD&A; still missing after the run -> a real failure
    if any(s == "WARNING" for _, s in results) and any(r["key"] in ("fs", "mda") for r in left):
        results = [(n, "FAILED" if s == "WARNING" else s) for n, s in results]
        print("[error] SEC iDisc 403 and FS / MD&A still missing -> FAILED", flush=True)
    for n, s in results:
        if s == "WARNING":
            print(f"[warning] {n}: SEC iDisc 403 (FS2 / MD&A from SET news OK)", flush=True)
    failed = [n for n, s in results if s in ("FAILED", "BUSY")]
    common.audit(T, "fetch_sync", files=0, actor=actor,
                 status="SUCCESS" if not failed and not left else
                 "WARNING " + ",".join(failed + [f"missing {r['key']}" for r in left]))
    return "done", results


def print_check(tickers, as_json=False):
    out = {}
    for T in tickers:
        why = refusal(T)
        out[T] = {"refused": why} if why else status(T)
    if as_json:
        print(json.dumps(out, ensure_ascii=False, indent=1))
        return out
    for T, rows in out.items():
        print(f"\n== fetch_sync check {T} ==")
        if isinstance(rows, dict):
            print(f"  [refused] {rows['refused']}")
            continue
        for r in rows:
            tag = "required" if r["required"] else "optional"
            print(f"  {r['light']} {r['label']:<11} {tag:<8} {r['text']}")
        bad = errors(rows)
        print(f"  -> {len(bad)} required item(s) missing" + (f": {', '.join(r['label'] for r in bad)}" if bad else "")
              + f" · default fetch: {', '.join(sorted(default_choice(rows))) or 'nothing'}")
    return out


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("tickers", nargs="?", help="VIH or VIH,RJH")
    ap.add_argument("--check", action="store_true", help="status only (no network, nothing fetched)")
    ap.add_argument("--json", action="store_true", help="with --check: machine-readable")
    ap.add_argument("--do", help="comma list of " + ",".join(REQUIRED + OPTIONAL[:-1]) + ", 'auto' or 'none' (only "
                                 "rebuild_index / NotebookLM / readiness)")
    ap.add_argument("--include", default="oppday,thaivi,broker",
                    help="with --do auto: optional items auto may fetch (default oppday,thaivi,broker)")
    ap.add_argument("--nlm", choices=NLM_MODES, help="NotebookLM after the fetch (default: upload when not green)")
    ap.add_argument("--stop", action="store_true", help="stop a running fetch_sync after its current step")
    ap.add_argument("--no-index", action="store_true", help="skip the per-stock rebuild_index (daily_run rebuilds once at the end)")
    ap.add_argument("--actor", default="CLI_MANUAL")
    a = ap.parse_args(argv)

    if a.stop:
        pid = running_pid()
        if not pid:
            print("[stop] No fetch_sync run is running.", flush=True)
            return 0
        RUN_DIR.mkdir(parents=True, exist_ok=True)
        STOP_FILE.write_text(datetime.now().isoformat(timespec="seconds"), encoding="utf-8")
        common.audit("fetch_sync", "fetch_sync_stop_requested", actor=a.actor)
        print(f"[stop] Stop requested: run PID {pid} will stop after its current step.", flush=True)
        return 0
    if not a.tickers:
        ap.error("tickers are required")
    tickers = [t.strip().upper() for t in a.tickers.replace(" ", ",").split(",") if t.strip()]
    if a.check or not a.do:
        print_check(tickers, a.json)
        common.audit(",".join(tickers)[:200], "fetch_sync_check", actor=a.actor)
        return 0
    do = a.do.strip().lower()
    wanted = None if do == "auto" else set() if do == "none" else {x.strip().lower() for x in do.split(",") if x.strip()}
    include = {x.strip().lower() for x in a.include.split(",") if x.strip()}
    bad = (wanted or set()) - set(REQUIRED + OPTIONAL[:-1])
    if bad:
        ap.error(f"unknown --do item(s) {sorted(bad)}")
    if not acquire_lock():
        print(f"[busy] Another fetch_sync run is running (PID {running_pid()}).", flush=True)
        return 1
    summary = []
    try:
        for T in tickers:
            why = refusal(T)
            if why:
                print(f"[refused] {why}", flush=True)
                common.audit(T, "fetch_sync", status="REFUSED", actor=a.actor)
                summary.append(f"{T} REFUSED")
                continue
            rows = status(T)
            chosen = ({k for k in default_choice(rows) if k in REQUIRED or k in include}
                      if wanted is None else set(wanted))
            nlm_green = all(r["light"] == GREEN for r in rows if r["key"] == "nlm")
            nlm = a.nlm or ("off" if nlm_green and not (chosen - {"nlm"}) else "upload")
            how, res = run_one(T, chosen - {"nlm"}, nlm, a.actor, index=not a.no_index)
            summary.append(f"{T} " + ("STOPPED" if how == "stopped" else
                                      ("WARNING" if any(s in ("FAILED", "BUSY") for _, s in res) else
                                       "OK (SEC 403)" if any(s == "WARNING" for _, s in res) else "OK")))
            if how == "stopped":
                break
    finally:
        release_lock()
    print("\n[done] fetch_sync: " + " · ".join(summary), flush=True)
    if any(s.endswith("STOPPED") or s.endswith("WARNING") or s.endswith("REFUSED") for s in summary):
        return 1
    return 3 if any(s.endswith("(SEC 403)") for s in summary) else 0


if __name__ == "__main__":
    sys.exit(main())
