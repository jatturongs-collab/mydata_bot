"""One-off (2026-11-14): rename data_lake files  YYYY-MM-DD_56-1_...  ->  YYYY-MM-DD_One-Report_...  (TYPE renamed in naming.py).

python -X utf8 rename_one_report.py            # DRY RUN, prints the plan
python -X utf8 rename_one_report.py --apply    # rename, update registry.db paths, write etc\\_migration\\rename_one_report.csv, rebuild INDEX/MANIFEST

Never overwrites: if the target name exists the file is skipped and reported. Files that do not follow the standard
(e.g. 56-1_from-drive_2026-11-07.md) are left alone.
"""
import argparse, csv, re, sqlite3
from datetime import datetime
from pathlib import Path
import rebuild_index
from common import LAKE, MIGRATION_DIR
import registry

PAT = re.compile(r"^(\d{4}-\d{2}-\d{2})_56-1_(.+)$")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--apply", action="store_true")
    a = ap.parse_args()
    plan, skipped = [], []
    for f in sorted(LAKE.glob("*/*/*/*")):
        m = PAT.match(f.name) if f.is_file() else None
        if not m:
            continue
        dst = f.with_name(f"{m.group(1)}_One-Report_{m.group(2)}")
        (skipped if dst.exists() else plan).append((f, dst))
    for f, d in plan:
        print(f"{'RENAME' if a.apply else 'would rename'}  {f.parent.parent.name}/{f.parent.name}/{f.name}  ->  {d.name}")
    for f, d in skipped:
        print(f"SKIP (target exists)  {f}")
    print(f"{len(plan)} to rename, {len(skipped)} skipped")
    if not a.apply or not plan:
        return
    mig = MIGRATION_DIR
    mig.mkdir(parents=True, exist_ok=True)
    log = mig / "rename_one_report.csv"
    new = not log.exists()
    c = sqlite3.connect(registry.DB)
    tickers = set()
    with log.open("a", newline="", encoding="utf-8") as h:
        w = csv.writer(h)
        if new:
            w.writerow(["when", "old_path", "new_path"])
        for f, d in plan:
            f.rename(d)
            w.writerow([datetime.now().isoformat(timespec="seconds"), f, d])
            c.execute("UPDATE items SET path=? WHERE path=?", (str(d), str(f)))
            tickers.add(f.parent.parent.name)
    c.commit()
    rebuild_index.build(sorted(tickers))


if __name__ == "__main__":
    main()
