r"""Re-name FS / MD&A files of a NON-December fiscal-year stock (config/fiscal_year_end.csv).

python -X utf8 redate_fiscal.py TMW            # DRY RUN: table old -> new | header date | event_date
python -X utf8 redate_fiscal.py TMW --apply    # rename, registry.db, etc\_migration\redate_fiscal.csv,
                                               # data/file_facts.json (event_date, renamed_from), rebuild index
FS  : PERIOD stays (verified against the header); the date in front = the PERIOD END READ FROM THE STATEMENT HEADER
      (lake standard as RJH / VIH, owner 2026-11-26); the SET filing day -> manifest event_date.
      Header unreadable or not matching the period -> the group is left as is and listed for the owner (no guessing).
MD&A: date = filing day (unchanged); period from the SET headline (annual MD&A of a March year was named Q1).
Never overwrites, never deletes; text twins follow their original.
"""
import argparse, csv, re, sqlite3
from collections import defaultdict
from datetime import datetime
from pathlib import Path
import fiscal, migrate_thstock as mt, naming, rebuild_index, registry
from common import LAKE, MIGRATION_DIR, audit

NAME = re.compile(r"^(\d{4}-\d{2}-\d{2})_(FS|MDA)_((?:Q[1-4]|FY)-\d{4})(.*)$")


def _text(f):
    if f.suffix == ".txt":
        return f.read_text(encoding="utf-8", errors="replace")
    if f.suffix in (".xls", ".xlsx"):
        import pandas as pd
        df = next(iter(pd.read_excel(f, sheet_name=None, header=None).values()))
        return " ".join(str(v) for v in df.head(15).values.ravel() if str(v) != "nan")
    return ""


def fs_header(folder, d, per, t):
    """(header period-end date or None, where it was read)."""
    pick = lambda sub: sorted(folder.glob(f"{d}_FS_{per}_{sub}.*"), key=lambda p: (p.suffix != ".txt", p.name))
    aud = next((f for f in pick("auditor-report") if f.suffix == ".txt"), None)
    st = next((f for f in pick("statements") if f.suffix in (".txt", ".xls", ".xlsx")), None)
    hdr = mt.fs_header_end(_text(aud) if aud else "", _text(st) if st else "", t)
    return hdr, ", ".join(f.name.split("_", 3)[-1] for f in (aud, st) if f)


def main():
    ap = argparse.ArgumentParser(); ap.add_argument("ticker"); ap.add_argument("--apply", action="store_true")
    a = ap.parse_args(); t = a.ticker.upper()
    if fiscal.fy_end_month(t) == 12:
        raise SystemExit(f"{t} has a December year end: nothing to re-date")
    rows, folder = mt.set_news_rows(t), LAKE / "TH" / t / "filings"
    mda_head = {d: h for d, h in rows if "ฝ่ายจัดการ" in h}
    pairs, notes, facts, table = [], [], {}, []
    groups = defaultdict(list)
    for f in sorted(folder.iterdir()):
        m = NAME.match(f.name)
        if m:
            groups[(m.group(2), m.group(1), m.group(3))].append((f, m.group(4)))
    for (typ, d, per), members in sorted(groups.items(), key=lambda k: (k[0][0], fiscal.period_end(k[0][2], t), k[0][1])):
        if typ == "FS":
            hdr, where = fs_header(folder, d, per, t)
            if hdr is None:
                notes.append(f"FS {per} ({d}): header date UNREADABLE in {where or 'no text'} - left as is, owner to decide")
                continue
            if fiscal.period_from_date(hdr.month, hdr.year, t) != per:
                notes.append(f"FS {per} ({d}): header says {hdr}, which is not {per} - left as is, owner to decide")
                continue
            new_d, new_per = hdr.isoformat(), per
            event = mt.set_filing_date(t, per, rows) or (d if d != new_d else "")
        else:
            new_per = mt.period_from_headline(mda_head.get(d, ""), t)
            if not new_per:
                notes.append(f"MD&A dated {d}: no SET headline, left as is"); continue
            new_d, event, hdr = d, "", None
        for f, rest in members:
            sub, _, slug = rest.split(".")[0].lstrip("_").partition("_")     # statements[_en]
            base = naming.make_name(new_d, typ, new_per, sub if typ == "FS" else None, slug=(slug or None) if typ == "FS" else None)
            new = f.with_name(base + "".join(Path(rest).suffixes) if typ == "FS"
                              else f.name.replace(f"{d}_{typ}_{per}", base, 1))
            if typ == "FS":
                table.append((f.name, new.name if new.name != f.name else "(unchanged)", str(hdr), event or "?"))
                if event:
                    facts[f"filings/{new.name}"] = {"event_date": event}
            if new.name != f.name:
                pairs.append((f, new))
    bad = [(o, n) for o, n in pairs if n.exists()]
    pairs = [(o, n) for o, n in pairs if not n.exists()]
    for o, n in pairs:
        print(("RENAME  " if a.apply else "would   ") + f"{o.name}  ->  {n.name}")
    for o, n in bad:
        print(f"SKIP (target exists) {o.name} -> {n.name}")
    if table:
        w = max(len(r[0]) for r in table)
        print(f"\n{'old name':<{w}}  {'new name':<46} header      event_date")
        for r in table:
            print(f"{r[0]:<{w}}  {r[1]:<46} {r[2]:<11} {r[3]}")
    for n in notes:
        print("NOTE", n)
    print(f"{len(pairs)} to rename, {len(bad)} skipped, {len(facts)} event dates, {len(notes)} notes")
    if not a.apply:
        return
    log = MIGRATION_DIR / "redate_fiscal.csv"; new_log = not log.exists()
    c, done = sqlite3.connect(registry.DB), 0
    with log.open("a", newline="", encoding="utf-8") as h:
        w = csv.writer(h)
        if new_log:
            w.writerow(["when", "old_path", "new_path"])
        for o, n in pairs:
            try:
                o.rename(n)
            except OSError as e:
                print(f"LOCKED, skipped {o.name}: {e.__class__.__name__}"); continue
            done += 1
            w.writerow([datetime.now().isoformat(timespec="seconds"), o, n]); h.flush()
            for fmt in (lambda p: "/mnt/d/" + str(p).replace("\\", "/")[3:], str):
                c.execute("UPDATE items SET path=? WHERE path=?", (fmt(n), fmt(o)))
    c.commit()
    moved = [(f"filings/{o.name}", f"filings/{n.name}") for o, n in pairs if n.exists() and not o.exists()]
    rebuild_index.record_facts(t, facts, moved)
    audit(t, "redate_fiscal", files=done, status="SUCCESS" if done == len(pairs) else "PARTIAL")
    rebuild_index.build([t])


if __name__ == "__main__":
    main()
