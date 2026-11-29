r"""CIPA digital-camera statistics -> <lake>/TH/TMW/references/leading-indices/cipa/ (owner 2026-11-26, TMW thesis).

python -X utf8 cipa.py            # DRY RUN: planned renames, parse checks, preview of .txt / csv in the scratch folder
python -X utf8 cipa.py --apply    # rename to make_name() names, write missing .txt twins, rebuild cipa_monthly.csv
python -X utf8 cipa.py --fetch --apply   # first download the newest GRAPH + month table if the lake lacks that month

--fetch (owner 27 Nov 2569): reads INDEX_URL, takes the "GRAPH" link (dw-YYYYMM_e.pdf) and the newest month table
(d-YYYYMM_e.pdf), and downloads each one only when the lake has no file for that month (lake name or CIPA name).
Polite: one page + at most 2 pdfs, honest User-Agent, DELAY seconds between requests, never overwrites.

Files CIPA publishes (English editions) and their lake names:
  d-YYYYMM_e.pdf   production / shipment tables of one month  -> <month end>_CIPA_dsc.pdf
  dw-YYYYMM_e.pdf  monthly worldwide shipment charts (3 years) -> <month end>_CIPA_dsc-chart.pdf
  list_e.pdf       member companies, "As of <day>"            -> <as-of day>_CIPA_members.pdf
The date is read from the PDF text (title month / "As of"). A date that cannot be read -> the file is left as is
and listed (no guessing). Renames never overwrite; old -> new goes to etc\_migration\cipa_renames.csv.
Text in these PDFs is laid out cell by cell, so plain extraction is unreadable: the tables are read with
pymupdf find_tables() and checked (totals = sum of parts, chart month = table month) before anything is written.
.txt twins are written only when missing. cipa_monthly.csv is DERIVED: rebuilt from every PDF in the folder each run
(for one key the newest report wins, the table beats the chart).
"""
import argparse, calendar, csv, re, sys
from datetime import date, datetime
from pathlib import Path
import pymupdf
import naming
from common import MIGRATION_DIR, SECTORS_DIR, LAKE, audit

FOLDER = LAKE / "TH" / "TMW" / "references" / "leading-indices" / "cipa"
INDEX_URL = "https://www.cipa.jp/e/stats/dc.html"
UA = "MyData-research-bot/1.0 (personal stock research; polite, rate-limited)"
DELAY = 1.5                   # seconds between two requests
CSV_NAME = "cipa_monthly.csv"
MONTHS = {m: i for i, m in enumerate(calendar.month_name) if m}
ABBR = {m[:3]: i for m, i in MONTHS.items()}
FLOWS4 = ["production", "shipment_world", "shipment_japan", "shipment_ex_japan"]
FLOWS5 = ["shipment_china", "shipment_asia_ex_jp_cn", "shipment_europe", "shipment_americas", "shipment_other"]
# data rows of the d- tables, top to bottom; each product = a units row then a 1,000-yen row; 'ilc' repeats on top of the
# sensor-size block and is dropped there (checked equal)
PRODUCTS = ["dsc_total", "builtin_lens", "ilc", "ilc_slr", "ilc_mirrorless", "ilc", "ilc_35mm_plus", "ilc_under_35mm"]
CHART = {"Quantity of Total Shipment of DSC": "dsc_total", "Quantity of Total Shipment of Built-in Lens DSC": "builtin_lens",
         "Quantity of Total Shipment of Interchangeable Lens DSC": "ilc"}
COLS = ["month", "product", "flow", "measure", "span", "value", "pct_vs_prev_month", "pct_vs_year_ago", "report", "source_file"]
NOTE_DSC = ("pct columns are CIPA index numbers (119.0 = 19% above). month rows: vs previous month / vs same month a year "
            "ago; ytd rows: vs same period a year ago. value_kjpy = 1,000 yen. Figures = CIPA member companies only, "
            "including their overseas production.")


def num(s):
    s = (s or "").strip().replace(",", "").rstrip("%")
    return "" if s in ("", "-") else s


def month_end(y, m):
    return date(y, m, calendar.monthrange(y, m)[1])


class Bad(Exception):
    """Layout or numbers not as expected: the file is skipped and listed for the owner."""


def read_dsc(pdf):
    """d-YYYYMM_e.pdf -> (report month end, rows, notes)."""
    page = pymupdf.open(pdf)[0]
    text = page.get_text()
    m = re.search(r"(" + "|".join(MONTHS) + r"), January-\w+, in (\d{4})", text)
    if not m:
        raise Bad("title month not found")
    end = month_end(int(m.group(2)), MONTHS[m.group(1)])
    groups = {4: [], 5: []}
    for t in page.find_tables().tables:
        for r in t.extract():
            cells = [c for c in r[1:] if c is not None]
            vals = [c for c in cells if re.fullmatch(r"-|[\d,]+(\.\d+)?", (c or "").strip())]
            if len(vals) in (20, 25) and len(vals) >= len(cells) - 2:
                groups[len(vals) // 5].append(vals)
    rows = []
    for n, flows in ((4, FLOWS4), (5, FLOWS5)):
        data = groups[n]
        if len(data) != 2 * len(PRODUCTS):
            raise Bad(f"{len(data)} data rows in the {n}-region block, expected {2 * len(PRODUCTS)}")
        if data[4:6] != data[10:12]:
            raise Bad(f"{n}-region block: ILC row of the sensor table differs from the type table")
        for i, prod in enumerate(PRODUCTS):
            if i == 5:
                continue
            for k, measure in enumerate(("units", "value_kjpy")):
                v = data[2 * i + k]
                for j, flow in enumerate(flows):
                    mon, mom, yoy, ytd, ytd_yoy = (num(x) for x in v[5 * j:5 * j + 5])
                    base = dict(product=prod, flow=flow, measure=measure, report=end.strftime("%Y-%m"))
                    rows.append({**base, "month": end.strftime("%Y-%m"), "span": "month", "value": mon,
                                 "pct_vs_prev_month": mom, "pct_vs_year_ago": yoy})
                    rows.append({**base, "month": end.strftime("%Y-%m"), "span": "ytd", "value": ytd,
                                 "pct_vs_prev_month": "", "pct_vs_year_ago": ytd_yoy})
    check_sums(rows, pdf.name)
    notes = [l.strip() for l in text.splitlines() if l.strip().startswith(("Figures by", "Comparison over", "From "))]
    return end, rows, notes


def check_sums(rows, name):
    idx = {(r["product"], r["flow"], r["measure"], r["span"]): r["value"] for r in rows}
    fl = {r["flow"] for r in rows}
    for flow in fl:
        for meas in ("units", "value_kjpy"):
            for span in ("month", "ytd"):
                g = lambda p: int(idx.get((p, flow, meas, span)) or 0)
                for whole, parts in (("dsc_total", ("builtin_lens", "ilc")), ("ilc", ("ilc_slr", "ilc_mirrorless")),
                                     ("ilc", ("ilc_35mm_plus", "ilc_under_35mm"))):
                    if abs(g(whole) - sum(g(p) for p in parts)) > 2:
                        raise Bad(f"{name}: {whole} != {'+'.join(parts)} ({flow} {meas} {span})")
    for meas in ("units", "value_kjpy"):
        for span in ("month", "ytd"):
            g = lambda f: int(idx.get(("dsc_total", f, meas, span)) or 0)
            if abs(g("shipment_world") - g("shipment_japan") - g("shipment_ex_japan")) > 2:
                raise Bad(f"{name}: world != Japan + except Japan ({meas} {span})")
            if abs(g("shipment_ex_japan") - sum(g(f) for f in FLOWS5)) > 2:
                raise Bad(f"{name}: except Japan != sum of the 5 regions ({meas} {span})")


def read_chart(pdf):
    """dw-YYYYMM_e.pdf -> (report month end, rows): worldwide shipment units per month, three calendar years."""
    doc, rows, last = pymupdf.open(pdf), [], None
    for page in doc:
        text = page.get_text()
        prod = next((p for k, p in CHART.items() if re.search(re.escape(k) + r"【", text)), None)
        m = re.search(r"Comparison of [\d, and]+ :Jan\.-(\w{3})\.", text)
        if not prod or not m:
            raise Bad(f"page {page.number + 1}: chart title not recognised")
        tabs = page.find_tables().tables
        if not tabs:
            raise Bad(f"page {page.number + 1}: no table")
        grid = tabs[0].extract()
        head = next((r for r in grid if r and "Jan." in r), None)
        if head is None:
            raise Bad(f"page {page.number + 1}: month header not found")
        cols = [(i, ABBR[c[:3]]) for i, c in enumerate(head) if c and c[:3] in ABBR]
        year = None
        for r in grid[grid.index(head) + 1:]:
            if r[0] and re.fullmatch(r"\d{4}", r[0].strip()):
                year = int(r[0])
                for i, mo in cols:
                    v = num(r[i])
                    if v:
                        rows.append(dict(month=f"{year}-{mo:02d}", product=prod, flow="shipment_world", measure="units",
                                         span="month", value=v, pct_vs_prev_month="", pct_vs_year_ago=""))
            elif year and any(c and c.endswith("%") for c in r):
                for i, mo in cols:
                    for x in rows:
                        if x["month"] == f"{year}-{mo:02d}" and x["product"] == prod and num(r[i]):
                            x["pct_vs_year_ago"] = num(r[i])
        top = max(int(x["month"][:4]) for x in rows if x["product"] == prod)
        last = month_end(top, ABBR[m.group(1)])
    for x in rows:
        x["report"] = last.strftime("%Y-%m")
    return last, rows


def read_members(pdf):
    """list_e.pdf -> (as-of date, text lines)."""
    page = pymupdf.open(pdf)[0]
    text = page.get_text()
    m = re.search(r"As of (" + "|".join(MONTHS) + r") (\d{1,2}), (\d{4})", text)
    if not m:
        raise Bad("'As of' date not found")
    asof = date(int(m.group(3)), MONTHS[m.group(1)], int(m.group(2)))
    tabs = page.find_tables().tables
    heads = [l.strip("■ ") for l in text.splitlines() if l.startswith("■")]
    if len(tabs) != len(heads):
        raise Bad(f"{len(tabs)} tables but {len(heads)} headings")
    out = ["List of Companies Participating in CIPA Statistics (Camera & Imaging Products Association)",
           f"As of {asof:%B} {asof.day}, {asof.year}", ""]
    for h, t in zip(heads, tabs):
        out.append(f"{h}:")
        out += [f"  {r[0]}. {re.sub(r'\s+', ' ', r[1]).strip()}" for r in t.extract()[1:] if r[0]]
        out.append("")
    out += [l.strip() for l in text.splitlines() if l.strip().startswith("*1") or "ceased participation" in l]
    return asof, out


def dsc_txt(end, rows, notes, src):
    out = [f"CIPA - Production and shipment of digital still cameras, {end:%B %Y} and January-{end:%B %Y}",
           "(Camera & Imaging Products Association, Japan; English edition " + src + ")", "", NOTE_DSC, ""]
    out += [f"Note: {n}" for n in notes] + [""]
    for prod in dict.fromkeys(r["product"] for r in rows):
        out.append(f"== {prod}")
        for r in rows:
            if r["product"] == prod:
                unit = "pcs" if r["measure"] == "units" else "1,000 yen"
                pct = (f"vs prev month {r['pct_vs_prev_month'] or '-'}, " if r["span"] == "month" else "") + \
                      f"vs year ago {r['pct_vs_year_ago'] or '-'}"
                label = f"{end:%b %Y}" if r["span"] == "month" else f"Jan-{end:%b %Y}"
                out.append(f"  {r['flow']:<24} {label:<12} {r['value']:>14} {unit:<9} ({pct})")
        out.append("")
    return out


def chart_txt(end, rows, src):
    out = [f"CIPA - Worldwide shipments of digital still cameras by month (units), up to {end:%B %Y}",
           "(Camera & Imaging Products Association, Japan; chart data tables, English edition " + src + ")",
           "pct = vs same month a year ago (CIPA index, 115.6 = 15.6% above).", ""]
    for prod in dict.fromkeys(r["product"] for r in rows):
        out.append(f"== {prod}")
        out += [f"  {r['month']}  {r['value']:>10} pcs  ({r['pct_vs_year_ago'] or '-'})" for r in rows if r["product"] == prod]
        out.append("")
    return out


def plan():
    """[(kind, path, new name or None, date, rows, txt lines)], notes."""
    items, notes = [], []
    for f in sorted(FOLDER.glob("*.pdf")):
        n = f.name
        kind = ("dsc" if re.match(r"(d-\d{6}_e|\d{4}-\d\d-\d\d_CIPA_dsc)\.pdf$", n) else
                "dsc-chart" if re.match(r"(dw-\d{6}_e|\d{4}-\d\d-\d\d_CIPA_dsc-chart)\.pdf$", n) else
                "members" if re.match(r"(list_e|\d{4}-\d\d-\d\d_CIPA_members)\.pdf$", n) else None)
        if not kind:
            notes.append(f"{n}: not a known CIPA file - left as is"); continue
        try:
            if kind == "dsc":
                d, rows, nt = read_dsc(f)
            elif kind == "dsc-chart":
                d, rows = read_chart(f)
            else:
                d, lines = read_members(f); rows = []
        except Bad as e:
            notes.append(f"{n}: {e} - left as is, owner to decide"); continue
        fm = re.match(r"dw?-(\d{4})(\d\d)_e", n)
        if fm and (int(fm.group(1)), int(fm.group(2))) != (d.year, d.month):
            notes.append(f"{n}: file name month differs from the text ({d:%Y-%m}) - left as is"); continue
        new = naming.make_name(d, "CIPA", None, kind, ext=".pdf")
        txt = (dsc_txt(d, rows, nt, n) if kind == "dsc" else chart_txt(d, rows, n) if kind == "dsc-chart" else lines)
        items.append((kind, f, new, d, rows, txt))
    # chart month = table month, where both exist
    tab = {(r["product"], r["month"]): r["value"] for k, *_, rows, _ in items if k == "dsc" for r in rows
           if r["flow"] == "shipment_world" and r["measure"] == "units" and r["span"] == "month"}
    for k, f, *_, rows, _ in items:
        if k == "dsc-chart":
            for r in rows:
                v = tab.get((r["product"], r["month"]))
                if v and v != r["value"]:
                    notes.append(f"{f.name}: {r['product']} {r['month']} chart {r['value']} != table {v}")
    return items, notes


def links(html, base=INDEX_URL):
    """index page -> (graph url or None, newest month-table url or None); month from the CIPA file name"""
    from urllib.parse import urljoin
    hrefs = [urljoin(base, h) for h in re.findall(r'href="([^"]+\.pdf)"', html)]
    graph = sorted((h for h in hrefs if re.search(r"/dw-\d{6}_e\.pdf$", h)), key=lambda h: h[-13:-7])
    table = sorted((h for h in hrefs if re.search(r"/d-\d{6}_e\.pdf$", h)), key=lambda h: h[-13:-7])
    return (graph[-1] if graph else None), (table[-1] if table else None)


def have_month(url, folder=FOLDER):
    """the lake already holds this month's file: CIPA name, or the make_name() name of the same month end"""
    name = url.rsplit("/", 1)[1]
    y, m = int(name.split("-")[1][:4]), int(name.split("-")[1][4:6])
    kind = "dsc-chart" if name.startswith("dw-") else "dsc"
    return (folder / name).exists() or (folder / f"{month_end(y, m):%Y-%m-%d}_CIPA_{kind}.pdf").exists()


def _get(url, timeout=60):
    """GET with certificate checks on; cipa.jp only offers ciphers below OpenSSL's default level 2, so level 1 is allowed
    (seen 27 Nov 2569: SSLV3_ALERT_HANDSHAKE_FAILURE with the default context)"""
    import ssl, urllib.request
    ctx = ssl.create_default_context()
    ctx.set_ciphers("DEFAULT:@SECLEVEL=1")
    with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": UA}), context=ctx, timeout=timeout) as r:
        return r.read()


def fetch(folder=FOLDER):
    """download the newest GRAPH and month table when missing -> list of new files (never overwrites)"""
    import time
    html = _get(INDEX_URL).decode("utf-8", "replace")
    new = []
    for url in links(html):
        if not url or have_month(url, folder):
            continue
        time.sleep(DELAY)
        data = _get(url, timeout=120)
        if not data.startswith(b"%PDF"):
            print("NOTE not a pdf, skipped:", url); continue
        dst = folder / url.rsplit("/", 1)[1]
        if dst.exists():
            continue
        dst.write_bytes(data); new.append(dst); print("fetched", url, "->", dst.name)
    if not new:
        print("fetch: lake already has the newest CIPA month on", INDEX_URL)
    return new


def build_csv(items):
    best = {}
    for kind, f, new, d, rows, _ in items:
        for r in rows:
            key = (r["month"], r["product"], r["flow"], r["measure"], r["span"])
            rank = (r["report"], kind == "dsc")
            if key not in best or rank > best[key][0]:
                best[key] = (rank, {**r, "source_file": new})
    return sorted((v for _, v in best.values()), key=lambda r: (r["month"], r["span"], r["product"], r["flow"], r["measure"]))


def write_csv(path, rows):
    """-> True when written; an unchanged file is left alone (it may be open in Excel)"""
    import io
    buf = io.StringIO(newline="")
    w = csv.DictWriter(buf, COLS); w.writeheader(); w.writerows(rows)
    if path.exists() and path.read_bytes() == buf.getvalue().encode("utf-8"):
        return False
    with path.open("w", newline="", encoding="utf-8") as h:
        h.write(buf.getvalue())
    return True


def main():
    ap = argparse.ArgumentParser(); ap.add_argument("--apply", action="store_true")
    ap.add_argument("--preview", type=Path, help="dry run: write the .txt / csv previews into this folder")
    ap.add_argument("--fetch", action="store_true", help="download the newest GRAPH + month table from CIPA first")
    a = ap.parse_args()
    if a.fetch:
        fetch()
    items, notes = plan()
    for kind, f, new, d, rows, _ in items:
        print(f"{'same  ' if f.name == new else 'rename'} {f.name:<34} -> {new:<32} {kind:<10} {d}  rows {len(rows)}")
    for n in notes:
        print("NOTE", n)
    rows = build_csv(items)
    print(f"{len(items)} files, {sum(f.name != new for _, f, new, *_ in items)} to rename, {len(rows)} csv rows, {len(notes)} notes")
    if not a.apply:
        if a.preview:
            a.preview.mkdir(parents=True, exist_ok=True)
            for _, _, new, _, _, txt in items:
                (a.preview / Path(new).with_suffix(".txt").name).write_text("\n".join(txt) + "\n", encoding="utf-8")
            write_csv(a.preview / CSV_NAME, rows)
            print("preview in", a.preview)
        return
    if any("!=" in n or "owner to decide" in n for n in notes):
        sys.exit("checks failed - nothing written")
    log = MIGRATION_DIR / "cipa_renames.csv"; first = not log.exists()
    done = 0
    with log.open("a", newline="", encoding="utf-8") as h:
        w = csv.writer(h)
        if first:
            w.writerow(["when", "old_path", "new_path"])
        for kind, f, new, d, _, txt in items:
            dst = f.with_name(new)
            if f.name != new:
                if dst.exists():
                    print("SKIP (target exists)", new); continue
                f.rename(dst); done += 1
                w.writerow([datetime.now().isoformat(timespec="seconds"), f, dst])
            t = dst.with_suffix(".txt")
            if not t.exists():
                t.write_text("\n".join(txt) + "\n", encoding="utf-8"); done += 1
    if write_csv(FOLDER / CSV_NAME, rows):
        done += 1
    else:
        print(CSV_NAME, "unchanged - not rewritten")
    audit("sectors/Digital-camera/cipa", "cipa", files=done, status="SUCCESS")
    print("done:", done, "files written or renamed")


if __name__ == "__main__":
    main()
