r"""Make the Thai statements canonical for FS periods that the lake holds only in English (owner 2026-11-26, TMW).

python -X utf8 import_fs_thai.py TMW Q2-2566=<folder> Q3-2566=<folder> ...            # DRY RUN
python -X utf8 import_fs_thai.py TMW ... --apply

<folder> = a statement folder with FINANCIAL_STATEMENTS / NOTES / AUDITOR_REPORT (.xlsx/.docx or .xls/.doc) + .md
(Thstock set\fs2\FS2_Year<Y>_<Q>, or a SET download converted by fetch_set.convert_fs_folder).
Per period:
  1. the English files <period end>_FS_<P>_<sub>.* are renamed to <period end>_FS_<P>_<sub>_en.* (make_name slug 'en',
     same rule as the English MD&A) - never overwritten, never deleted;
  2. the Thai files are copied to the plain names (make_name) with their .md as the .txt twin.
The Thai folder must say the same period end in its header (migrate_thstock.fs_header_end) and be mostly Thai text,
else the period is skipped and listed. event_date (SET filing day) and renamed_from go to data/file_facts.json.
"""
import argparse, csv, re, shutil, sqlite3
from datetime import datetime
from pathlib import Path
import fiscal, migrate_thstock as mt, naming, rebuild_index as ri, registry
from common import LAKE, MIGRATION_DIR, audit

SUBS = (("FINANCIAL_STATEMENTS", "statements"), ("NOTES", "notes"), ("AUDITOR_REPORT", "auditor-report"))
PREF = (".xlsx", ".docx", ".xls", ".doc")
THAI = re.compile(r"[฀-๿]")


def thai_share(text):
    letters = re.findall(r"[A-Za-z฀-๿]", text)
    return len(THAI.findall(text)) / len(letters) if letters else 0.0


def plan_period(t, per, src, folder, rows):
    end = fiscal.period_end(per, t).isoformat()
    md = {stem: src / f"{stem}.md" for stem, _ in SUBS}
    hdr = mt.fs_header_end(mt.read_text(md["AUDITOR_REPORT"], 20000), mt.read_text(md["FINANCIAL_STATEMENTS"], 4000), t)
    share = thai_share(mt.read_text(md["FINANCIAL_STATEMENTS"], 8000))
    if hdr is None or hdr.isoformat() != end:
        return None, f"{per}: Thai header date {hdr} is not {end} - skipped, owner to decide"
    if share < 0.3:
        return None, f"{per}: source text is only {share:.0%} Thai - skipped"
    renames, copies = [], []
    for stem, sub in SUBS:
        for f in sorted(folder.glob(f"{end}_FS_{per}_{sub}.*")):
            ext = "".join(f.suffixes)
            renames.append((f, folder / (naming.make_name(end, "FS", per, sub, slug="en") + ext)))
        orig = [p for p in src.iterdir() if p.stem.upper() == stem and p.suffix.lower() in PREF]
        if not orig or not md[stem].is_file():
            return None, f"{per}: {stem} original or .md missing in {src} - skipped"
        o = min(orig, key=lambda p: PREF.index(p.suffix.lower()))
        base = naming.make_name(end, "FS", per, sub)
        copies += [(o, folder / (base + o.suffix.lower())), (md[stem], folder / (base + ".txt"))]
    ev = mt.set_filing_date(t, per, rows)
    return (renames, copies, ev, hdr, share), None


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("ticker"); ap.add_argument("periods", nargs="+", help="PERIOD=folder")
    ap.add_argument("--apply", action="store_true")
    a = ap.parse_args(); t = a.ticker.upper()
    folder, rows = LAKE / "TH" / t / "filings", mt.set_news_rows(t)
    plans, notes = {}, []
    for arg in a.periods:
        per, _, src = arg.partition("=")
        p, why = plan_period(t, per, Path(src), folder, rows)
        if why:
            notes.append(why)
        else:
            plans[per] = (p, Path(src))
    freed = {o for p, _ in plans.values() for o, _ in p[0]}          # plain names the English renames free first
    clash = [n for p, _ in plans.values() for _, n in p[0] + p[1] if n.exists() and n not in freed]
    for per, ((renames, copies, ev, hdr, share), src) in plans.items():
        print(f"== {per}  header {hdr}  Thai {share:.0%}  event_date {ev}  source {src}")
        for o, n in renames:
            print(f"   rename  {o.name}  ->  {n.name}")
        for o, n in copies:
            print(f"   copy    {o.name}  ->  {n.name}")
    for n in notes:
        print("NOTE", n)
    for n in clash:
        print("CLASH (target exists, nothing done for it)", n.name)
    print(f"{len(plans)} periods, {sum(len(p[0][0]) for p in plans.values())} renames, "
          f"{sum(len(p[0][1]) for p in plans.values())} copies, {len(notes)} notes, {len(clash)} clashes")
    if not a.apply or clash:
        return
    facts, moved, done = {}, [], 0
    c = sqlite3.connect(registry.DB)
    log = MIGRATION_DIR / "redate_fiscal.csv"
    mp = MIGRATION_DIR / "mapping_thstock.csv"
    with log.open("a", newline="", encoding="utf-8") as h, mp.open("a", newline="", encoding="utf-8") as mh:
        w, mw = csv.writer(h), csv.writer(mh)
        for per, ((renames, copies, ev, _, _), src) in plans.items():
            for o, n in renames:                       # English first: frees the plain names
                o.rename(n); done += 1
                w.writerow([datetime.now().isoformat(timespec="seconds"), o, n])
                moved.append((f"filings/{o.name}", f"filings/{n.name}"))
                for fmt in (lambda p: "/mnt/d/" + str(p).replace("\\", "/")[3:], str):
                    c.execute("UPDATE items SET path=? WHERE path=?", (fmt(n), fmt(o)))
                if ev:
                    facts[f"filings/{n.name}"] = {"event_date": ev}
            for o, n in copies:
                shutil.copyfile(o, n)
                hs, hd = registry.sha256_of(o), registry.sha256_of(n)
                assert hs == hd, f"hash mismatch {n.name}"
                mw.writerow([t, o, n, "COPY", hs, hd, "ok (Thai edition, owner 2026-11-26)"]); done += 1
                if ev:
                    facts[f"filings/{n.name}"] = {"event_date": ev}
    c.commit()
    ri.record_facts(t, facts, moved)
    audit(t, "import_fs_thai", files=done, status="SUCCESS")
    ri.build([t])


if __name__ == "__main__":
    main()
