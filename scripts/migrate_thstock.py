"""Phase 2b: migrate one or more tickers from the old Thstock backup into D:\\data_lake\\TH\\<T>\\ (copy only, never overwrite).

python -X utf8 migrate_thstock.py CPAXT                 # DRY RUN: writes only logs\\plan_CPAXT.csv
python -X utf8 migrate_thstock.py CPAXT --apply         # copy + pointer files + index
python -X utf8 migrate_thstock.py CPAXT --pdf copy|link|auto     (default auto)
python -X utf8 migrate_thstock.py TASCO,PHG --pdf copy     # several tickers; one row each in logs\\migrate_runs\\summary_*.csv
(also run from the dashboard: Fetch -> Tools -> Migration Raw)

auto: core evidence PDFs (statements/MD&A/One Report/Oppday slides, <= 40 MB) are copied;
      bulky or opinion PDFs (ESG, broker, factsheet) become pointer files  <name>.pdf.link.md  (origin + size + sha256).
Text twins: the old fetch_set .md (repaired Thai + <!-- page N --> markers) is copied as the same-name .txt.
Anything without a reliable date/period goes to etc\\_migration\\needs_decision_thstock.csv (not copied).
"""
import argparse, csv, json, re, shutil, socket, sys
from collections import Counter
from datetime import date as _date, datetime
from pathlib import Path
import fiscal, naming, registry, rebuild_index
from common import CFG, LAKE, LOG_DIR, MIGRATION_DIR
from receipt import Receipt

TH = Path(CFG["thstock_dir"])
MIG = MIGRATION_DIR
BIG = 40 * 1024 * 1024
TH_MONTHS = {"มกราคม": 1, "กุมภาพันธ์": 2, "มีนาคม": 3, "เมษายน": 4, "พฤษภาคม": 5, "มิถุนายน": 6, "กรกฎาคม": 7,
             "สิงหาคม": 8, "กันยายน": 9, "ตุลาคม": 10, "พฤศจิกายน": 11, "ธันวาคม": 12}
EN_MONTHS = {m: i + 1 for i, m in enumerate(["January", "February", "March", "April", "May", "June", "July",
                                              "August", "September", "October", "November", "December"])}
Q_END = {3: "Q1", 6: "Q2", 9: "Q3"}
FILING_MONTH = {2: ("FY", -1), 5: ("Q1", 0), 8: ("Q2", 0), 11: ("Q3", 0)}


def overrides():
    """config/date_overrides.csv: source_name,date,period  (source_name = file or folder name in Thstock)."""
    f = Path(__file__).resolve().parents[1] / "config" / "date_overrides.csv"
    out = {}
    if f.is_file():
        with f.open(encoding="utf-8", newline="") as h:
            for r in csv.DictReader(h):
                if r.get("source_name"):
                    out[r["source_name"].strip()] = (r.get("date", "").strip(), r.get("period", "").strip())
    return out


class Item:
    def __init__(self, src, folder, name, core, note="", twin_of=None):
        self.src, self.folder, self.name, self.core, self.note = Path(src), folder, name, core, note
        self.twin_of = twin_of   # parent document item: a twin/card is skipped when its parent's content is already in the lake
        self.mode = "copy"
        self.status = ""


def period_from_text(text, t=None):
    """first 'DD <Month> YYYY' (English or Thai month) at a period end -> token like Q3-2568 / FY-2568
    (fiscal year end per stock: fiscal.py)."""
    for m in re.finditer(r"(\d{1,2})\s+(%s)\s+(\d{4})" % "|".join(list(TH_MONTHS) + list(EN_MONTHS)), text):
        mon = TH_MONTHS.get(m.group(2)) or EN_MONTHS.get(m.group(2))
        per = fiscal.period_from_date(mon, int(m.group(3)), t)
        if per:
            return per
    return None


def period_from_filing(d, t=None):
    """filing-month rule: SET filings arrive about two months after the period end (Feb / May / Aug / Nov)."""
    y, mo = int(d[:4]), int(d[5:7])
    if mo not in FILING_MONTH:
        return None
    end_mo, end_y = (mo - 2, y) if mo > 2 else (mo + 10, y - 1)
    return fiscal.period_from_date(end_mo, end_y, t)


TH_ABBR = {"ม.ค.": 1, "ก.พ.": 2, "มี.ค.": 3, "เม.ย.": 4, "พ.ค.": 5, "มิ.ย.": 6, "ก.ค.": 7, "ส.ค.": 8,
           "ก.ย.": 9, "ต.ค.": 10, "พ.ย.": 11, "ธ.ค.": 12}


def period_from_headline(h, t=None):
    """SET MD&A headline '... สิ้นสุดวันที่ 31 มี.ค. 2569' -> period token (fiscal year end per stock)."""
    m = re.search(r"สิ้นสุดวันที่\s*\d{1,2}\s*(%s)\s*(\d{4})" % "|".join(map(re.escape, TH_ABBR)), h or "")
    return fiscal.period_from_date(TH_ABBR[m.group(1)], int(m.group(2)), t) if m else None


_HDR = re.compile(r"(?:ณ\s*วันที่|สิ้นสุดวันที่|[Aa]s\s+at|[Ee]nded)\s*(\d{1,2})\s+(%s)\s+(\d{4})"
                  % "|".join(list(TH_MONTHS) + list(EN_MONTHS)))


def fs_header_end(auditor_text, statements_text, t=None):
    """Period end read from the statement header ('ณ วันที่ 30 กันยายน 2568' / 'As at 30 September 2025') -> date or None.
    The auditor / review report first: some workbooks open with a stale sheet (TMW annual sets start with a 2556/2557
    'balance sheet cost' sheet); then the start of the statements. None = unreadable: the caller must ask, not guess."""
    for text in (auditor_text, (statements_text or "")[:4000]):
        c = Counter()
        for m in _HDR.finditer(text or ""):
            mon = TH_MONTHS.get(m.group(2)) or EN_MONTHS.get(m.group(2))
            y = int(m.group(3)); y = y - 543 if y > 2400 else y
            try:
                d = _date(y, mon, int(m.group(1)))
            except ValueError:
                continue
            if fiscal.period_from_date(mon, y, t) and fiscal.period_end(fiscal.period_from_date(mon, y, t), t) == d:
                c[d] += 1
        if c:
            top = c.most_common(2)
            if len(top) == 1 or top[0][1] > top[1][1]:
                return top[0][0]
            return max(d for d, n in top if n == top[0][1])          # tie (current vs comparative): the later date
    return None


def set_news_rows(t):
    """(date, headline) from the stock's SET news lists (fetch_set staging and the Thstock backup), merged."""
    from common import DATA_DIR
    rows = set()
    for f in (DATA_DIR / "staging" / t / "set" / "news" / f"{t}_news_list.json", TH / t / "set" / "news" / f"{t}_news_list.json"):
        if f.is_file():
            try:
                rows |= {(x["datetime"][:10], x.get("headline", "")) for x in json.loads(f.read_text(encoding="utf-8"))}
            except (ValueError, KeyError, TypeError):
                pass
    return sorted(rows)


def set_filing_date(t, per, rows=None):
    """SET publication day of a period's statements: the first 'งบการเงิน ...' headline within 100 days after the
    period end (by date, not by SET's label: SET numbers non-December quarters differently per stock) -> str or None."""
    end = fiscal.period_end(per, t)
    hits = sorted(d for d, h in (rows if rows is not None else set_news_rows(t))
                  if h.startswith("งบการเงิน") and 0 < (_date.fromisoformat(d) - end).days <= 100)
    return hits[0] if hits else None


def read_text(p, n=5000):
    try:
        return Path(p).read_text(encoding="utf-8", errors="replace")[:n]
    except OSError:
        return ""


def pdf_date(p):
    try:
        import pdfplumber
        with pdfplumber.open(p) as pdf:
            cd = (pdf.metadata or {}).get("CreationDate", "")
        m = re.search(r"(\d{4})(\d{2})(\d{2})", cd)
        return f"{m.group(1)}-{m.group(2)}-{m.group(3)}" if m else None
    except Exception:
        return None


def mtime_date(p):
    return datetime.fromtimestamp(Path(p).stat().st_mtime).strftime("%Y-%m-%d")


def lake_periods(t):
    """FS periods already in the lake -> {period: {subtype: existing file stem}} (text twins ignored)."""
    out = {}
    for f in (LAKE / "TH" / t / "filings").glob("*_FS_*"):
        m = re.search(r"_FS_((?:Q[1-4]|FY)-\d{4})_([a-z-]+)(_en)?", f.name)
        if m and not m.group(3) and f.suffix.lower() != ".txt":      # the English edition (_en) is not the period's set
            out.setdefault(m.group(1), {})[m.group(2)] = f.stem
    return out


FS_EXT_PREF = (".xlsx", ".docx", ".xls", ".doc")   # one file per document: new Office format first; .xls/.doc = old SET format


def fs_items(d, date, per, proforma, note, lake_stems=None):
    """lake_stems: the period is already in the lake -> add only missing text twins under the lake's existing names,
    never a second statement set under another date."""
    out = []
    for stem, sub in (("FINANCIAL_STATEMENTS", "statements"), ("NOTES", "notes"), ("AUDITOR_REPORT", "auditor-report")):
        md = d / f"{stem}.md"
        if lake_stems is not None:
            sub_key = ("proforma-" + sub) if proforma else sub
            base = lake_stems.get(sub_key)
            if base and md.is_file():
                out.append(Item(md, "filings", base + ".txt", True, f"text twin for the FS already in the lake ({note})"))
            continue
        files = [f for f in d.iterdir() if f.stem.upper() == stem and f.suffix.lower() in FS_EXT_PREF]
        if not files:
            continue
        f = min(files, key=lambda x: FS_EXT_PREF.index(x.suffix.lower()))
        base = naming.make_name(date, "FS", per, ("proforma-" + sub) if proforma else sub)
        out.append(Item(f, "filings", base + f.suffix.lower(), True, note))
        if md.is_file():
            out.append(Item(md, "filings", base + ".txt", True, "text twin (page-marked md)"))
    return out


def _with_event(items, event_date):
    for it in items:
        it.event_date = event_date
    return items


def ir_slug(title):
    """'Q1_2015_Opportunity_Day_v2_4June15_1433412903.49225' -> 'Q1_2015_Opportunity_Day_4June15' (no epoch / final / vN)."""
    s = re.sub(r"_\d{10}(\.\d+)?$", "", title)
    s = re.sub(r"(?i)(?<=[-_ ])(final\d*|website|v\d+)(?=[-_ ]|$)", "", s)
    s = re.sub(r"[-_ ]{2,}", "_", s).strip("-_ ")
    return s[:70] or "deck"


JUMP_PUB = re.compile(r"(?:เผยแพร่เมื่อวันที่|[Pp]ublished\s+on)\s*(\d{1,2})/(\d{1,2})/(\d{4})")
JUMP_DOC = re.compile(r"JUMP(?:\+|%2B|-)?_?Plan|Progress_Update", re.I)


def jump_item(pdf):
    """One JUMP+ PDF from SET staging -> Item (transcripts) or the reason it cannot be named (str)."""
    md = pdf.with_suffix(".md")
    text = read_text(md, 6000) if md.is_file() else ""
    m = JUMP_PUB.search(text)
    if not m:
        return "JUMP+ file: no 'published on' date on page 1"
    y = int(m.group(3))
    date = f"{y - 543 if y > 2400 else y:04d}-{int(m.group(2)):02d}-{int(m.group(1)):02d}"
    stem = pdf.stem
    en = bool(re.search(r"_EN$", stem, re.I))
    pq = re.search(r"Progress_Update_Q([1-4])_Year_(\d{4})", stem, re.I)
    pp = re.search(r"Plan_Year_(\d{4})", stem, re.I)
    if pq:
        yr = int(pq.group(2))
        per, sub = f"Q{pq.group(1)}-{yr if yr > 2400 else yr + 543}", "progress"
    elif pp:
        yr = int(pp.group(1))
        per, sub = str(yr if yr > 2400 else yr + 543), "plan"
    else:
        return "JUMP+ file: neither Plan_Year nor Progress_Update in the name"
    it = Item(pdf, "transcripts", naming.make_name(date, "JUMP-plus", per, sub + ("-en" if en else ""), ext=".pdf"),
              True, "JUMP+ " + sub)
    it.refile = True
    return it


def period_end_date(per, t=None):
    return fiscal.period_end(per, t).isoformat()


def r561_dates(root):
    """filing date embedded in iDisc R561_* folder names -> {fiscal_year_be: date}."""
    out = {}
    for d in root.glob("R561_*"):
        m = re.search(r"(\d{2})(\d{2})(20\d{2})\d{4}", d.name)
        if m:
            out[int(m.group(3)) - 1 + 543] = f"{m.group(3)}-{m.group(2)}-{m.group(1)}"
    return out


def plan(t):
    global OV
    OV = overrides()
    items, needs, skipped = [], [], []
    root = TH / t
    st = root / "set"
    if not root.is_dir():
        return items, [("-", str(root), "ticker folder not found in Thstock")], skipped
    # ---------- FS (primary) ----------
    fs_periods, lk, twin_later = set(), lake_periods(t), {}
    for d in sorted((st / "fs").glob("FS_*")) if (st / "fs").is_dir() else []:
        meta = json.loads(read_text(d / "_meta.json", 2000) or "{}")
        m = re.search(r"FIN(\d{2})(\d{2})(\d{4})", meta.get("fid", d.name))
        ov = OV.get(d.name)
        if ov and ov[0].upper() == "SKIP":
            skipped.append(("fs", d.name, "skipped by owner (date_overrides.csv)")); continue
        if not m:
            needs.append(("fs", str(d), "no filing date in id")); continue
        date = f"{m.group(3)}-{m.group(2)}-{m.group(1)}"          # SEC iDisc submission day (FIN id)
        content = period_from_text(read_text(d / "FINANCIAL_STATEMENTS.md"), t)
        expect = period_from_filing(date, t)
        per = (ov[1] if ov and ov[1] else None) or content or expect
        if ov and ov[0]:
            date = ov[0]
        elif not per or (content and expect and content != expect):
            needs.append(("fs", str(d), f"period unclear: content={content} filing-month rule={expect} date={date}")); continue
        if not per:
            needs.append(("fs", str(d), "no period")); continue
        # file name date = period end read from the statement header (lake standard, owner 2026-11-26);
        # the filing day goes to manifest event_date (data/file_facts.json)
        filed = set_filing_date(t, per) or date
        if not (ov and ov[0]):
            hdr = fs_header_end(read_text(d / "AUDITOR_REPORT.md", 20000), read_text(d / "FINANCIAL_STATEMENTS.md", 4000), t)
            if hdr is None:
                needs.append(("fs", str(d), f"statement header date unreadable (period {per}): ask the owner")); continue
            if fiscal.period_from_date(hdr.month, hdr.year, t) != per:
                needs.append(("fs", str(d), f"header date {hdr} does not match period {per}")); continue
            date = hdr.isoformat()
        fs_periods.add(per)
        proforma = "pro forma" in read_text(d / "FINANCIAL_STATEMENTS.md", 3000).lower()
        if per in lk and not proforma:
            twin_later[per] = (d, date, filed)   # the lake already has this period: prefer the fs2/fs3 twin (same file)
            continue
        items.extend(_with_event(fs_items(d, date, per, proforma, f"fs {d.name}", lk.get(per)), filed))
    # ---------- FS2 / FS3 (only if period missing) ----------
    for sub in ("fs2", "fs3"):
        for d in sorted((st / sub).glob("FS*_Year*")) if (st / sub).is_dir() else []:
            m = re.search(r"Year(\d{4})_(Q[1-4]|Annual)", d.name)
            if not m:
                continue
            # SET labels: annual by the year the fiscal year ENDS; quarters per stock (set_quarter_label in
            # fiscal_year_end.csv: TMW start year, BTSGIF / TFFIF end year). The header-date check below stays the proof.
            per = (fiscal.set_annual_to_token(m.group(1), t) if m.group(2) == "Annual"
                   else fiscal.set_quarter_to_token(m.group(2), m.group(1), t))
            if per in twin_later and (d / "FINANCIAL_STATEMENTS.md").is_file():
                twin_later.pop(per)
                items.extend(fs_items(d, None, per, False, f"{sub} {d.name}", lk.get(per)))
                continue
            if per in fs_periods:
                skipped.append((sub, d.name, f"period {per} already covered")); continue
            hdr = fs_header_end(read_text(d / "AUDITOR_REPORT.md", 20000), read_text(d / "FINANCIAL_STATEMENTS.md", 4000), t)
            if hdr is None:
                needs.append((sub, str(d), f"statement header date unreadable (period {per}): ask the owner")); continue
            if hdr.isoformat() != period_end_date(per, t):
                needs.append((sub, str(d), f"header date {hdr} does not match period {per}")); continue
            fs_periods.add(per)
            items.extend(_with_event(fs_items(d, period_end_date(per, t), per, False, f"{sub} {d.name}", lk.get(per)),
                                     set_filing_date(t, per)))
    for per, (d, date, filed) in twin_later.items():    # no fs2/fs3 twin: the fs/ text is the twin
        items.extend(_with_event(fs_items(d, date, per, False, f"fs {d.name}", lk.get(per)), filed))
    # ---------- MD&A ----------
    for pdf in sorted((st / "mda").glob("MDA_Year*.pdf")) if (st / "mda").is_dir() else []:
        m = re.match(r"MDA_Year(\d{4})_Q([1-4])", pdf.name)
        meta = json.loads(read_text(str(pdf) + ".meta.json", 3000) or "{}")
        date = meta.get("date")
        if not m or not date:
            needs.append(("mda", str(pdf), "no date/period")); continue
        per = f"FY-{m.group(1)}" if m.group(2) == "4" else f"Q{m.group(2)}-{m.group(1)}"
        if fiscal.fy_end_month(t) != 12:         # non-December year: SET's MD&A labels do not follow the fiscal year
            per = period_from_headline(meta.get("headline"), t) or period_from_text(read_text(pdf.with_suffix(".md"), 3000), t)
            if not per:
                needs.append(("mda", str(pdf), "no period in headline/text (non-December fiscal year)")); continue
        base = naming.make_name(date, "MDA", per, slug="en" if pdf.stem.lower().endswith("_en") else None)
        items.append(Item(pdf, "filings", base + ".pdf", True, "mda"))
        md = pdf.with_suffix(".md")
        if md.is_file():
            items.append(Item(md, "filings", base + ".txt", True, "text twin (page-marked md)", twin_of=items[-1]))
    # ---------- Annual reports (56-1 / One Report / ESG = one class -> TYPE One-Report) ----------
    ar = st / "annual-report"
    sel = json.loads(read_text(ar / "_selection.json", 20000) or "{}").get("documents", []) if ar.is_dir() else []
    one_fy = {d["fy_be"] for d in sel if d.get("kind") == "one_report"}
    r561 = r561_dates(root)
    try:
        fdates = json.loads(read_text(ar / "_filing_dates.json", 20000) or "{}") if ar.is_dir() else {}
    except ValueError:
        fdates = {}
    lake_ar = {}   # fiscal year -> filing date already used in the lake (One Report, not ESG): keep one date per year
    for f in sorted((LAKE / "TH" / t / "filings").glob("*_One-Report_*")) if (LAKE / "TH" / t / "filings").is_dir() else []:
        mm = re.match(r"(\d{4}-\d{2}-\d{2})_One-Report_(25\d\d)(?:_(?:en|structure|structure-en))?\.", f.name)
        if mm:
            lake_ar.setdefault(int(mm.group(2)), mm.group(1))
    for doc in sel:
        md = ar / doc["file"]
        pdfs = [p for p in ar.iterdir() if p.stem == md.stem and p.suffix.lower() == ".pdf"]
        if not pdfs:
            needs.append(("annual-report", str(md), "no pdf found")); continue
        ov = OV.get(pdfs[0].name)
        if ov and ov[0].upper() == "SKIP":
            skipped.append(("annual-report", pdfs[0].name, "skipped by owner (date_overrides.csv)")); continue
        esg, en, kind = doc.get("kind") == "esg", doc.get("lang") == "en", doc.get("kind")
        part = None
        # old 56-1 filings (fetch_set v3): ONE_REPORT_<T>T_Y2558[_n].PDF = one fiscal year split into parts; the year in the
        # file name is the fiscal year (selection.json guesses it from the text and is wrong for these)
        mo = re.match(r"(?:E_)?ONE_REPORT_[A-Z0-9]+?[TE]_Y(25\d\d)(?:_(\d+))?$", md.stem)
        if kind == "one_report" and mo:
            doc = dict(doc, fy_be=int(mo.group(1)))
            part = f"part{mo.group(2)}" if mo.group(2) else None
            if not part and any(p.stem.startswith(md.stem + "_") for p in ar.iterdir() if p.suffix.lower() == ".pdf"):
                part = "part1"
        if kind not in ("one_report", "esg", "structure"):
            needs.append(("annual-report", str(pdfs[0]), f"document kind '{kind}' is not a One Report/ESG/structure; decide")); continue
        if esg and doc["fy_be"] in one_fy and not (ov and ov[0]):
            skipped.append(("annual-report", pdfs[0].name, "ESG ignored: a One Report exists for the same year (owner rule)")); continue
        if ov and ov[0]:
            date, why = ov[0], "date from overrides"
        elif not esg and int(doc["fy_be"]) in lake_ar:
            date, why = lake_ar[int(doc["fy_be"])], "date = filing date the lake already uses for this year"
        elif fdates.get("esg" if esg else "one_report", {}).get(str(doc["fy_be"])):
            date, why = fdates["esg" if esg else "one_report"][str(doc["fy_be"])], "date = SET receiveDate (_filing_dates.json)"
        elif not esg and doc["fy_be"] in r561:
            date, why = r561[doc["fy_be"]], "date from the iDisc R561 folder name"
        else:
            date, why = f"{int(doc['fy_be']) - 543}-12-31", "date = fiscal year end (owner default rule)"
        if kind == "structure":  # company-structure part of the 56-1 One Report family (owner rule 2026-11-14)
            sub = "structure-en" if en else "structure"
        else:
            sub = ("esg-en" if en else "esg") if esg else ("en" if en else None)
        base = naming.make_name(date, "One-Report", (ov[1] if ov and ov[1] else str(doc["fy_be"])), sub, slug=part)
        items.append(Item(pdfs[0], "filings", base + ".pdf", not esg, "annual report family; " + why))
        if md.is_file():
            items.append(Item(md, "filings", base + ".txt", True, "text twin", twin_of=items[-1]))
    # ---------- Oppday slides + transcripts ----------
    tdates = {}
    # transcripts already in the lake under the pre-2026-11-18 name (<date>_Oppday_<per>.md) keep that name, so a
    # re-fetched caption file lands as EXISTS on it instead of a second copy under the new _transcript name
    tdir = LAKE / "TH" / t / "transcripts"
    old_t = {}
    for f in sorted(tdir.glob("*_Oppday_Q[1-4]-25??.md")) if tdir.is_dir() else []:
        old_t.setdefault(f.name[len("YYYY-MM-DD_Oppday_"):-len(".md")], f.name)
    for f in sorted((st / "oppday_t").glob("oppday_*")) if (st / "oppday_t").is_dir() else []:
        if f.suffix.lower() == ".json":
            continue  # raw subtitle JSON; the .md beside it is the transcript (was wrongly mapped to .md)
        m = re.match(r"oppday_(\d{4})_Q(\d)_(\d{4}-\d{2}-\d{2})_", f.name)
        if m:
            per = f"Q{m.group(2)}-{int(m.group(1)) + 543}"
            tdates[per] = m.group(3)
            name = old_t.get(per) or naming.make_name(m.group(3), "Oppday", per, "transcript", ext=".md")
            items.append(Item(f, "transcripts", name, True, "oppday YouTube transcript"))
        else:
            needs.append(("oppday_t", str(f), "name not understood"))
    # staging may no longer hold the transcripts (cleaned after the lake copy): reuse the date the lake already has
    # for that period (transcript first, then the slides PDF) so slides/twins never get a second, different date.
    ldates = {}
    for kind_re in (r"_Oppday_(Q\d-\d{4})(?:_transcript)?\.md$", r"_Oppday_(Q\d-\d{4})_slides\.pdf$"):
        for f in sorted((LAKE / "TH" / t / "transcripts").glob("*_Oppday_*")) if (LAKE / "TH" / t / "transcripts").is_dir() else []:
            mm = re.search(kind_re, f.name)
            if mm and re.match(r"\d{4}-\d{2}-\d{2}_", f.name):
                ldates.setdefault(mm.group(1), f.name[:10])
    # SET event dates written by fetch_set (oppday/events.json: id -> {date}): the slides take the EVENT date,
    # even when the deck is uploaded the day before and the transcript is not fetched yet.
    try:
        evd = {k: v.get("date") for k, v in json.loads((st / "oppday" / "events.json").read_text(encoding="utf-8")).items()}
    except (OSError, ValueError):
        evd = {}
    for pdf in sorted((st / "oppday").glob("oppday_*.pdf")) if (st / "oppday").is_dir() else []:
        m = re.match(r"oppday_(\d{4})_Q(\d)_(\d+)?", pdf.name)
        if not m:
            needs.append(("oppday", str(pdf), "name not understood")); continue
        per = f"Q{m.group(2)}-{int(m.group(1)) + 543}"
        date = evd.get(m.group(3) or "") or tdates.get(per) or ldates.get(per) or pdf_date(pdf)
        if not date:
            needs.append(("oppday", str(pdf), "no date")); continue
        sub = "slides-en" if pdf.stem.endswith("_en") else "slides"
        old_s = sorted(tdir.glob(f"*_Oppday_{per}_{sub}.pdf")) if tdir.is_dir() else []
        # a deck already in the lake keeps its name (older ones carry the PDF date); new decks get the event date
        base = old_s[0].name[:-len(".pdf")] if old_s else naming.make_name(date, "Oppday", per, sub)
        items.append(Item(pdf, "transcripts", base + ".pdf", True,
                          "oppday slides" + ("" if (evd.get(m.group(3) or "") or per in tdates or per in ldates)
                                             else "; date approx. from PDF metadata")))
        if pdf.with_suffix(".md").is_file():
            items.append(Item(pdf.with_suffix(".md"), "transcripts", base + ".txt", True, "text twin", twin_of=items[-1]))
    # ---------- IR presentations (company IR site: analyst meetings, roadshows, corporate days, Opp Day decks) ----------
    ird = st / "ir_presentations"
    for pdf in sorted(ird.glob("*")) if ird.is_dir() else []:
        if not (pdf.is_file() and pdf.suffix.lower() == ".pdf"):
            continue
        m = re.match(r"(\d{4}-\d{2}-\d{2})_(.+)$", pdf.stem)
        if not m:
            needs.append(("ir_presentations", str(pdf), "no date in file name")); continue
        base = naming.make_name(m.group(1), "IR", slug=ir_slug(m.group(2)))
        items.append(Item(pdf, "transcripts", base + ".pdf", True, "IR deck (company IR site)"))
        for twin in (ird / "_pack" / f"{pdf.stem}.pages.txt", pdf.with_name(pdf.stem + ".pages.txt")):
            if twin.is_file():
                items.append(Item(twin, "transcripts", base + ".txt", True, "text twin (page-marked)", twin_of=items[-1]))
                break
    # ---------- JUMP+ ----------
    # named like Oppday: <publish date>_JUMP-plus_<period>_<plan|progress>[-en]; the date is the "published on" line
    # of page 1 (the SET page and the file name carry none), the period the plan's first year or the progress quarter
    for pdf in sorted((st / "jump-plus").glob("*.pdf")) if (st / "jump-plus").is_dir() else []:
        it = jump_item(pdf)
        if isinstance(it, str):
            needs.append(("jump-plus", str(pdf), it))
            continue
        items.append(it)
        if pdf.with_suffix(".md").is_file():
            items.append(Item(pdf.with_suffix(".md"), "transcripts", it.name[:-len(".pdf")] + ".txt", True,
                              "text twin", twin_of=it))
            items[-1].refile = True
    # ---------- Broker papers ----------
    paper_files = []
    for pap in (root / "paper", st / "paper", st / "paper" / "ASP"):   # set\paper holds extra copies; sha dedup drops repeats
        paper_files += [(pap, f) for f in sorted(pap.glob("*")) if pap.is_dir() and f.is_file() and f.suffix.lower() == ".pdf"]
    for pap, f in paper_files:
        if JUMP_DOC.search(f.stem):
            continue                       # company JUMP+ plan / progress copy, not a broker paper (see jump_item)
        date, code, rest = None, "UNK", f.stem
        m = re.match(r"(20\d{6})_([A-Za-z]+)_(.*)", f.stem)
        m2 = re.match(r"([A-Z]+)_[A-Z]+_(20\d{6})_(.*)", f.stem)
        m3 = re.match(r"(\d{6})_(.*)", f.stem)
        m0 = re.match(r"(20\d{6})(?=[A-Za-z])(.*)", f.stem)
        if m:
            date, code, rest = f"{m.group(1)[:4]}-{m.group(1)[4:6]}-{m.group(1)[6:]}", m.group(2), m.group(3)
        elif m2:
            date, code, rest = f"{m2.group(2)[:4]}-{m2.group(2)[4:6]}-{m2.group(2)[6:]}", m2.group(1), m2.group(3)
        elif m0:
            date, rest = f"{m0.group(1)[:4]}-{m0.group(1)[4:6]}-{m0.group(1)[6:]}", m0.group(2)
        elif m3:
            yy = m3.group(1)
            date, rest = f"20{yy[:2]}-{yy[2:4]}-{yy[4:]}", m3.group(2)
        approx = ""
        md = re.match(r"(20\d{6})-(.*)", f.stem)                   # 20260511-RJH-by-ASPS-EN
        if not date and md:
            date, rest = f"{md.group(1)[:4]}-{md.group(1)[4:6]}-{md.group(1)[6:]}", md.group(2)
        by = re.search(r"(?:^|[-_ ])by[-_ ]([A-Z]{2,10})(?:[-_ ]|$)", f.stem)
        if code == "UNK" and by:
            code = by.group(1).upper()
        if not date:
            date, approx = mtime_date(f), "; date approx. (file date)"
            mm = re.match(r"([A-Z]+)_(.*)", f.stem)
            if mm:                                   # KS_RJH_316009 -> KS + RJH_316009 (no BROKER_KS_KS_...)
                code, rest = mm.group(1), mm.group(2)
        if not naming._SLUG.sub("-", rest).strip("-"):   # Thai-only file name: keep it findable by a short stable id
            import hashlib
            rest = "th-" + hashlib.md5(f.stem.encode("utf-8")).hexdigest()[:8]
        base = naming.make_name(date, "BROKER", slug=f"{code}_{rest}"[:60])
        items.append(Item(f, "references", base + ".pdf", False, "broker paper" + approx))
        card = pap / "_pack" / (f.stem + ".card.md")
        if card.is_file():
            items.append(Item(card, "references", base + ".card.md", False, "paper summary card", twin_of=items[-1]))
    # ---------- ThaiVI + factsheets ----------
    tv = root / "fetch_thaivi" / "combined_thaivi_100P.txt"
    if tv.is_file() and any((LAKE / "TH" / t / "references").glob("*_THAIVI_*")):
        skipped.append(("fetch_thaivi", tv.name, "lake already has a ThaiVI digest set (newer fetch_thaivi run)"))
    elif tv.is_file():
        items.append(Item(tv, "references", naming.make_name(mtime_date(tv), "THAIVI", slug="digest", ext=".txt"), False,
                          "ThaiVI combined digest (date = file date); the 100 page files are not migrated"))
    # Thstock layout set/factsheet/; fetch_set staging writes md/factsheets/ (was missed: TRT 2026-12-02 had none)
    fsds = [d for d in (st / "factsheet", root / "md" / "factsheets") if d.is_dir()]
    for f in sorted(f for d in fsds for f in d.glob("*")):
        n = f.name.lower()
        if n.startswith("factsheet_jitta"):
            slug = "jitta" + ("-data" if f.suffix == ".json" else "")
        elif n.startswith("factsheet_set"):
            slug = "set" + ("-data" if f.suffix == ".json" else "")
        elif n.startswith("jitta-10y") and f.suffix == ".md":
            slug = "jitta-10y"
        elif n.startswith("jitta-10y"):
            skipped.append(("factsheet", f.name, "same content as the .md")); continue
        else:
            continue
        items.append(Item(f, "references", naming.make_name(mtime_date(f), "FACTSHEET", slug=slug, ext=f.suffix.lower()), False,
                          "factsheet (date = file date)"))
    # ---------- everything else ----------
    for name, why in (("md", "derived output of fetch_set (regenerate later)"), ("set/ifa", "independent financial adviser report; not migrated"),
                      ("root MDA/oppday/mda/oppday folders", "older duplicates of set/mda and set/oppday"), ("report", "ThaiVI html; digest used instead"), ("set/news", "re-fetch with set_news.py --symbol"),
                      ("set/notebooklm", "links file"), ("set/tmp", "temp"), ("set/filing", "see needs/none"),
                      ("fetch_thaivi", "100 page files (only the combined digest is migrated)")):
        skipped.append((name, "", why))
    return items, needs, skipped


def sha_and_len(p):
    """sha256 plus the number of bytes actually readable (a truncated Drive file reads fewer than its reported size)."""
    import hashlib
    h, n = hashlib.sha256(), 0
    try:
        with Path(p).open("rb") as f:
            for b in iter(lambda: f.read(1 << 20), b""):
                h.update(b); n += len(b)
    except OSError:          # WSL reads of a Drive file that is not fully synced raise Errno 61 instead of returning short
        return "", -1        # nread != size -> status TRUNCATED, the file is skipped, the rest continues
    return h.hexdigest(), n


def _registered_here(sha, t):
    """Registry says this content was copied before AND that lake file still exists. A registry row whose file is
    gone (lake folder deleted for a fresh start, TRT 2026-12-02) must not block the copy: 133 filings were skipped."""
    return registry.find_live(f"file:{sha}|{t}") is not None


def decide(items, t, strategy):
    lake = LAKE / "TH" / t
    seen, run_sha = set(), {}
    # every file already in the lake, by content (the registry can lag behind manual copies)
    lake_sha = {registry.sha256_of(f) for sub in ("filings", "transcripts", "references") if (lake / sub).is_dir()
                for f in (lake / sub).rglob("*") if f.is_file()}
    # refile items (JUMP+): a copy filed by mistake in references\ as BROKER_UNK does not count as "already there"
    home_sha = {registry.sha256_of(f) for sub in ("filings", "transcripts") if (lake / sub).is_dir()
                for f in (lake / sub).rglob("*") if f.is_file()}
    for it in items:
        dst = lake / it.folder / it.name
        # version if two source items map to the same new name
        v = 1
        while str(dst).lower() in seen:
            v += 1
            stem, ext = Path(it.name).stem, Path(it.name).suffix
            dst = lake / it.folder / f"{stem}_v{v}{ext}"
        seen.add(str(dst).lower())
        it.dst = dst
        it.sha, nread = sha_and_len(it.src)
        pdf = it.src.suffix.lower() == ".pdf"
        size = it.src.stat().st_size
        it.mode = "copy"
        if pdf and strategy == "link" or (pdf and strategy == "auto" and (not it.core or size > BIG)):
            it.mode = "link"
            it.dst = dst.with_name(dst.name + ".link.md")
        parent = it.twin_of
        if parent is not None and getattr(parent, "status", "") in ("DUPLICATE", "TRUNCATED"):
            it.status = "DUPLICATE" if parent.status == "DUPLICATE" else "TRUNCATED"
            it.note += f"; parent {parent.status.lower()} ({parent.dst.name})"
        elif nread != it.src.stat().st_size:
            it.status = "TRUNCATED"
        elif it.dst.exists():
            it.status = "EXISTS_SAME" if (it.mode == "copy" and registry.sha256_of(it.dst) == it.sha) else "EXISTS"
        elif it.mode == "copy" and getattr(it, "refile", False):
            if it.sha in home_sha or it.sha in run_sha:
                it.status = "DUPLICATE"
            else:
                it.status = "NEW"
                run_sha.setdefault(it.sha, it.dst.name)
        elif it.mode == "copy" and (it.sha in lake_sha or _registered_here(it.sha, t)):
            it.status = "DUPLICATE"
        elif it.mode == "copy" and it.sha in run_sha:
            it.status = "DUPLICATE"
            it.note += f"; same content as {run_sha[it.sha]} in this run"
        else:
            it.status = "NEW"
            run_sha.setdefault(it.sha, it.dst.name)
    return items


def pointer(it):
    return "\n".join(["---", "type: pdf-link", f"origin: {it.src}", f"size: {it.src.stat().st_size}", f"sha256: {it.sha}",
                      "storage: PDF stays in the Thstock backup; the text twin is next to this file", "---", ""])


SUMMARY_COLS = ["ticker", "mode", "pdf", "new", "exists", "exists_same", "duplicate", "truncated", "needs",
                "mb_copy", "status", "note"]


def run_one(t, pdf="auto", apply=False, actor="CLI_MANUAL"):
    """Plan (and with apply=True copy) ONE ticker. Writes logs\\plan_<T>.csv. Returns a summary dict (SUMMARY_COLS)."""
    items, needs, skipped = plan(t)
    items = decide(items, t, pdf)
    LOG_DIR.mkdir(parents=True, exist_ok=True)
    with (LOG_DIR / f"plan_{t}.csv").open("w", encoding="utf-8", newline="") as f:
        w = csv.writer(f)
        w.writerow(["status", "mode", "folder", "new_name", "origin", "size", "note"])
        for it in items:
            w.writerow([it.status, it.mode, it.folder, it.dst.name, it.src, it.src.stat().st_size, it.note])
        for n in needs:
            w.writerow(["NEEDS", "", n[0], "", n[1], "", n[2]])
    from collections import Counter
    c = Counter((it.status, it.mode) for it in items)
    mb = lambda n: round(n / 1048576, 1)
    cp = sum(it.src.stat().st_size for it in items if it.status == "NEW" and it.mode == "copy")
    lk = sum(it.src.stat().st_size for it in items if it.status == "NEW" and it.mode == "link")
    print(f"=== {t} ({'APPLY' if apply else 'DRY RUN'}, pdf={pdf}) items={len(items)}")
    print("status/mode:", dict(c))
    print(f"to copy: {mb(cp)} MB | kept in Thstock via pointer: {mb(lk)} MB | needs_decision: {len(needs)}")
    by = Counter((it.folder, it.status) for it in items)
    print("by folder:", dict(by))
    for it in items:
        print(f"{it.status:12} {it.mode:4} {it.folder:11} {it.dst.name}")
    for n in needs:
        print(f"NEEDS        {n[0]:13} {Path(n[1]).name}  | {n[2]}")
    for s in skipped:
        print(f"SKIPPED      {s[0]:13} {s[1]}  | {s[2]}")
    st = Counter(it.status for it in items)
    summary = {"ticker": t, "mode": "apply" if apply else "dry-run", "pdf": pdf, "new": st["NEW"],
               "exists": st["EXISTS"], "exists_same": st["EXISTS_SAME"], "duplicate": st["DUPLICATE"],
               "truncated": st["TRUNCATED"], "needs": len(needs), "mb_copy": mb(cp + lk), "status": "planned", "note": ""}
    if not items and needs and needs[0][0] == "-":
        summary.update(status="ERROR", note=needs[0][2])
    if not apply:
        print(f"\nplan written to {LOG_DIR / ('plan_' + t + '.csv')}  (nothing copied)")
        return summary
    MIG.mkdir(parents=True, exist_ok=True)
    mp = MIG / "mapping_thstock.csv"
    new = not mp.exists()
    with Receipt("migrate_thstock", t, actor=actor) as r, mp.open("a", newline="", encoding="utf-8") as mf:
        w = csv.writer(mf)
        if new:
            w.writerow(["ticker", "old_path", "new_path", "action", "sha256_src", "sha256_dst", "status"])
        for it in items:
            r.fetched()
            if it.status == "TRUNCATED":
                r.fail(f"source truncated, not copied: {it.src.name}")
                w.writerow([t, it.src, it.dst, "TRUNCATED", it.sha, "", "source truncated in Thstock"]); continue
            if it.status != "NEW":
                r.duplicate(); w.writerow([t, it.src, it.dst, it.status, it.sha, "", "skipped"]); continue
            try:
                it.dst.parent.mkdir(parents=True, exist_ok=True)
                if it.mode == "link":
                    it.dst.write_text(pointer(it), encoding="utf-8")
                    ok = r.verify_file(it.dst)
                    hd = ""
                else:
                    shutil.copy2(it.src, it.dst)
                    hd = registry.sha256_of(it.dst)
                    ok = r.verify_true(hd == it.sha, f"hash mismatch {it.dst.name}")
                w.writerow([t, it.src, it.dst, "LINK" if it.mode == "link" else "COPY", it.sha, hd, "ok" if ok else "ERROR"])
                if ok:
                    r.new()
            except Exception as e:
                r.fail(f"{it.src.name}: {e}")
        if needs:
            nf = MIG / "needs_decision_thstock.csv"
            nnew = not nf.exists()
            with nf.open("a", newline="", encoding="utf-8") as h:
                ww = csv.writer(h)
                if nnew:
                    ww.writerow(["ticker", "source_group", "path", "why"])
                ww.writerows([[t, *n] for n in needs])
    ev = {f"{it.folder}/{it.dst.name}": {"event_date": it.event_date} for it in items
          if getattr(it, "event_date", None) and it.status == "NEW" and it.dst.exists()}
    if ev:
        rebuild_index.record_facts(t, ev)
    rebuild_index.build([t])
    summary.update(status=r.status, new=r.n["new"])
    return summary


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("ticker", help="one ticker or several separated by ',' (e.g. TASCO,PHG)")
    ap.add_argument("--apply", action="store_true")
    ap.add_argument("--pdf", choices=["auto", "copy", "link"], default="auto")
    ap.add_argument("--actor", default="CLI_MANUAL")
    a = ap.parse_args()
    tickers = [x.strip().upper() for x in a.ticker.replace(" ", ",").split(",") if x.strip()]
    out_dir = LOG_DIR / "migrate_runs"
    out_dir.mkdir(parents=True, exist_ok=True)
    summary_csv = out_dir / f"summary_{datetime.now():%Y%m%d_%H%M%S}.csv"
    with summary_csv.open("w", encoding="utf-8", newline="") as h:
        csv.writer(h).writerow(SUMMARY_COLS)
    print(f"summary file: {summary_csv}")
    for i, t in enumerate(tickers, 1):
        print(f"\n### [{i}/{len(tickers)}] {t}", flush=True)
        try:
            row = run_one(t, a.pdf, a.apply, a.actor)
        except Exception as e:          # one bad ticker never stops the rest
            print(f"ERROR {t}: {type(e).__name__}: {e}")
            row = dict.fromkeys(SUMMARY_COLS, "")
            row.update(ticker=t, mode="apply" if a.apply else "dry-run", pdf=a.pdf, status="ERROR", note=f"{type(e).__name__}: {e}"[:200])
        with summary_csv.open("a", encoding="utf-8", newline="") as h:
            csv.writer(h).writerow([row.get(k, "") for k in SUMMARY_COLS])
        sys.stdout.flush()
    print(f"\n### DONE {len(tickers)} ticker(s)")


if __name__ == "__main__":
    main()
