r"""daily_run.py - the scheduled fetch (owner 2026-11-21): Windows tasks run it at 09:00 and 18:00. Plain Python, no AI.

    python -X utf8 scripts\daily_run.py --dry-run      # print the steps, run nothing
    python -X utf8 scripts\daily_run.py                # run (actor SCHEDULED when started by the task)

Queue = common.queue() (blacklist skip -> holdlist -> watchlist). Steps, one after another; a failed step never stops
the next ones:
  1 fetch_sync   <queue> --do auto --include oppday --nlm off --no-index   FS / MD&A / One Report / Oppday that the check says missing
  2 set_news     incremental SET announcements
  3 fetch_thaivi --queue
  4 fetch_broker --step email consensus pack export --no-gmail   (replaces the old 12:30 task; Tisco stays manual)
  5 fetch_ir_web <T>  DRY RUN only, for stocks with saved IR URLs (data/ir_web/sites.json); the owner applies
  6 rebuild_index (whole lake)
One run at a time (data/daily_run/run.lock). Result: data/daily_run/last_run.json, logs/daily_run/<stamp>.log
(when started with --log), one audit line, and a Telegram line of what is new (if TELEGRAM_* are in .env).
"""
import argparse, json, os, sys
from datetime import datetime
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import common                                   # noqa: E402

RUN_DIR = common.DATA_DIR / "daily_run"
LOCK = RUN_DIR / "run.lock"
LAST = RUN_DIR / "last_run.json"


def ir_tickers(queue):
    f = common.DATA_DIR / "ir_web" / "sites.json"
    try:
        saved = json.loads(f.read_text(encoding="utf-8"))
    except Exception:
        return []
    return [t for t in queue if t in saved]


def steps(queue, actor):
    a = ["--actor", actor]
    out = []
    if queue:
        out.append(("fetch_sync", "fetch_sync.py", [",".join(queue), "--do", "auto", "--include", "oppday", "--nlm", "off", "--no-index", *a]))
    out.append(("set_news", "set_news.py", a))
    out.append(("fetch_thaivi", "fetch_thaivi.py", ["--queue", *a]))
    # email = KS papers from Outlook (--no-gmail until GMAIL_* are in .env); replaced the 12:30 task "MyData fetch_broker"
    out.append(("fetch_broker", "fetch_broker.py", ["--step", "email", "consensus", "pack", "export", "--no-gmail", *a]))
    for t in ir_tickers(queue):
        out.append((f"fetch_ir_web {t} (dry run)", "fetch_ir_web.py", [t, "--threads", "2", *a]))
    out.append(("rebuild_index", "rebuild_index.py", []))
    return out


def take_lock():
    RUN_DIR.mkdir(parents=True, exist_ok=True)
    if LOCK.is_file():
        try:
            pid = int(LOCK.read_text().split()[0])
        except Exception:
            pid = 0
        if common.pid_alive(pid):
            return False
    LOCK.write_text(f"{os.getpid()} {datetime.now().isoformat(timespec='seconds')}")
    return True


def run(actor="CLI_MANUAL", runner=None, notify=True):
    """Run every step. runner(script, *args) -> (status, rc); default new_stock.run_step."""
    if runner is None:
        from new_stock import run_step as runner
    if not take_lock():
        print("[busy] another daily_run is running")
        common.audit("daily_run", "DAILY_RUN", 0, "SKIPPED busy", actor=actor)
        return None
    start = datetime.now().isoformat(timespec="seconds")
    res = {"start": start, "end": None, "actor": actor, "queue": len(common.queue()), "steps": []}
    try:
        for name, script, args in steps(common.queue(), actor):
            print(f"\n== {name}", flush=True)
            t0 = datetime.now()
            try:
                status, rc = runner(script, *args)
            except Exception as e:                     # a broken step never stops the run
                status, rc = f"FAILED {type(e).__name__}", -1
            res["steps"].append({"step": name, "status": status, "rc": rc,
                                 "seconds": round((datetime.now() - t0).total_seconds())})
    finally:
        res["end"] = datetime.now().isoformat(timespec="seconds")
        bad = [s["step"] for s in res["steps"] if s["status"] not in ("OK", "WARNING")]
        warn = [s["step"] for s in res["steps"] if s["status"] == "WARNING"]   # SEC iDisc 403 only
        res["status"] = ("PARTIAL " + ", ".join(bad) if bad else
                         "WARNING (SEC 403) " + ", ".join(warn) if warn else "OK")
        new = new_since(start)
        res["new"] = new
        LAST.write_text(json.dumps(res, ensure_ascii=False, indent=1), encoding="utf-8")
        LOCK.unlink(missing_ok=True)
        common.audit("daily_run", "DAILY_RUN", sum(int(x.rsplit(" ", 1)[-1]) for x in new.split(", ") if x) if new else 0,
                     f"PARTIAL {len(bad)} failed" if bad else "WARNING SEC403" if warn else "SUCCESS", actor=actor)
        print(f"\ndaily_run {res['status']}; new: {new or 'nothing'}")
        if notify and not os.environ.get("MYDATA_NO_NOTIFY"):
            common.telegram(f"MyData {start[11:16]} run {res['status']}\nnew: {new or 'nothing'}")
    return res


def new_since(start):
    """'BH FS 1, CPALL Broker 3' for items that arrived during this run (not the board's seen marks)."""
    try:
        import news_status as N
        q = common.queue()
        found = {}
        for part in (N.lake_items(q, start), N.news_items(q, start)):
            for k, v in part.items():
                found.setdefault(k, {}).update(v)
        board = {t: {} for t in q}
        for (t, f), items in found.items():
            board.setdefault(t, {})[f] = list(items.values())
        return N.summary(board)
    except Exception as e:
        return f"(summary failed: {type(e).__name__})"


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--dry-run", action="store_true", help="print the steps only")
    ap.add_argument("--actor", default="CLI_MANUAL")
    ap.add_argument("--log", action="store_true", help="also write logs/daily_run/<stamp>.log (used by the task)")
    a = ap.parse_args()
    if a.dry_run:
        q = common.queue()
        print(f"queue: {len(q)} stocks")
        for name, script, args in steps(q, a.actor):
            shown = [x if len(str(x)) < 80 else str(x)[:77] + "..." for x in args]
            print(f"  {name:28} {script} {' '.join(map(str, shown))}")
        return
    if a.log:
        d = common.LOG_DIR / "daily_run"
        d.mkdir(parents=True, exist_ok=True)
        f = open(d / f"{datetime.now():%Y%m%d_%H%M}.log", "w", encoding="utf-8", buffering=1)
        sys.stdout = sys.stderr = f
    res = run(actor=a.actor)
    sys.exit(0 if res and (res["status"] == "OK" or res["status"].startswith("WARNING")) else 1)


if __name__ == "__main__":
    main()
