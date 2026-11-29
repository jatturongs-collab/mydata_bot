r"""SUPERSEDED 2026-11-21 by fetch_sync.py (Fetch -> fetch_set -> fetch_sync); kept for the CLI only.
update_stock.py - one-click refresh of a stock the lake already has. Steps come from data\update_prefs.json.

    python -X utf8 scripts\update_stock.py BH
    python -X utf8 scripts\update_stock.py --stop        # stop after the current step
    python -X utf8 scripts\update_stock.py --show-prefs  # print the saved preferences and the step plan

Steps (each its own script; a failed step does not stop the next ones), source steps only when switched on:
  fetch_set T --quick --quick-days N --nlm off · set_news --symbol T · fetch_thaivi T ·
  fetch_broker --step consensus pack export --ticker T
  then always: rebuild_index T · NotebookLM (auto: nlm_update --apply · ask: dry run · off: skipped) · readiness T
Blacklisted tickers and tickers without a lake folder are refused (use new_stock.py for a new stock).
One run at a time (data\update_stock\run.lock). Log lines use the new_stock format so the dashboard can parse them.
"""
import argparse, json, os, shutil, sys
from datetime import datetime
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import common                                  # noqa: E402
from new_stock import run_step                 # noqa: E402

RUN_DIR = common.DATA_DIR / "update_stock"
LOCK_FILE = RUN_DIR / "run.lock"
STOP_FILE = RUN_DIR / "STOP"
PREFS_FILE = common.DATA_DIR / "update_prefs.json"
DEFAULT_PREFS = {"fetch_set_quick": True, "quick_days": 90, "set_news": False, "thaivi": False,
                 "broker": False, "nlm": "ask"}


def load_prefs():
    """Saved preferences merged over the defaults (unknown keys ignored, bad file -> defaults)."""
    p = dict(DEFAULT_PREFS)
    try:
        saved = json.loads(PREFS_FILE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return p
    if isinstance(saved, dict):
        p.update({k: saved[k] for k in DEFAULT_PREFS if k in saved})
    if p["nlm"] not in ("off", "ask", "auto"):
        p["nlm"] = "ask"
    try:
        p["quick_days"] = max(7, min(730, int(p["quick_days"])))
    except (TypeError, ValueError):
        p["quick_days"] = DEFAULT_PREFS["quick_days"]
    return p


def save_prefs(prefs, actor="CLI_MANUAL"):
    """Write the preferences (a .bak copy of the old file is kept). Returns the saved dict."""
    p = dict(DEFAULT_PREFS)
    p.update({k: prefs[k] for k in DEFAULT_PREFS if k in prefs})
    PREFS_FILE.parent.mkdir(parents=True, exist_ok=True)
    if PREFS_FILE.is_file():
        shutil.copy2(PREFS_FILE, PREFS_FILE.with_suffix(".bak"))
    PREFS_FILE.write_text(json.dumps(p, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    common.audit("update_prefs", "update_stock_prefs_saved", files=1, actor=actor)
    return load_prefs()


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


def steps(T, prefs, actor):
    """[(name, script or None, args)] for one update run."""
    a = ["--actor", actor]
    out = []
    if prefs["fetch_set_quick"]:
        out.append(("fetch_set quick", "fetch_set.py", [T, "--quick", "--quick-days", prefs["quick_days"], "--nlm", "off", *a]))
    if prefs["set_news"]:
        out.append(("set_news", "set_news.py", ["--symbol", T, *a]))
    if prefs["thaivi"]:
        out.append(("fetch_thaivi", "fetch_thaivi.py", [T, *a]))
    if prefs["broker"]:
        out.append(("fetch_broker", "fetch_broker.py", ["--step", "consensus", "pack", "export", "--ticker", T, *a]))
    out.append(("rebuild_index", "rebuild_index.py", [T]))
    if prefs["nlm"] == "auto":
        out.append(("notebooklm", "nlm_update.py", [T, "--apply", *a]))
    elif prefs["nlm"] == "ask":
        out.append(("notebooklm (dry run)", "nlm_update.py", [T, *a]))
    else:
        out.append(("notebooklm", None, []))
    out.append(("readiness", "readiness.py", [T, *a]))
    return out


def describe(prefs, T="T"):
    """Human-readable chain of what one click runs."""
    return " → ".join(n for n, s, _ in steps(T, prefs, "X") if s is not None)


def refusal(T):
    """Reason the ticker cannot be updated, or None."""
    if T in set(common.read_list("blacklist")) | set(common.read_list_lake_blacklist()):
        return f"{T} is on the blacklist."
    if not (common.LAKE / "TH" / T).is_dir():
        return f"{T} has no lake folder - use New stock (new_stock.py) for a stock the lake does not have yet."
    return None


def main():
    ap = argparse.ArgumentParser(description="Update an existing stock: steps from data\\update_prefs.json")
    ap.add_argument("ticker", nargs="?")
    ap.add_argument("--stop", action="store_true", help="ask a running update_stock to stop after its current step")
    ap.add_argument("--show-prefs", action="store_true", help="print the saved preferences and the step plan")
    ap.add_argument("--actor", default="CLI_MANUAL")
    a = ap.parse_args()

    if a.show_prefs:
        p = load_prefs()
        print(json.dumps(p, indent=2), flush=True)
        print("steps:", describe(p), flush=True)
        return 0
    if a.stop:
        pid = running_pid()
        if not pid:
            print("[stop] No update_stock run is running.", flush=True)
            return 0
        RUN_DIR.mkdir(parents=True, exist_ok=True)
        STOP_FILE.write_text(datetime.now().isoformat(timespec="seconds"), encoding="utf-8")
        common.audit("update_stock", "update_stock_stop_requested", actor=a.actor)
        print(f"[stop] Stop requested: run PID {pid} will stop after its current step.", flush=True)
        return 0
    if not a.ticker:
        ap.error("ticker is required")
    T = a.ticker.strip().upper()
    why = refusal(T)
    if why:
        print(f"[refused] {why}", flush=True)
        common.audit(T, "update_stock", status="REFUSED " + ("blacklist" if "blacklist" in why else "no lake folder"),
                     actor=a.actor)
        return 2
    if not acquire_lock():
        print(f"[busy] Another update_stock run is running (PID {running_pid()}).", flush=True)
        return 1
    prefs = load_prefs()
    results = []
    try:
        print(f"== update_stock {T} | list=- | NotebookLM={prefs['nlm']} | {datetime.now():%Y-%m-%d %H:%M}", flush=True)
        print(f"[prefs] {json.dumps(prefs)}", flush=True)
        plan = steps(T, prefs, a.actor)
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
    print(f"\n[done] update_stock {T}: " + " · ".join(f"{n} {s}" for n, s in results), flush=True)
    common.audit(T, "update_stock", status="SUCCESS" if not bad else f"WARNING {','.join(bad)}", actor=a.actor)
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
