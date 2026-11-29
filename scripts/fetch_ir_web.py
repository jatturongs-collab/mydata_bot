"""fetch_ir_web: pull the document table (PDF decks) from a company's IR web page(s) into the lake.

    python -X utf8 fetch_ir_web.py TASCO --url https://www.tipcoasphalt.com/presentations-and-webcast/ \
        --url "https://www.tipcoasphalt.com/investor-relations/publications/presentations-and-webcast/?lang=en"
    python -X utf8 fetch_ir_web.py TASCO            # dry run with the URLs saved last time (data/ir_web/sites.json)
    python -X utf8 fetch_ir_web.py TASCO --apply    # copy the NEW rows of the last dry run into the lake

Two steps, like migrate_thstock:
  dry run  reads the pages, downloads every PDF into the staging cache data/ir_web/<T>/cache/ (never the lake),
           hashes it and writes data/ir_web/<T>/plan.csv: NEW / DUP_LAKE (same bytes already in the lake) / DUP_RUN /
           NEEDS_DATE / FAILED. Also writes index.csv (every row: date, TH + EN titles, category, webcast links).
  apply    copies the NEW rows into  <lake>/TH/<T>/transcripts/  as  YYYY-MM-DD_IR_<slug>.pdf  (naming.make_name;
           AGM notices / minutes go to transcripts/ as YYYY-MM-DD_AGM_<BE year>_minutes.pdf, dated by the meeting day
           read from page 1 (OCR for a scan), never PDF metadata),
           plus a page-marked .txt twin, registers the sha in the registry and rebuilds INDEX.csv / MANIFEST.md.

Parsing is generic: every <tr> with a date cell + a PDF link; pages without tables fall back to every PDF link with the
nearest date before it (an icon link without text takes the text just before it as its title). Google Drive
shared-file links (drive.google.com/file/d/<id>/view) count as documents and are fetched with Google's public download
link. Dates: DD/MM/YYYY (Buddhist year > 2400 -> minus 543), YYYY-MM-DD, or "16 Nov 2026"; if a row
has no date the WordPress upload folder (/uploads/YYYY/MM/) is used and marked "date from url".
The same PDF on the Thai and English page (or on two rows) becomes ONE file; all titles stay in index.csv.
Copy-only: never overwrites or deletes in the lake. Polite: honest User-Agent, delay per request, max 8 threads.
"""
import argparse, csv, hashlib, json, re, shutil, sys, time
import urllib.parse
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import date, datetime
from pathlib import Path

import requests
from bs4 import BeautifulSoup

import naming
import registry
from common import DATA_DIR, ticker_dir
from receipt import Receipt

UA = "mydata_bot/1.0 (personal investment research; polite fetcher)"
IR_DIR = DATA_DIR / "ir_web"
SITES = IR_DIR / "sites.json"
DELAY = 0.5           # seconds each worker waits before a request
MONTHS = {m: i for i, m in enumerate(
    ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"], 1)}
TH_MONTHS = {m: i for i, m in enumerate(
    ["ม.ค.", "ก.พ.", "มี.ค.", "เม.ย.", "พ.ค.", "มิ.ย.", "ก.ค.", "ส.ค.", "ก.ย.", "ต.ค.", "พ.ย.", "ธ.ค."], 1)}
_DMY = re.compile(r"\b(\d{1,2})[/.-](\d{1,2})[/.-](\d{4})\b")
_YMD = re.compile(r"\b(\d{4})-(\d{2})-(\d{2})\b")
_DMONY = re.compile(r"\b(\d{1,2})\s+([A-Za-z]{3})[a-z]*\.?,?\s+(\d{4})\b")
_THDATE = re.compile(r"(\d{1,2})\s*(" + "|".join(re.escape(m) for m in TH_MONTHS) + r")\s*(\d{4})")
_UPLOAD = re.compile(r"/uploads/(\d{4})/(\d{2})/")
PLAN_COLS = ["status", "date", "date_src", "folder", "new_name", "url", "title_en", "title_th", "category", "sha256", "size",
             "note"]


# ---------- parsing ----------
def _year(y):
    y = int(y)
    return y - 543 if y > 2400 else y


def parse_date(text):
    """First date found in text -> 'YYYY-MM-DD' or None."""
    text = text or ""
    for rx, f in ((_YMD, lambda m: (int(m[1]), int(m[2]), int(m[3]))),
                  (_DMY, lambda m: (_year(m[3]), int(m[2]), int(m[1]))),
                  (_DMONY, lambda m: (_year(m[3]), MONTHS.get(m[2][:3].lower(), 0), int(m[1]))),
                  (_THDATE, lambda m: (_year(m[3]), TH_MONTHS[m[2]], int(m[1])))):
        m = rx.search(text)
        if m:
            try:
                return date(*f(m)).isoformat()
            except ValueError:
                continue
    return None


def _clean(s):
    return re.sub(r"\s+", " ", s or "").strip()


def _is_thai(s):
    return bool(re.search(r"[฀-๿]", s or ""))


GENERIC = re.compile(r"(?i)^(download|view online|view|open|pdf|read more|more|ดาวน์โหลด|ดูออนไลน์|อ่านต่อ)?$")


class NotPdf(Exception):
    pass


def is_doc(h):
    """A link that may be a document: *.pdf, or a document-platform download link (e.g. hub.optiwise.io/.../download)."""
    path = h.lower().split("?")[0].rstrip("/")
    return ".pdf" in path or path.endswith("/download") or bool(_GDRIVE.search(h))


_GDRIVE = re.compile(r"^https?://drive\.google\.com/file/d/([\w-]{20,})")    # shared file page (TMW AGM minutes)


def file_url(u):
    """URL to GET for the bytes: a Google Drive shared-file page -> Google's own public download link (same file)."""
    m = _GDRIVE.search(u)
    return f"https://drive.google.com/uc?export=download&id={m[1]}" if m else u


_DOCLIKE = re.compile(r"(?i)\.(docx?|xlsx?|pptx?|zip)(\?|$)|docs\.google\.com|onedrive|1drv\.ms|sharepoint|dropbox|"
                      r"box\.com|scribd|issuu|/download|/file/|/attachment|wp-content/uploads")


def why_empty(html, base_url):
    """A page with no document rows -> one line saying what is there, so the dashboard log shows the reason."""
    soup = BeautifulSoup(html, "html.parser")
    hrefs = [urllib.parse.urljoin(base_url, a["href"].strip()) for a in soup.find_all("a", href=True)]
    odd = [h for h in hrefs if _DOCLIKE.search(h) and not is_doc(h)]
    frames = [f.get("src", "") for f in soup.find_all("iframe") if f.get("src")]
    hosts = sorted({urllib.parse.urlsplit(h).netloc for h in odd})
    bits = [f"{len(hrefs)} links, none is a PDF"]
    if odd:
        bits.append(f"{len(odd)} look like documents this tool does not read yet (hosts: {', '.join(hosts)}; "
                    f"e.g. {odd[0]}) -> fetch_ir_web needs support for them")
    if frames:
        bits.append(f"{len(frames)} iframe(s): the list may load from {frames[0]} - try that URL")
    if len(html) < 5000 or re.search(r"(?i)enable javascript|__NEXT_DATA__|ng-app|data-reactroot", html):
        bits.append("the list may be drawn by JavaScript (not in the HTML this tool reads)")
    return "; ".join(bits)


def parse_page(html, base_url):
    """-> list of {date, title, category, pdfs, links}. One entry per table row (or per PDF link without a table)."""
    soup = BeautifulSoup(html, "html.parser")
    rows = []
    for tr in soup.find_all("tr"):
        cells = tr.find_all("td")
        if not cells:
            continue
        hrefs = [urllib.parse.urljoin(base_url, a["href"].strip()) for a in tr.find_all("a", href=True)]
        pdfs = list(dict.fromkeys(h for h in hrefs if is_doc(h)))
        if not pdfs:
            continue
        texts = [_clean(c.get_text(" ")) for c in cells]
        d = next((parse_date(t) for t in texts if parse_date(t)), None)
        rest = [t for t in texts if t and not parse_date(t)]
        title = max(rest, key=len) if rest else ""
        cat = next((t for t in rest if t != title and re.fullmatch(r"[a-z0-9-]+", t)), "")
        rows.append({"date": d, "title": title, "category": cat, "pdfs": pdfs,
                     "links": [h for h in hrefs if h not in pdfs]})
    if rows:
        return rows
    # fallback: every PDF link on the page, nearest date in the text just before it
    seen = set()
    for a in soup.find_all("a", href=True):
        h = urllib.parse.urljoin(base_url, a["href"].strip())
        if not is_doc(h) or h in seen:
            continue
        seen.add(h)
        prev = [x for x in (_clean(s) for s in a.find_all_previous(string=True, limit=15)) if x]
        before = " ".join(prev)
        title = _clean(a.get_text(" ")) or _clean(a.get("title", ""))
        if GENERIC.match(title):     # card layout: "20 August 2026 / Earning Results Q2/2026 / [Download]"
            title = next((x for x in prev if not GENERIC.match(x) and not parse_date(x) and len(x) > 3), "")
        rows.append({"date": parse_date(title) or parse_date(before), "title": title, "category": "",
                     "pdfs": [h], "links": []})
    return rows


def merge(rows):
    """Rows from all pages -> one item per PDF URL (TH and EN titles kept apart)."""
    items = {}
    for r in rows:
        for p in r["pdfs"]:
            key = registry.norm_url(p)
            it = items.setdefault(key, {"url": p, "date": None, "date_src": "", "title_en": [], "title_th": [],
                                        "category": [], "links": []})
            if r["date"] and not it["date"]:
                it["date"], it["date_src"] = r["date"], "page"
            if r["title"]:
                lst = it["title_th"] if _is_thai(r["title"]) else it["title_en"]
                if r["title"] not in lst:
                    lst.append(r["title"])
            if r["category"] and r["category"] not in it["category"]:
                it["category"].append(r["category"])
            it["links"] += [l for l in r["links"] if l not in it["links"]]
    for it in items.values():
        if not it["date"]:
            fname = Path(urllib.parse.urlsplit(it["url"]).path).name
            m = re.match(r"((?:19|20)\d{2})(\d{2})(\d{2})(?!\d)", fname)    # '20260820-2q2026-results.pdf'
            try:
                if m:
                    it["date"], it["date_src"] = date(int(m[1]), int(m[2]), int(m[3])).isoformat(), "date from file name"
            except ValueError:
                pass
        if not it["date"]:
            m = _UPLOAD.search(it["url"])
            if m:
                it["date"], it["date_src"] = f"{m[1]}-{m[2]}-01", "date from url"
    return list(items.values())


def _text(it):
    return " ".join(it["title_en"] + it["title_th"] + it["category"] + [it["url"]])


def skip_reason(it):
    """Documents this tool must NOT take: SEC filings (fetch_set gets them from SET with the right period) and
    site boilerplate that sits in every page footer."""
    text = _text(it)
    if re.search(r"(?i)financial[ _-]?statement|auditor|notes?[ _-]to|[_/-]notes\b|\bMD&A\b|mdna|management discussion|"
                 r"56-1|one[ _-]?report|annual[ _-]?report|งบการเงิน|คำอธิบายและการวิเคราะห์|รายงานประจำปี", text):
        return "filing: fetch_set gets it from SET"
    if re.search(r"(?i)personal[ _-]data|privacy|cookie|data[ _-]protection|นโยบายความเป็นส่วนตัว|ข้อมูลส่วนบุคคล", text):
        return "site policy page"
    if re.search(r"(?i)auction|tender|procurement|recruit|career|ประมูล|จัดซื้อ|จัดจ้าง|รับสมัคร", text):
        return "not investor material"
    return ""


def type_of(it):
    """AGM papers -> AGM (filings); fact sheets -> FACTSHEET (references); other IR documents -> IR (transcripts)."""
    text = _text(it)
    if re.search(r"(?i)annual general meeting|\bAGM\b|ประชุมสามัญ|agm-|AW-Notice", text):
        return "AGM"
    if re.search(r"(?i)fact[ _-]?sheet", text):
        return "FACTSHEET"
    if re.search(r"(?i)press[ _-]?release|ข่าวประชาสัมพันธ์|[_/-]news\d*[_-]", text):
        return "PR"
    return "IR"


TH_FULL = {m: i for i, m in enumerate(["มกราคม", "กุมภาพันธ์", "มีนาคม", "เมษายน", "พฤษภาคม", "มิถุนายน", "กรกฎาคม",
                                        "สิงหาคม", "กันยายน", "ตุลาคม", "พฤศจิกายน", "ธันวาคม"], 1)}
_THFULL = re.compile(r"(\d{1,2})\s*(" + "|".join(TH_FULL) + r")\s*(25\d\d)")
_AGM_YEAR = re.compile(r"(?:ประชุมสามัญผู้ถือหุ้น|annual general meeting of shareholders)\D{0,20}(25\d\d|20\d\d)", re.I)


def agm_year(it):
    """BE year of an AGM paper from its title ('รายงานการประชุมสามัญผู้ถือหุ้นประจำปี 2569') or None."""
    m = _AGM_YEAR.search(" ".join(it["title_th"] + it["title_en"]))
    return (int(m[1]) if int(m[1]) > 2400 else int(m[1]) + 543) if m else None


def meeting_date(path, year_be):
    """AGM minutes: the meeting day written on page 1 (OCR when the page is a scan) -> ('YYYY-MM-DD', how) or (None, why).
    Only a day whose B.E. year equals the title year counts, so the date is read, not guessed."""
    import pymupdf
    with pymupdf.open(path) as doc:
        text, how = doc[0].get_text(), "meeting date on page 1"
        if len(text.strip()) < 100:
            import ocr_lake, tempfile
            cmd, langs, msg = ocr_lake.ocr_status()
            if not cmd:
                return None, f"page 1 is a scan and {msg}"
            with tempfile.TemporaryDirectory() as tmp:
                png = Path(tmp) / "p1.png"
                doc[0].get_pixmap(dpi=300).save(str(png))
                text, how = ocr_lake._ocr_png(cmd, langs, png), "meeting date on page 1 (OCR)"
    for m in _THFULL.finditer(text):
        if int(m[3]) == year_be:
            try:
                return date(int(m[3]) - 543, TH_FULL[m[2]], int(m[1])).isoformat(), how
            except ValueError:
                continue
    return None, f"no day of {year_be} on page 1"


def pdf_date(path):
    """Creation date stored inside the PDF ('D:20260820...') -> 'YYYY-MM-DD' or None."""
    try:
        import pymupdf
        with pymupdf.open(path) as doc:
            m = re.match(r"D:(\d{4})(\d{2})(\d{2})", (doc.metadata or {}).get("creationDate") or "")
        return date(int(m[1]), int(m[2]), int(m[3])).isoformat() if m else None
    except Exception:
        return None


def agm_kind(it):
    """AGM paper kind from its title: minutes / invitation, else None (keep the file-name slug)."""
    text = " ".join(it["title_th"] + it["title_en"])
    if re.search(r"(?i)รายงานการประชุม|minutes", text):
        return "minutes"
    if re.search(r"(?i)หนังสือเชิญ|invitation|notice", text):
        return "invitation"
    return None


def slug_of(it):
    """File-name slug: the PDF file name (like the decks already in the lake), cleaned; title if the name is junk."""
    stem = Path(urllib.parse.unquote(urllib.parse.urlsplit(it["url"]).path)).stem
    stem = re.sub(r"_\d{10}(\.\d+)?$", "", stem)                                      # WordPress epoch suffix
    stem = re.sub(r"(?i)(?<=[-_ ])(final\d*|website|v\d+)(?=[-_ ]|$)", "", stem)
    stem = re.sub(r"[-_ ]{2,}", "-", stem).strip("-_ ")
    junk = len(re.sub(r"[^A-Za-z]", "", stem)) < 4 or stem.lower() in {"download", "view", "file", "index", "document"}
    if junk and it["title_en"]:                                          # e.g. "1234.pdf", ".../documents/240770/download"
        stem = it["title_en"][0]
    stem = re.sub(r"[^A-Za-z0-9._-]+", "-", stem).strip("-.")
    return stem[:70] or "deck"


# ---------- fetching ----------
def _session():
    s = requests.Session()
    s.headers["User-Agent"] = UA
    return s


def fetch_html(url, s):
    time.sleep(DELAY)
    r = s.get(url, timeout=30)
    r.raise_for_status()
    r.encoding = r.encoding if r.encoding and r.encoding.lower() != "iso-8859-1" else "utf-8"
    return r.text


def _safe_url(u):
    p = urllib.parse.urlsplit(u)
    return urllib.parse.urlunsplit((p.scheme, p.netloc, urllib.parse.quote(urllib.parse.unquote(p.path), safe="/:@"),
                                    p.query, ""))


def viewer_pdf(html, page_url):
    """A document viewer page -> the one PDF it shows (same file name preferred), or None. One level only."""
    found = list(dict.fromkeys(urllib.parse.urljoin(page_url, u) for u in
                               re.findall(r"""["'(]([^"'()<>\s]+\.pdf(?:\?[^"'()<>\s]*)?)["')]""", html, re.I)))
    found = [u for u in found if registry.norm_url(u) != registry.norm_url(page_url)]
    want = Path(urllib.parse.urlsplit(page_url).path).name.lower()
    same = [u for u in found if Path(urllib.parse.urlsplit(u).path).name.lower() == want]
    return (same or found or [None])[0] if (same or len(found) == 1) else None


def download(it, cache, s):
    """Download into the staging cache (named by url hash; reused if already there). -> (path, sha, size)."""
    name = hashlib.md5(registry.norm_url(it["url"]).encode()).hexdigest()[:16] + ".pdf"
    dst = cache / name
    if not (dst.is_file() and dst.stat().st_size > 1000):
        time.sleep(DELAY)
        r = s.get(_safe_url(file_url(it["url"])), timeout=60)
        r.raise_for_status()
        if not r.content.startswith(b"%PDF") and "html" in r.headers.get("content-type", ""):
            inner = viewer_pdf(r.text, r.url)       # viewer page (e.g. Optiwise) -> the real file link inside it
            if inner:
                it["file_url"] = inner
                time.sleep(DELAY)
                r = s.get(_safe_url(inner), timeout=60)
                r.raise_for_status()
        if not r.content.startswith(b"%PDF"):
            raise NotPdf(r.headers.get("content-type", "?").split(";")[0])
        tmp = dst.with_suffix(".part")
        tmp.write_bytes(r.content)
        tmp.replace(dst)
    return dst, registry.sha256_of(dst), dst.stat().st_size


def lake_shas(t):
    root = ticker_dir(t)
    out = {}
    for sub in ("filings", "transcripts", "references"):
        d = root / sub
        if d.is_dir():
            for f in d.iterdir():
                if f.is_file() and f.suffix.lower() == ".pdf":
                    out.setdefault(registry.sha256_of(f), f"{sub}/{f.name}")
    return out


def pdf_text(src):
    """Page-marked text twin, same format as the other lake .txt files."""
    import pymupdf
    parts = []
    with pymupdf.open(src) as doc:
        for i, page in enumerate(doc, 1):
            parts.append(f"===== page {i} =====\n{page.get_text().strip()}\n")
    return "\n".join(parts)


# ---------- sites memory ----------
def load_sites():
    try:
        return json.loads(SITES.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def save_sites(t, urls):
    sites = load_sites()
    sites[t] = urls
    SITES.parent.mkdir(parents=True, exist_ok=True)
    SITES.write_text(json.dumps(sites, ensure_ascii=False, indent=2), encoding="utf-8")


def remove_site(t):
    sites = load_sites()
    if sites.pop(t, None) is not None:
        SITES.write_text(json.dumps(sites, ensure_ascii=False, indent=2), encoding="utf-8")


# ---------- dry run / apply ----------
def dry_run(t, urls, threads=4, actor="CLI_MANUAL"):
    work = IR_DIR / t
    cache = work / "cache"
    cache.mkdir(parents=True, exist_ok=True)
    s = _session()
    with Receipt("fetch_ir_web dry-run", target=t, actor=actor) as rc:
        rows = []
        for u in urls:
            try:
                html = fetch_html(u, s)
                got = parse_page(html, u)
                print(f"[page] {u}  -> {len(got)} rows with a PDF")
                if not got:
                    why = why_empty(html, u)
                    print(f"[page] WHY 0: {why}")
                    rc.fail(f"page {u}: 0 documents - {why}"[:300])
                rows += got
            except Exception as e:
                rc.fail(f"page {u}: {type(e).__name__}: {e}")
                print(f"[page] FAILED {u}: {e}")
        items = merge(rows)
        rc.fetched(len(items))
        print(f"[merge] {len(items)} unique PDFs; downloading to staging with {threads} threads")

        with ThreadPoolExecutor(max_workers=max(1, min(int(threads), 8))) as ex:
            for it in items:
                it["skip"] = skip_reason(it)
            futs = {ex.submit(download, it, cache, s): it for it in items if not it["skip"]}   # skipped: no download
            for n, fut in enumerate(as_completed(futs), 1):
                it = futs[fut]
                try:
                    it["cache"], it["sha"], it["size"] = fut.result()
                except NotPdf as e:
                    it["not_pdf"] = str(e)
                except Exception as e:
                    it["error"] = f"{type(e).__name__}: {e}"[:200]
                    rc.fail(f"{it['url']}: {it['error']}")
                if n % 10 == 0 or n == len(futs):
                    print(f"[download] {n}/{len(futs)}")

        in_lake, run, names = lake_shas(t), {}, set()
        existing = {f.name for sub in ("filings", "transcripts", "references") if (ticker_dir(t) / sub).is_dir()
                    for f in (ticker_dir(t) / sub).iterdir()}
        plan = []
        for it in sorted(items, key=lambda x: (x["date"] or "", x["url"])):
            row = {"date": it["date"] or "", "date_src": it["date_src"], "url": it["url"],
                   "title_en": " | ".join(it["title_en"]), "title_th": " | ".join(it["title_th"]),
                   "category": " | ".join(it["category"]), "sha256": it.get("sha", ""), "size": it.get("size", ""),
                   "folder": "", "new_name": "", "note": "", "cache": str(it.get("cache", ""))}
            yr = agm_year(it) if type_of(it) == "AGM" else None
            if not it["date"] and it.get("cache") and yr:     # AGM paper: the meeting day in the paper, never metadata
                d, how = meeting_date(it["cache"], yr)
                it["date"], it["date_src"] = row["date"], row["date_src"] = d, how if d else ""
                if not d:
                    row["note"] = how
            elif not it["date"] and it.get("cache"):
                it["date"] = row["date"] = pdf_date(it["cache"])
                it["date_src"] = row["date_src"] = "pdf metadata" if it["date"] else ""
            if it.get("skip"):
                row["status"], row["note"] = "SKIPPED", it["skip"]
            elif it.get("not_pdf"):
                row["status"], row["note"] = "SKIPPED", f"not a PDF ({it['not_pdf']})"
            elif it.get("error"):
                row["status"], row["note"] = "FAILED", it["error"]
            elif not it["date"]:
                row["status"], row["note"] = "NEEDS_DATE", row["note"] or "no date on the page or in the URL"
            elif it["sha"] in in_lake:
                row["status"], row["note"] = "DUP_LAKE", f"same bytes as {in_lake[it['sha']]}"
                rc.duplicate()
            elif registry.find(sha=it["sha"]):
                row["status"], row["note"] = "DUP_LAKE", f"registry: {registry.find(sha=it['sha'])[1]}"
                rc.duplicate()
            elif it["sha"] in run:
                row["status"], row["note"] = "DUP_RUN", f"same bytes as {run[it['sha']]}"
                rc.duplicate()
            else:
                slug, v, typ, per = slug_of(it), None, type_of(it), None
                if typ == "AGM" and yr:                  # '2026-07-24_AGM_2569_minutes.pdf'
                    per, slug = str(yr), agm_kind(it) or slug
                name = naming.make_name(it["date"], typ, per, slug=slug, ext=".pdf")
                while name in existing or name in names:
                    v = (v or 1) + 1
                    name = naming.make_name(it["date"], typ, per, slug=slug, version=v, ext=".pdf")
                names.add(name)
                run[it["sha"]] = name
                row["status"], row["new_name"], row["folder"] = "NEW", name, naming.folder_for(typ)
                if it["date_src"] != "page":
                    row["note"] = it["date_src"]
                rc.new()
            plan.append(row)

        with (work / "plan.csv").open("w", encoding="utf-8-sig", newline="") as f:
            w = csv.DictWriter(f, fieldnames=PLAN_COLS + ["cache"])
            w.writeheader()
            w.writerows(plan)
        with (work / "index.csv").open("w", encoding="utf-8-sig", newline="") as f:
            w = csv.writer(f)
            w.writerow(["date", "title_en", "title_th", "category", "pdf_url", "other_links"])
            for it in sorted(items, key=lambda x: x["date"] or "", reverse=True):
                w.writerow([it["date"] or "", " | ".join(it["title_en"]), " | ".join(it["title_th"]),
                            " | ".join(it["category"]), it["url"], " ".join(it["links"])])
        rc.verify_file(work / "plan.csv")
        counts = {}
        for r in plan:
            counts[r["status"]] = counts.get(r["status"], 0) + 1
        print("[plan] " + " · ".join(f"{k} {v}" for k, v in sorted(counts.items())) + f"  -> {work / 'plan.csv'}")
    save_sites(t, urls)
    return plan


def read_plan(t):
    f = IR_DIR / t / "plan.csv"
    if not f.is_file():
        return []
    with f.open(encoding="utf-8-sig", newline="") as fh:
        return list(csv.DictReader(fh))


def apply(t, actor="CLI_MANUAL"):
    plan = read_plan(t)
    if not plan:
        print(f"no plan for {t}: run a dry run first")
        return 1
    in_lake = lake_shas(t)
    with Receipt("fetch_ir_web apply", target=t, actor=actor) as rc:
        for row in plan:
            if row["status"] != "NEW":
                continue
            rc.fetched()
            dst_dir = ticker_dir(t) / row["folder"]
            dst_dir.mkdir(parents=True, exist_ok=True)
            src, dst = Path(row["cache"]), dst_dir / row["new_name"]
            if row["sha256"] in in_lake:
                rc.duplicate(); print(f"[skip] {row['new_name']}: already in lake as {in_lake[row['sha256']]}"); continue
            if dst.exists():
                rc.fail(f"{dst.name} exists (never overwrite): run the dry run again"); continue
            if not src.is_file() or registry.sha256_of(src) != row["sha256"]:
                rc.fail(f"{dst.name}: staging file missing or changed: run the dry run again"); continue
            shutil.copy2(src, dst)
            if not rc.verify_true(registry.sha256_of(dst) == row["sha256"], f"hash mismatch {dst.name}"):
                continue
            rc.verify_file(dst)
            import ocr_lake                      # text layer, or OCR for a scan (a blank twin would block ocr_lake)
            st = ocr_lake.twin_for(dst)
            if st not in ("new", "exists"):
                print(f"[txt] {dst.name}: no text twin ({st})")
            registry.register(f"irweb:{registry.norm_url(row['url'])}|{t}", dst, row["new_name"].split("_")[1], t,
                              sha=row["sha256"])
            in_lake[row["sha256"]] = f"{row['folder']}/{dst.name}"
            rc.new()
            row["status"], row["note"] = "COPIED", f"applied {datetime.now():%Y-%m-%d %H:%M}"
            print(f"[copy] {dst.name}")
    with (IR_DIR / t / "plan.csv").open("w", encoding="utf-8-sig", newline="") as f:   # plan now shows what was copied
        w = csv.DictWriter(f, fieldnames=PLAN_COLS + ["cache"])
        w.writeheader()
        w.writerows(plan)
    try:
        import rebuild_index
        rebuild_index.build([t], quiet=True)
        print(f"[index] rebuilt INDEX.csv + MANIFEST.md for {t}")
    except Exception as e:
        print(f"[index] rebuild skipped: {e}")
    return 0


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("ticker")
    ap.add_argument("--url", action="append", default=[], help="IR page URL (repeat for Thai + English pages)")
    ap.add_argument("--threads", type=int, default=4, help="parallel downloads, 1-8 (default 4)")
    ap.add_argument("--apply", action="store_true", help="copy the NEW rows of the last dry run into the lake")
    ap.add_argument("--actor", default="CLI_MANUAL")
    a = ap.parse_args()
    t = a.ticker.strip().upper()
    print(f"### fetch_ir_web {t} {'apply' if a.apply else 'dry run'} {datetime.now():%Y-%m-%d %H:%M:%S}")
    if a.apply:
        rc = apply(t, a.actor)
    else:
        urls = a.url or load_sites().get(t, [])
        if not urls:
            print(f"no URL for {t}: pass --url (it is remembered in {SITES})")
            return 2
        dry_run(t, urls, a.threads, a.actor)
        rc = 0
    print("### DONE")
    return rc


if __name__ == "__main__":
    sys.exit(main())
