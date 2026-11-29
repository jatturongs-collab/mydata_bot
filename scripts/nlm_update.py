r"""nlm_update.py - bring one stock's NotebookLM notebook up to date with the lake (packer + sync in one step).

    python -X utf8 scripts\nlm_update.py VIH              # dry run: what would be staged / uploaded, changes nothing
    python -X utf8 scripts\nlm_update.py VIH --apply      # stage + upload + verify

Decision:
  no _nlm_staged\manifest.json        -> nlm_packer.py T --apply            (first pack)
  lake files not in the staged pack   -> nlm_packer.py T --delta --apply    (new sources only; old ones untouched)
  then, if a staged source is not verified in the notebook (or there is no notebook yet)
                                      -> nlm_sync.py T --apply [--allow-nonempty]
  --allow-nonempty is passed only for a notebook listed in notebooks-index.md (made by nlm_sync). Any other
  notebook that already holds sources makes nlm_sync refuse: the owner decides. Nothing is ever deleted;
  nlm_sync stops at the 50-source limit. Needs `nlm login` done by the owner.
"""
import argparse, shutil, subprocess, sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import common          # noqa: E402
import readiness       # noqa: E402


def _run(script, *args):
    print(f"\n$ {script} {' '.join(args)}", flush=True)
    p = subprocess.run([sys.executable, "-X", "utf8", str(HERE / script), *args], cwd=HERE,
                       capture_output=True, text=True, encoding="utf-8", errors="replace")
    out = (p.stdout + ("\n" + p.stderr if p.stderr.strip() else "")).rstrip()
    if out:
        print(out, flush=True)
    return p.returncode, out


def _not_uploaded(tdir, T):
    import registry
    man, _unstaged, _n = readiness.unstaged_files(tdir, T)
    nid = readiness.notebook_id(T)
    if not man:
        return None, nid
    return [s["name"] for s in man["sources"]
            if not nid or not registry.find(source_key=f"nlm:{nid}:{s['sha256']}")], nid


def update(T, apply=False, actor="CLI_MANUAL", market="TH"):
    """Returns 0 ok / up to date, 1 failed, 2 refused / needs the owner."""
    T = T.upper()
    tdir = common.ticker_dir(T, market)
    mode = "APPLY" if apply else "DRY RUN"
    print(f"== nlm_update {T} | {mode}", flush=True)
    if not tdir.is_dir():
        print(f"[nlm] no lake folder for {T}: {tdir}", flush=True)
        return 1
    man, unstaged, wanted = readiness.unstaged_files(tdir, T)
    rc, status = 0, "SUCCESS"

    # 1. pack
    if man is None and not wanted:
        print("[nlm] nothing to pack: no filings / transcripts with the lake naming standard.", flush=True)
        return 0
    if man is None:
        print(f"[nlm] first pack: {wanted} filings / transcripts", flush=True)
        rc, _ = _run("nlm_packer.py", T, *(["--apply"] if apply else []))
    elif unstaged:
        print(f"[nlm] {len(unstaged)} new lake file(s) -> delta sources", flush=True)
        rc, _ = _run("nlm_packer.py", T, "--delta", *(["--apply"] if apply else []))
    else:
        print("[nlm] staged pack is up to date with the lake.", flush=True)
    if rc != 0:
        print(f"[nlm] packer failed (rc={rc}); notebook not touched.", flush=True)
        common.audit(T, "nlm_update", status="FAILED", actor=actor)
        return 1
    if not apply and (man is None or unstaged):
        print("[nlm] dry run: the upload step runs after the pack is written (--apply).", flush=True)
        return 0

    # 2. sync
    todo, nid = _not_uploaded(tdir, T)
    if not todo and nid:
        print(f"[nlm] notebook {nid[:8]}… already holds every staged source: up to date.", flush=True)
    else:
        if apply and not shutil.which("nlm"):
            print("[nlm] `nlm` is not on PATH: install it and run `nlm login` yourself, then try again.", flush=True)
            common.audit(T, "nlm_update", status="FAILED", actor=actor)
            return 1
        args = [T] + (["--apply"] if apply else []) + (["--allow-nonempty"] if nid else [])
        rc, out = _run("nlm_sync.py", *args)
        if rc != 0:
            refused = "REFUSED" in out or "stop and ask" in out or "Several" in out
            hint = " (if it says login / auth: run `nlm login` yourself)" if not refused else ""
            print(f"[nlm] nlm_sync {'refused - owner decision needed' if refused else 'failed'} (rc={rc}){hint}.", flush=True)
            status = "WARNING" if refused else "FAILED"
            rc = 2 if refused else 1

    rows = [r for r in readiness.check(T, market) if r["check"].startswith("nlm_")]
    for r in rows:
        print(f"[readiness] {r['light']} {r['check']}: {r['text']}", flush=True)
    if apply:
        common.audit(T, "nlm_update", status=status, actor=actor)
    return rc


def main():
    ap = argparse.ArgumentParser(description="Pack + sync one stock's NotebookLM notebook (dry run by default)")
    ap.add_argument("tickers", nargs="+")
    ap.add_argument("--apply", action="store_true", help="write the pack and upload (default: dry run)")
    ap.add_argument("--actor", default="CLI_MANUAL")
    a = ap.parse_args()
    tickers = [t.strip().upper() for x in a.tickers for t in x.split(",") if t.strip()]
    return max([update(t, a.apply, a.actor) for t in tickers] or [0])


if __name__ == "__main__":
    sys.exit(main())
