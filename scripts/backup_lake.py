r"""backup_lake.py - copy the whole data lake (D:\data_lake) into the Google Drive backup (G:\My Drive\data_lake).

    python -X utf8 scripts\backup_lake.py --dry-run     # list what would be copied, change nothing
    python -X utf8 scripts\backup_lake.py               # copy

Rules (AGENTS.md backup exception, owner approved 2026-11-21):
  * add new files and update changed ones; a copy on G: that is NEWER than D: is never replaced (/XO)
  * never delete anything on D: or G: (no /PURGE, no /MIR)
  * the Tisco inbox (etc\tisco_broker) is skipped: fetch_broker --step tisco moves it to G: itself
Paths come from config\config.json (data_lake_dir -> backup_dir). Uses Windows robocopy.
A log of each run goes to logs\backup_lake\<timestamp>.log; one audit line per run.
"""
import argparse, re, subprocess, sys
from datetime import datetime
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import common                                   # noqa: E402

SKIP_DIRS = ["tisco_broker", "__pycache__", ".tmp.drivedownload", ".tmp.driveupload"]
SKIP_FILES = ["desktop.ini", "Thumbs.db", "~$*", "*.tmp", "*.partial", "*.crdownload"]


def build_cmd(src, dst, log, dry):
    cmd = ["robocopy", str(src), str(dst), "/E", "/XO", "/FFT", "/XJ", "/R:2", "/W:5",
           "/NP", "/NDL", "/UNILOG:" + str(log), "/TEE",
           "/XD", *SKIP_DIRS, "/XF", *SKIP_FILES]
    if dry:
        cmd.append("/L")
    return cmd


def summary(log):
    """Robocopy footer -> {'Dirs': (total, copied, ...), 'Files': ..., 'Bytes': ...}."""
    out = {}
    try:
        text = log.read_text(encoding="utf-16", errors="replace")
    except Exception:
        return out
    for key in ("Dirs", "Files", "Bytes"):
        m = re.findall(rf"^\s*{key}\s*:\s*(.+)$", text, re.M)
        if m:
            out[key] = m[-1].split()
    return out


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--dry-run", action="store_true", help="list only, copy nothing")
    a = ap.parse_args()

    src = common.LAKE
    dst = Path(common.CFG.get("backup_dir") or "")
    if not common.CFG.get("backup_dir"):
        sys.exit("config.json has no backup_dir")
    if not src.is_dir():
        sys.exit(f"lake not found: {src}")
    if not dst.anchor or not Path(dst.anchor).exists():
        sys.exit(f"backup drive not available: {dst.anchor or dst}")
    if dst.resolve() == src.resolve() or src.resolve() in dst.resolve().parents:
        sys.exit("backup_dir must be outside the lake")

    log_dir = common.LOG_DIR / "backup_lake"
    log_dir.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    log = log_dir / f"{stamp}{'_dry' if a.dry_run else ''}.log"

    print(f"{'DRY RUN - ' if a.dry_run else ''}{src}  ->  {dst}", flush=True)
    rc = subprocess.run(build_cmd(src, dst, log, a.dry_run)).returncode
    s = summary(log)
    files = s.get("Files", ["?", "?"])
    copied = int(files[1]) if len(files) > 1 and files[1].isdigit() else 0
    ok = rc < 8                                  # robocopy: 0-7 = success, >=8 = at least one failure
    print(f"\nrobocopy exit {rc} ({'OK' if ok else 'FAILED'}); files total/copied: {files[0]}/{files[1] if len(files) > 1 else '?'}; log: {log}")
    common.audit(str(dst), "BACKUP_LAKE_DRY" if a.dry_run else "BACKUP_LAKE",
                 0 if a.dry_run else copied, "SUCCESS" if ok else f"ERROR robocopy {rc}")
    sys.exit(0 if ok else 1)


if __name__ == "__main__":
    main()
