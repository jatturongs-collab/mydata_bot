r"""One-off helper (2026-11-14): re-date One-Report files already in the lake after migrate_thstock started using the
real SET receiveDate (annual-report\_filing_dates.json) instead of the fiscal-year-end fallback.

python -X utf8 redate_one_report.py MEGA            # DRY RUN
python -X utf8 redate_one_report.py MEGA --apply    # rename, update registry.db, log etc\_migration\redate_one_report.csv, rebuild INDEX

For each planned One-Report item the previous lake path is looked up in mapping_thstock.csv (by source file); if the
planned name differs only in date and the old file exists, it is renamed. Never overwrites; pointer files (.link.md) follow.
"""
import argparse, csv, re, sqlite3
from datetime import datetime
from pathlib import Path
import migrate_thstock as mt, rebuild_index, registry
from common import LAKE, MIGRATION_DIR


def norm(p):
    p = str(p).replace("\\", "/").lower()
    return re.sub(r"^(/mnt/)?([a-z])(:)?/", r"\2/", p)


def main():
    ap = argparse.ArgumentParser(); ap.add_argument("ticker"); ap.add_argument("--apply", action="store_true")
    a = ap.parse_args(); t = a.ticker.upper()
    mt.TH = Path(mt.TH)
    items, _, _ = mt.plan(t)
    last = {}
    for r in csv.DictReader(open(MIGRATION_DIR / "mapping_thstock.csv", encoding="utf-8")):
        if r["ticker"] == t:
            last[norm(r["old_path"])] = r["new_path"]
    pairs = []
    for it in items:
        if "One-Report" not in it.name:
            continue
        old = last.get(norm(it.src))
        if not old:
            continue
        old = LAKE / Path(*Path(str(old).replace("\\", "/")).parts[-4:]) if str(old).startswith("/mnt/") else Path(old)
        ptr = old.name.endswith(".link.md")
        new = old.with_name(it.name + (".link.md" if ptr else ""))
        if old.name == new.name:
            continue
        for o, n in ((old, new),):
            if o.exists():
                pairs.append((o, n))
    bad = [(o, n) for o, n in pairs if n.exists()]
    pairs = [(o, n) for o, n in pairs if not n.exists()]
    for o, n in pairs:
        print(("RENAME  " if a.apply else "would    ") + f"{o.name}  ->  {n.name}")
    for o, n in bad:
        print(f"SKIP (target exists) {n.name}")
    print(f"{len(pairs)} to rename, {len(bad)} skipped")
    if not a.apply or not pairs:
        return
    log = MIGRATION_DIR / "redate_one_report.csv"; new_log = not log.exists()
    c = sqlite3.connect(registry.DB)
    with log.open("a", newline="", encoding="utf-8") as h:
        w = csv.writer(h)
        if new_log:
            w.writerow(["when", "old_path", "new_path"])
        for o, n in pairs:
            try:
                o.rename(n)
            except OSError as e:            # file open in a viewer/indexer: leave it, rerun later
                print(f"LOCKED, skipped {o.name}: {e.__class__.__name__}"); continue
            w.writerow([datetime.now().isoformat(timespec="seconds"), o, n]); h.flush()
            c.execute("UPDATE items SET path=? WHERE path=?", ("/mnt/d/" + str(n).replace("\\", "/")[3:], "/mnt/d/" + str(o).replace("\\", "/")[3:]))
    c.commit(); rebuild_index.build([t])


if __name__ == "__main__":
    main()
