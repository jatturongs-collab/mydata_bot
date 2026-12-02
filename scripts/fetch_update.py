r"""fetch_update.py - quarterly update of stocks the lake already has: pick WHAT to fetch with one case number.

    python -X utf8 scripts\fetch_update.py VIH,BCH --period latest --case 2 --nlm auto
    python -X utf8 scripts\fetch_update.py VIH --period 2569Q3 --case 7 --parts fs,oppday --nlm ask
    python -X utf8 scripts\fetch_update.py --stop          # stop after the current stock

Cases (parts):  1 fs · 2 fs+oppday · 3 fs+oppday+report · 4 oppday · 5 oppday+report · 6 report · 7 --parts
  fs     = SEC FS + FS2 (+ FS3 for Q4) + MD&A        oppday = Oppday slides + transcripts
  report = 56-1 / One Report
Each stock runs fetch_set --period P with only the chosen steps (SET / Jitta factsheets and JUMP+ are skipped),
publishes to the lake (copy-only) and does NotebookLM auto (delta upload) or ask (readiness shows what to do).
Per stock: status SUCCESS | NO_NEW (nothing new published yet) | WARNING (only SEC iDisc 403; exit 3) | PARTIAL (some step printed an error) | FAILED |
REFUSED, the new lake files by TYPE, and the error lines. Summary: logs\fetch_update_runs\summary_<ts>.csv.
One run at a time (data\fetch_update\run.lock); refuses to start while fetch_set is running.
"""
import argparse, csv, os, re, subprocess, sys
from datetime import datetime
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import common                                  # noqa: E402

RUN_DIR = common.DATA_DIR / "fetch_update"
LOCK_FILE = RUN_DIR / "run.lock"
STOP_FILE = RUN_DIR / "STOP"
RUNS_DIR = common.LOG_DIR / "fetch_update_runs"
FETCH_SET_LOCK = HERE.parent / "data" / "fetch_set" / "run.lock"     # same path fetch_set.running_pid() reads

PARTS = ("fs", "oppday", "report")
PART_LABEL = {"fs": "FS/MD&A", "oppday": "Oppday/Oppday transcription", "report": "Annual report/One Report"}
CASES = {1: ("fs",), 2: ("fs", "oppday"), 3: ("fs", "oppday", "report"), 4: ("oppday",),
         5: ("oppday", "report"), 6: ("report",)}
FREE_CASE = 7
LAKE_TYPES = ("FS", "MDA", "Oppday", "One-Report")
SUMMARY_FIELDS = ["ticker", "period", "case", "parts", "status", "new_files", "new_by_type", "errors", "nlm_book", "log"]
_PERIOD = re.compile(r"^(latest|25\d\d[Qq][1-4])$")
# error lines in fetch_set output (it prints errors and carries on, so rc alone says little)
_ERR = re.compile(r"^\s*(❌|Traceback|[A-Za-z]*Error\b)|ล้มเหลว|NotebookLM update did not finish|"
                  r"NotebookLM was not updated|NotebookLM update error")
SEC403 = "[SEC 403]"   # fetch_set's SEC iDisc 403 marker: a WARNING, not an error
RC_WARNING = 3         # exit code: only warnings (run_step reads it as WARNING, daily_run does not fail on it)
BUSY_WORDS = ("[busy]", "Another fetch_set run is running", "already running")


# ---------------------------------------------------------------- case -> fetch_set arguments
def parts_for(case, parts=None):
    """Case number (+ free --parts for case 7) -> tuple of parts. Raises ValueError on a bad choice."""
    case = int(case)
    if case == FREE_CASE:
        chosen = tuple(p for p in PARTS if p in {x.strip().lower() for x in (parts or []) if x.strip()})
        bad = {x.strip().lower() for x in (parts or []) if x.strip()} - set(PARTS)
        if bad:
            raise ValueError(f"unknown part(s) {sorted(bad)}; allowed {list(PARTS)}")
        if not chosen:
            raise ValueError("case 7 needs at least one part: --parts fs,oppday,report")
        return chosen
    if case not in CASES:
        raise ValueError(f"case must be 1-7, got {case}")
    return CASES[case]


def fetch_set_args(T, period, parts, nlm, actor):
    """fetch_set.py arguments for one stock. --period already skips One Report, transcripts and JUMP+ unless asked."""
    a = [T, "--period", period]
    if "fs" not in parts:
        a += ["--skip-fs", "--skip-fs2", "--skip-fs3", "--skip-mda"]
    a += ["--with-transcripts"] if "oppday" in parts else ["--skip-oppday"]
    if "report" in parts:
        a += ["--with-reports"]
    a += ["--skip-set-factsheet", "--skip-jitta", "--nlm", nlm, "--actor", actor]
    return a


# ---------------------------------------------------------------- lake snapshot / output reading
def lake_files(T, market="TH"):
    """Set of 'folder/relative path' for the stock's filings\\ and transcripts\\ (names only, cheap)."""
    base = common.LAKE / market / T
    out = set()
    for sub in ("filings", "transcripts"):
        d = base / sub
        if d.is_dir():
            out |= {f"{sub}/{p.relative_to(d).as_posix()}" for p in d.rglob("*") if p.is_file()}
    return out


def by_type(paths):
    """{'FS': 3, 'MDA': 2, ...} from lake names YYYY-MM-DD_<TYPE>_...; other types counted as 'other'."""
    out = {}
    for p in paths:
        parts = p.rsplit("/", 1)[-1].split("_")
        t = parts[1] if len(parts) > 2 and parts[1] in LAKE_TYPES else "other"
        out[t] = out.get(t, 0) + 1
    return out


def error_lines(lines):
    return [l.strip() for l in lines if _ERR.search(l)]


def classify(rc, busy, new, errors, sec403=False):
    """Status of one stock from the fetch_set result. SEC iDisc 403 alone -> WARNING (SET news still gave FS2/MD&A;
    fetch_sync's after-run check flags it if the FS is really missing)."""
    if busy or rc:
        return "FAILED"
    if errors:
        return "PARTIAL"
    if sec403:
        return "WARNING"
    return "SUCCESS" if new else "NO_NEW"


def run_fetch_set(args):
    """Run fetch_set, stream its output into ours (indented) and keep every line. -> (rc, lines, busy)."""
    p = subprocess.Popen([sys.executable, "-X", "utf8", str(HERE / "fetch_set.py"), *map(str, args)], cwd=HERE,
                         stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, encoding="utf-8",
                         errors="replace")
    lines = []
    for line in p.stdout:
        print("    " + line.rstrip(), flush=True)
        lines.append(line.rstrip("\n"))
    rc = p.wait()
    busy = bool(rc) and any(w in l for l in lines[-40:] for w in BUSY_WORDS)
    return rc, lines, busy


def nlm_state(T):
    try:
        import readiness
        row = next((r for r in readiness.check(T) if r["check"] == "nlm_book"), None)
        return f"{row['light']} {row['text']}" if row else ""
    except Exception as e:                      # readiness is a report; never let it fail the run
        return f"(readiness error: {e})"


def refusal(T):
    import update_stock
    return update_stock.refusal(T)


# ---------------------------------------------------------------- one run at a time
def _pid_in(lock):
    try:
        pid = int(lock.read_text(encoding="utf-8").split()[0])
    except (OSError, ValueError, IndexError):
        return None
    return pid if common.pid_alive(pid) else None


def running_pid():
    return _pid_in(LOCK_FILE)


def fetch_set_pid():
    return _pid_in(FETCH_SET_LOCK)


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


def own_log_name():
    """Log file name when started by the dashboard (dash_utils.start_background writes '<pid> <log name>' to
    logs\\fetch_update_runs\\last.pid); '' when run by hand."""
    try:
        pid, name = (RUNS_DIR / "last.pid").read_text(encoding="utf-8").split()[:2]
        return name if int(pid) == os.getpid() else ""
    except (OSError, ValueError):
        return ""


def write_summary(rows, path):
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=SUMMARY_FIELDS)
        w.writeheader()
        for r in rows:
            w.writerow({k: r.get(k, "") for k in SUMMARY_FIELDS})
    return path


def update_one(T, period, case, parts, nlm, actor, log_name=""):
    """Fetch one stock -> summary row dict."""
    row = {"ticker": T, "period": period, "case": case, "parts": "+".join(parts), "log": log_name}
    why = refusal(T)
    if why:
        print(f"  [refused] {why}", flush=True)
        row.update(status="REFUSED", new_files=0, new_by_type="", errors=why, nlm_book="")
        common.audit(T, "fetch_update", status="REFUSED", actor=actor)
        return row
    before = lake_files(T)
    rc, lines, busy = run_fetch_set(fetch_set_args(T, period, parts, nlm, actor))
    new = sorted(lake_files(T) - before)
    errs = error_lines(lines)
    if busy:
        errs = ["fetch_set is busy: another fetch_set run holds the lock"] + errs
    elif rc and not errs:
        errs = [f"fetch_set exited with rc={rc}: " + (lines[-1].strip() if lines else "(no output)")]
    sec403 = any(SEC403 in l for l in lines)
    status = classify(rc, busy, new, errs, sec403)
    if status == "WARNING":
        errs = ["WARNING (SEC 403): SEC iDisc refused; FS2 / MD&A from SET news used"]
    types = by_type(new)
    row.update(status=status, new_files=len(new), new_by_type=" ".join(f"{k}:{v}" for k, v in sorted(types.items())),
               errors=" | ".join(errs), nlm_book=nlm_state(T))
    print(f"  [result] {T}: {status} · new lake files {len(new)} ({row['new_by_type'] or '-'}) · "
          f"errors {len(errs)} · NotebookLM {row['nlm_book'] or '-'}", flush=True)
    for f in new:
        print(f"    + {f}", flush=True)
    for e in errs:
        print(f"    ! {e}", flush=True)
    common.audit(T, "fetch_update", files=len(new), status=status, actor=actor)
    return row


def main(argv=None):
    ap = argparse.ArgumentParser(description="Quarterly update: fetch_set with only the parts of one case")
    ap.add_argument("tickers", nargs="?", help="VIH or VIH,BCH")
    ap.add_argument("--period", default="latest", help="latest (default) or e.g. 2569Q3")
    ap.add_argument("--case", type=int, default=1, help="1-7 (see the docstring); 7 = --parts")
    ap.add_argument("--parts", help="with --case 7: comma list of fs,oppday,report")
    ap.add_argument("--nlm", choices=["auto", "ask"], default="auto")
    ap.add_argument("--stop", action="store_true", help="stop a running fetch_update after its current stock")
    ap.add_argument("--actor", default="CLI_MANUAL")
    a = ap.parse_args(argv)

    if a.stop:
        pid = running_pid()
        if not pid:
            print("[stop] No fetch_update run is running.", flush=True)
            return 0
        RUN_DIR.mkdir(parents=True, exist_ok=True)
        STOP_FILE.write_text(datetime.now().isoformat(timespec="seconds"), encoding="utf-8")
        common.audit("fetch_update", "fetch_update_stop_requested", actor=a.actor)
        print(f"[stop] Stop requested: run PID {pid} stops after its current stock.", flush=True)
        return 0
    tickers = [t.strip().upper() for t in (a.tickers or "").replace(" ", ",").split(",") if t.strip()]
    if not tickers:
        ap.error("tickers are required")
    if not _PERIOD.match(a.period):
        ap.error(f"bad --period {a.period!r}: use latest or e.g. 2569Q3")
    period = a.period.lower() if a.period.lower() == "latest" else a.period.upper()
    try:
        parts = parts_for(a.case, (a.parts or "").split(","))
    except ValueError as e:
        ap.error(str(e))
    if fetch_set_pid():
        print(f"[busy] A fetch_set run is running (PID {fetch_set_pid()}); start fetch_update after it ends.", flush=True)
        return 1
    if not acquire_lock():
        print(f"[busy] Another fetch_update run is running (PID {running_pid()}).", flush=True)
        return 1

    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    summary = RUNS_DIR / f"summary_{stamp}.csv"
    log_name = own_log_name()
    rows = []
    try:
        print(f"== fetch_update | period {period} | case {a.case}: {' + '.join(PART_LABEL[p] for p in parts)} | "
              f"NotebookLM {a.nlm} | {len(tickers)} stock(s) | {datetime.now():%Y-%m-%d %H:%M}", flush=True)
        for i, T in enumerate(tickers, start=1):
            if STOP_FILE.exists():
                STOP_FILE.unlink(missing_ok=True)
                print(f"[stop] Stop requested: {i - 1}/{len(tickers)} stocks done; not run: "
                      f"{', '.join(tickers[i - 1:])}", flush=True)
                break
            print(f"\n### [{i}/{len(tickers)}] {T}", flush=True)
            rows.append(update_one(T, period, a.case, parts, a.nlm, a.actor, log_name))
            write_summary(rows, summary)              # rewritten after each stock, so the dashboard sees progress
    finally:
        release_lock()
        write_summary(rows, summary)
    bad = [r["ticker"] for r in rows if r["status"] not in ("SUCCESS", "NO_NEW", "WARNING")]
    warn = [r["ticker"] for r in rows if r["status"] == "WARNING"]
    print("\n### DONE " + " · ".join(f"{r['ticker']} {r['status']}" for r in rows), flush=True)
    print(f"summary: {summary}", flush=True)
    common.audit(",".join(tickers)[:200], "fetch_update_run", files=sum(int(r.get("new_files") or 0) for r in rows),
                 status=f"WARNING {','.join(bad)}" if bad else f"WARNING SEC403 {','.join(warn)}" if warn else "SUCCESS",
                 actor=a.actor)
    return 1 if bad else RC_WARNING if warn else 0


if __name__ == "__main__":
    sys.exit(main())
