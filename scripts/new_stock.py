r"""new_stock.py - bring a stock into the lake (new or update) in one go: filings, ThaiVI, broker papers, index, NotebookLM, readiness.

    python -X utf8 scripts\new_stock.py BH --mode new --list watchlist --nlm ask
    python -X utf8 scripts\new_stock.py TRT --mode update --nlm auto
    python -X utf8 scripts\new_stock.py --stop          # stop after the current step

Modes:
  new      stock does not exist in lake yet (default)
  update   stock already in lake; fetch new data (copy-only, never overwrites)

Steps (each its own script; a failed step does not stop the next ones):
  1 fetch_set T (full history, --nlm off)   2 fetch_thaivi T   3 fetch_broker --step backfill consensus pack export
  4 rebuild_index T   5 NotebookLM (auto: nlm_update --apply · ask: nlm_update dry run · off: skipped)   6 readiness T
Blacklisted tickers are refused. --list adds the ticker to config\<list>.txt (a .bak copy is kept), as the Lists page does.
One run at a time (data\new_stock\run.lock).
"""
import argparse, shutil, subprocess, sys
from datetime import datetime
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import common                                  # noqa: E402

RUN_DIR = common.DATA_DIR / "new_stock"
LOCK_FILE = RUN_DIR / "run.lock"
STOP_FILE = RUN_DIR / "STOP"
BUSY_WORDS = ("[busy]", "Another ThaiVI fetch is running", "Another fetch_set run is running", "already running")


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
    import os
    LOCK_FILE.write_text(f"{os.getpid()} {datetime.now().isoformat(timespec='seconds')}", encoding="utf-8")
    STOP_FILE.unlink(missing_ok=True)
    return True


def release_lock():
    import os
    try:
        if LOCK_FILE.read_text(encoding="utf-8").split()[0] == str(os.getpid()):
            LOCK_FILE.unlink()
    except (OSError, IndexError):
        pass


def add_to_list(T, name):
    """Append T to config\\<name>.txt unless it is already there. Returns a message."""
    f = common.ROOT / "config" / f"{name}.txt"
    if T in common.read_list(name):
        return f"{T} already in {f.name}"
    text = f.read_text(encoding="utf-8") if f.is_file() else ""
    if f.is_file():
        shutil.copy2(f, f.with_suffix(".bak"))
    f.write_text(text.rstrip() + ("\n" if text.strip() else "") + T + "\n", encoding="utf-8")
    return f"{T} added to {f.name} (backup {f.with_suffix('.bak').name})"


def run_step(script, *args):
    """Run scripts/<script>, stream its output into ours. -> (status OK|WARNING|FAILED|BUSY, rc); rc 3 = WARNING."""
    p = subprocess.Popen([sys.executable, "-X", "utf8", str(HERE / script), *map(str, args)], cwd=HERE,
                         stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, encoding="utf-8", errors="replace")
    tail = []
    for line in p.stdout:
        print("    " + line.rstrip(), flush=True)
        tail = (tail + [line])[-40:]
    rc = p.wait()
    if rc and any(w in l for l in tail for w in BUSY_WORDS):
        return "BUSY", rc
    if rc == 3:                                    # fetch_update: only warnings (SEC iDisc 403)
        return "WARNING", rc
    return ("OK" if rc == 0 else "FAILED"), rc


def steps(T, nlm, actor):
    a = ["--actor", actor]
    out = [("fetch_set", "fetch_set.py", [T, "--nlm", "off", *a]),
           ("fetch_thaivi", "fetch_thaivi.py", [T, *a]),
           ("fetch_broker", "fetch_broker.py", ["--step", "backfill", "consensus", "pack", "export", "--ticker", T, *a]),
           ("rebuild_index", "rebuild_index.py", [T])]
    if nlm == "auto":
        out.append(("notebooklm", "nlm_update.py", [T, "--apply", *a]))
    elif nlm == "ask":
        out.append(("notebooklm (dry run)", "nlm_update.py", [T, *a]))
    else:
        out.append(("notebooklm", None, []))
    out.append(("readiness", "readiness.py", [T, *a]))
    return out


def main():
    ap = argparse.ArgumentParser(description="New stock: fetch_set + ThaiVI + broker + index + NotebookLM + readiness")
    ap.add_argument("ticker", nargs="?")
    ap.add_argument("--mode", choices=["new", "update"], default="new", help="new = stock does not exist yet; update = stock exists, fetch new data")
    ap.add_argument("--list", choices=["watchlist", "holdlist", "none"], default="none")
    ap.add_argument("--nlm", choices=["off", "ask", "auto"], default="ask")
    ap.add_argument("--stop", action="store_true", help="ask a running new_stock to stop after its current step")
    ap.add_argument("--actor", default="CLI_MANUAL")
    a = ap.parse_args()

    if a.stop:
        pid = running_pid()
        if not pid:
            print("[stop] No new_stock run is running.", flush=True)
            return 0
        RUN_DIR.mkdir(parents=True, exist_ok=True)
        STOP_FILE.write_text(datetime.now().isoformat(timespec="seconds"), encoding="utf-8")
        common.audit("new_stock", "new_stock_stop_requested", actor=a.actor)
        print(f"[stop] Stop requested: run PID {pid} will stop after its current step.", flush=True)
        return 0
    if not a.ticker:
        ap.error("ticker is required")
    T = a.ticker.strip().upper()
    bl = set(common.read_list("blacklist")) | set(common.read_list_lake_blacklist())
    if T in bl:
        print(f"[refused] {T} is on the blacklist.", flush=True)
        common.audit(T, "new_stock", status="REFUSED blacklist", actor=a.actor)
        return 2
    all_list = common.LAKE / "all-list-TH.txt"
    if all_list.is_file() and T not in {l.split()[0].upper() for l in all_list.read_text(encoding="utf-8").splitlines() if l.strip()}:
        print(f"[warn] {T} is not in all-list-TH.txt - check the spelling. Continuing.", flush=True)
    if not acquire_lock():
        print(f"[busy] Another new_stock run is running (PID {running_pid()}).", flush=True)
        return 1
    results = []
    try:
        print(f"== new_stock {T} | mode={a.mode} | list={a.list} | NotebookLM={a.nlm} | {datetime.now():%Y-%m-%d %H:%M}", flush=True)
        if a.list != "none":
            print(f"[list] {add_to_list(T, a.list)}", flush=True)
        plan = steps(T, a.nlm, a.actor)
        for i, (name, script, args) in enumerate(plan, start=1):
            if STOP_FILE.exists():
                STOP_FILE.unlink(missing_ok=True)
                print(f"[stop] Stop requested: {i - 1}/{len(plan)} steps done; not run: "
                      f"{', '.join(n for n, _, _ in plan[i - 1:])}", flush=True)
                results.append(("stopped", "STOPPED"))
                break
            print(f"\n[step {i}/{len(plan)}] {name}: START", flush=True)
            status = "SKIPPED" if script is None else run_step(script, *args)[0]
            results.append((name, status))
            print(f"[step {i}/{len(plan)}] {name}: {status}", flush=True)
    finally:
        release_lock()
    bad = [n for n, s in results if s in ("FAILED", "BUSY")]
    print(f"\n[done] new_stock {T}: " + " · ".join(f"{n} {s}" for n, s in results), flush=True)
    common.audit(T, "new_stock", status="SUCCESS" if not bad else f"WARNING {','.join(bad)}", actor=a.actor)
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
