#!/usr/bin/env python3
"""
fetch_set.py — Unified Markdown-Centric Thai Equities Acquisition Engine (v2)

New in v3: --mda-years N > 5 walks the SET news API back one year at a time (the quote page stops at ~5 years),
           so FS2 / FS3 / MD&A can reach 10 years: --mda-years 10 --fs3-years 10 --fs2-quarters 40
           (SET answers 0 items beyond ~5 years, so in practice this stops at 5.)
           One Reports are named by FISCAL year _Y<BE> (read from the text): the SET file name has no year,
           so two years overwrote each other, and zip files were named by the year they were published.
           Old ONE_REPORT_<SYM>T_Y<year> files are renamed once (marker set/annual-report/.naming_v3).
  --rebuild-md also converts statement folders added by hand to set/fs, set/fs2, set/fs3 (.xls/.doc -> .md),
           and names PDFs you drop into set/annual-report by hand (any file name) by fiscal year,
           unpacks report zips, and moves identical copies to set/annual-report/_duplicates/.
           Add --names-dry-run to see the renames first.

New in v2 (token-saving and incremental updates):
  --period 2569Q2        fetch ONLY that quarter's documents (SEC FS, MD&A, FS2, FS3 if Q4, Oppday) and merge them
                         into the existing combined_*.md files. Also: 2026Q2, Q2/2569, 2569_Q2, latest.
  --rebuild-md           no download: re-extract the PDFs already on disk with the Thai repair (+ --ocr), rebuild
                         md/mda/, combined_mda_all.md, index.json and MANIFEST.md
  --ocr                  OCR scanned PDFs (pages without a text layer) with Tesseract tha+eng
  --mda-lang th|en|both  also download the English MD&A when the company publishes one (default both)
  Thai text repair       fixes the ASCII glyphs some Thai PDF fonts produce (เพิcมขึfน -> เพิ่มขึ้น), PUA glyphs and
                         zero-width characters
  md/mda/                one clean MD&A per quarter (ESG/CSR-only pages removed) — what the skills read
  md/index.json          small machine index: which quarter has which document, quality flags, sizes
  Bug fixes              FS2 quarter detection (Q3/2569 was saved as Q2), combined_*.md files no longer shrink to
                         the documents of the current run, SET factsheet JSON also saved where the skills look

Architecture:
  <stock>/
  └── md/
      ├── MANIFEST.md                 <-- Master index
      ├── index.json                  <-- NEW machine index (read this first)
      ├── mda/                        <-- NEW one clean MD&A per quarter: MDA_2569_Q2.md, MDA_2569_Q2_en.md
      ├── finance_summary.md          <-- Pre-aggregated fundamental metrics
      ├── oppday_guidance_tracker.md  <-- Guidance tracker (Quarter | Guidance | Actual | Beat/Miss)
      ├── factsheets/                 <-- SET & Jitta markdown summaries
      │   ├── factsheet_set_<SYM>.md
      │   └── factsheet_jitta_<SYM>.md
      └── raw/                        <-- Heavy combined_*.md text dumps
          ├── combined_annual_report_all.md
          ├── combined_oppday_all.md
          ├── combined_oppday_transcripts_all.md
          ├── combined_financial_all.md
          ├── combined_mda_all.md
          ├── combined_jumpplus_all.md
          ├── combined_fs2_all.md
          └── combined_fs3_all.md
"""

import argparse
import nowindow  # noqa: F401  (scheduled pythonw runs: child programs open no console window)
from datetime import datetime, timedelta
import json
import os
from pathlib import Path
import re
import shutil
import ssl
import subprocess
import sys
import time
import urllib.parse
import urllib.request
from xml.etree import ElementTree as ET
import requests

USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"
)
SEC_UA = "stock-deepdive/1.0 (equity research; contact via plugin repo)"
AI_ROOT = Path(os.environ.get("AI_ROOT") or ("D:\\ai" if os.name == "nt" else "/mnt/d/ai"))
# mydata_bot (2026-11-14): raw fetch lands in a LOCAL scratch folder, is published to data_lake, then cleaned (see
# clean_staging_after_lake). Thstock on Google Drive is written by the separate legacy script and is only read/compared.
STAGING_DEFAULT = Path(__file__).resolve().parent.parent / "data" / "staging"
THSTOCK = Path(os.environ.get("THSTOCK") or STAGING_DEFAULT)
DEFAULT_STOCK_ROOT = THSTOCK
INDEX_FS = "https://market.sec.or.th/public/idisc/en/Viewmore/fs-full?searchSymbol={sym}"
INDEX_561 = "https://market.sec.or.th/public/idisc/en/Viewmore/fs-r561?searchSymbol={sym}"
SEC_DOWNLOAD = "https://market.sec.or.th/public/idisc/Download?FILEID={fid}"
SEC403_TAG = "⚠️ [SEC 403]"   # warning marker: fetch_update counts it as WARNING, not an error


def sec_idisc_skipped() -> bool:
    """config.json "skip_sec_idisc": true turns SEC iDisc off (default false)."""
    try:
        cfg = json.loads((Path(__file__).resolve().parent.parent / "config" / "config.json").read_text(encoding="utf-8"))
        return bool(cfg.get("skip_sec_idisc", False))
    except Exception:
        return False

RESERVED_NAMES = {"COM7", "CON", "PRN", "AUX", "NUL"}

W_NS = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
X_NS = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"

SET_API_TEMPLATES = {
    "overview": "https://www.set.or.th/api/set/stock/{sym}/overview?lang=th",
    "company_highlights_financial": "https://www.set.or.th/api/set/stock/{sym}/company-highlight/financial-data?lang=th",
    "company_highlights_trading": "https://www.set.or.th/api/set/stock/{sym}/company-highlight/trading-stat?lang=th",
    "financial_balance_sheet": "https://www.set.or.th/api/set/factsheet/{sym}/financialstatement?accountType=balance_sheet&lang=th",
    "financial_income_statement": "https://www.set.or.th/api/set/factsheet/{sym}/financialstatement?accountType=income_statement&lang=th",
    "financial_cash_flow": "https://www.set.or.th/api/set/factsheet/{sym}/financialstatement?accountType=cash_flow&lang=th",
    "financial_ratio": "https://www.set.or.th/api/set/factsheet/{sym}/financial-ratio?lang=th",
    "financial_growth": "https://www.set.or.th/api/set/factsheet/{sym}/financial-growth?lang=th",
    "cash_cycle": "https://www.set.or.th/api/set/factsheet/{sym}/cash-cycle?lang=th",
    "trading_stat": "https://www.set.or.th/api/set/factsheet/{sym}/trading-stat?lang=th",
    "major_shareholders": "https://www.set.or.th/api/set/stock/{sym}/shareholder?lang=th",
    "corporate_action_historical": "https://www.set.or.th/api/set/stock/{sym}/corporate-action/historical?caType=XD&lang=th",
}


# ==========================================
# Directory Management & Utilities
# ==========================================

def get_base_dir(symbol: str, custom_base: str = None) -> Path:
    if custom_base:
        p = Path(custom_base).expanduser().resolve()
        if p.name.upper() != symbol.upper() and p.name.lower() != symbol.lower():
            p = p / symbol.upper()      # folder name = ticker in CAPITAL letters
    else:
        p = (DEFAULT_STOCK_ROOT / symbol.upper()).resolve()
    # v2: reuse an existing folder whatever its case (VIH vs vih) instead of creating a second one
    if not p.exists() and p.parent.exists():
        for d in p.parent.iterdir():
            if d.is_dir() and d.name.lower() == p.name.lower():
                return d
    p.mkdir(parents=True, exist_ok=True)
    return p


def init_directories(base_dir: Path) -> dict:
    dirs = {
        "root": base_dir,
        "md": base_dir / "md",
        "raw": base_dir / "md" / "raw",
        "factsheets": base_dir / "md" / "factsheets",
        "set": base_dir / "set",
        "notebooklm": base_dir / "set" / "notebooklm",
        "annual_report": base_dir / "set" / "annual-report",
        "fs": base_dir / "set" / "fs",
        "fs2": base_dir / "set" / "fs2",
        "fs3": base_dir / "set" / "fs3",
        "mda": base_dir / "set" / "mda",
        "oppday": base_dir / "set" / "oppday",
        "oppday_t": base_dir / "set" / "oppday_t",
        "jump_plus": base_dir / "set" / "jump-plus",
        "filing": base_dir / "set" / "filing",
        "tmp": base_dir / "set" / "tmp",
        "news": base_dir / "set" / "news",
    }
    for d in dirs.values():
        d.mkdir(parents=True, exist_ok=True)
    return dirs


def http_get(url: str, headers: dict = None, timeout: int = 30) -> bytes:
    h = {"User-Agent": USER_AGENT}
    if headers:
        h.update(headers)
    req = urllib.request.Request(url, headers=h)
    ctx = ssl.create_default_context()
    ctx.check_hostname = False
    ctx.verify_mode = ssl.CERT_NONE
    with urllib.request.urlopen(req, context=ctx, timeout=timeout) as resp:
        return resp.read()


def fetch_json(url: str, referer: str = "https://www.set.or.th/") -> dict:
    data = http_get(url, headers={"Referer": referer, "Accept": "application/json"})
    return json.loads(data.decode("utf-8", "ignore"))


# ==========================================
# Thai text repair, OCR and page-aware PDF extraction (v2)
# ==========================================

# Some Thai PDF fonts map tone marks/vowels to ASCII letters (measured on VIH MD&A 2567-2569):
#   เพิcมขึfน -> เพิ่มขึ้น, ปvก่อน -> ปีก่อน, เปqน -> เป็น, ปaจจัย -> ปัจจัย, เปtด -> เปิด, ฝdาย -> ฝ่าย, ปgอง -> ป้อง
THAI_ASCII_GLYPHS = {"c": "\u0E48", "d": "\u0E48", "f": "\u0E49", "g": "\u0E49", "q": "\u0E47",
                     "v": "\u0E35", "a": "\u0E31", "t": "\u0E34", "z": "\u0E37"}
_TH = "\u0E01-\u0E4E"
# a mapped letter right after a Thai character and not followed by another Latin letter ("ปv 2569" -> "ปี 2569")
_ASCII_GLYPH_RE = re.compile(r"(?<=[%s])([%s])(?![A-Za-z])" % (_TH, "".join(THAI_ASCII_GLYPHS)))
# Private-use-area Thai glyph variants used by Windows/Adobe Thai fonts (U+F700-U+F71A)
THAI_PUA = {0xF700: "\u0E10", 0xF701: "\u0E34", 0xF702: "\u0E35", 0xF703: "\u0E36", 0xF704: "\u0E37",
            0xF705: "\u0E48", 0xF706: "\u0E49", 0xF707: "\u0E4A", 0xF708: "\u0E4B", 0xF709: "\u0E4C",
            0xF70A: "\u0E48", 0xF70B: "\u0E49", 0xF70C: "\u0E4A", 0xF70D: "\u0E4B", 0xF70E: "\u0E4C",
            0xF70F: "\u0E0D", 0xF710: "\u0E31", 0xF711: "\u0E4D", 0xF712: "\u0E47", 0xF713: "\u0E48",
            0xF714: "\u0E49", 0xF715: "\u0E4A", 0xF716: "\u0E4B", 0xF717: "\u0E4C", 0xF718: "\u0E38",
            0xF719: "\u0E39", 0xF71A: "\u0E3A"}
_ZERO_WIDTH_RE = re.compile("[\u200b\u200c\u200d\u2060\ufeff]")


def fix_thai_text(text: str) -> tuple:
    """Repair broken Thai extraction. Returns (text, n_fixes). Only touches ASCII letters sandwiched between Thai
    characters, so English words are never changed."""
    if not text:
        return text, 0
    n = 0
    if any(0xF700 <= ord(ch) <= 0xF71A for ch in text):
        before = text
        text = text.translate(THAI_PUA)
        n += sum(1 for a, b in zip(before, text) if a != b)
    text, k = _ASCII_GLYPH_RE.subn(lambda m: THAI_ASCII_GLYPHS[m.group(1)], text)
    n += k
    text, k = _ZERO_WIDTH_RE.subn("", text)
    text = re.sub(r"[ \t]+\n", "\n", text)
    return text, n


def _ocr_page(page) -> str:
    """OCR one PyMuPDF page with Tesseract (tha+eng). Drops noise lines (mostly symbols)."""
    try:
        import io
        import pytesseract
        from PIL import Image
    except ImportError:
        return ""
    pix = page.get_pixmap(dpi=300)
    img = Image.open(io.BytesIO(pix.tobytes("png")))
    try:
        raw = pytesseract.image_to_string(img, lang="tha+eng")
    except Exception:
        return ""
    keep = []
    for ln in raw.splitlines():
        s_ = ln.strip()
        if not s_:
            continue
        nonspace = max(1, len(s_.replace(" ", "")))
        thai_dig = sum(1 for ch in s_ if ("\u0E01" <= ch <= "\u0E4E") or ch.isdigit())
        latin_words = re.findall(r"[A-Za-z]{3,}", s_)
        if len(s_) >= 3 and (thai_dig / nonspace >= 0.6 or (len(latin_words) >= 2 and sum(map(len, latin_words)) / nonspace >= 0.6)):
            keep.append(s_)
    return "\n".join(keep)


def extract_pdf_pages(pdf_source, ocr: bool = False) -> tuple:
    """-> (list of page texts, info dict). info: pages, scanned_pages, ocr_pages, thai_fixes, quality."""
    pages, info = [], {"pages": 0, "scanned_pages": 0, "ocr_pages": 0, "thai_fixes": 0}
    try:
        import pymupdf
        doc = pymupdf.open(stream=pdf_source, filetype="pdf") if isinstance(pdf_source, (bytes, bytearray)) else pymupdf.open(str(pdf_source))
        for pg in doc:
            t = pg.get_text()
            if len(t.strip()) < 30 and pg.get_images():
                info["scanned_pages"] += 1
                if ocr:
                    t = _ocr_page(pg)
                    if t:
                        info["ocr_pages"] += 1
            pages.append(t)
    except Exception:
        try:
            import io
            from pypdf import PdfReader
            stream = io.BytesIO(pdf_source) if isinstance(pdf_source, (bytes, bytearray)) else str(pdf_source)
            pages = [pg.extract_text() or "" for pg in PdfReader(stream).pages]
        except Exception:
            return [], {**info, "quality": "unreadable"}
    fixed = []
    for t in pages:
        t, n = fix_thai_text(t)
        info["thai_fixes"] += n
        fixed.append(t)
    info["pages"] = len(fixed)
    total = sum(len(t.strip()) for t in fixed)
    if info["pages"] and info["scanned_pages"] == info["pages"] and not info["ocr_pages"]:
        info["quality"] = "scanned"
    elif info["ocr_pages"]:
        info["quality"] = "ocr"
    elif total < 200:
        info["quality"] = "empty"
    else:
        info["quality"] = "repaired" if info["thai_fixes"] else "ok"
    info["chars"] = total
    return fixed, info


PDF_INFO = {}   # md path -> info of the last extraction (used by index.json)


def extract_pdf_text(pdf_source, md_dest: Path = None, title: str = None, ocr: bool = None) -> str:
    """Same contract as v1 (returns the text, writes md_dest), now with Thai repair, scanned-page detection and
    optional OCR. Pages are separated by '<!-- page N -->' markers in the .md file."""
    ocr = OCR_ENABLED if ocr is None else ocr
    pages, info = extract_pdf_pages(pdf_source, ocr=ocr)
    full_text = "\n".join(pages)
    if md_dest is not None:
        md_dest.parent.mkdir(parents=True, exist_ok=True)
        doc_title = title or md_dest.stem
        md_lines = [
            f"# {doc_title}",
            f"- **Extracted Date**: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}",
            f"- **Quality**: {info.get('quality')} (pages {info.get('pages')}, scanned {info.get('scanned_pages')}, "
            f"OCR {info.get('ocr_pages')}, Thai fixes {info.get('thai_fixes')})",
            "",
            "---",
            "",
        ]
        for i, t in enumerate(pages, 1):
            md_lines += [f"<!-- page {i} -->", t]
        md_dest.write_text("\n".join(md_lines), encoding="utf-8")
        PDF_INFO[str(md_dest)] = info
    return full_text


OCR_ENABLED = False


LO_TIMEOUT = int(os.environ.get("FETCH_SET_LO_TIMEOUT", "180"))      # seconds per file
LO_MEM_MB = int(os.environ.get("FETCH_SET_LO_MEM_MB", "3072"))       # address-space cap per conversion


def _lo_limits():
    """Runs in the child before LibreOffice starts: cap its memory so one bad file cannot eat all RAM and swap."""
    try:
        import resource
        cap = LO_MEM_MB * 1024 * 1024
        resource.setrlimit(resource.RLIMIT_AS, (cap, cap))
    except Exception:
        pass


def convert_legacy_files(folder: Path):
    """.doc / .xls from SEC iDisc -> .docx / .xlsx with headless LibreOffice.
    v3 safety: one file at a time with a time limit (FETCH_SET_LO_TIMEOUT, default 180 s) and a memory cap
    (FETCH_SET_LO_MEM_MB, default 3072). A private profile per run avoids the profile lock that makes soffice hang.
    Converts inside a local temp folder first, then copies the output back to `folder` to avoid Google Drive / WSL DrvFs
    SfxBaseModel::impl_store (0x507) file-locking errors.
    On timeout the whole process group is killed, the original file is kept and the run moves on.
    A file whose .docx/.xlsx already exists is not converted again."""
    lo_bin = shutil.which("libreoffice") or shutil.which("soffice")
    if not lo_bin:
        return False
    import signal, tempfile
    for lk in list(folder.glob(".~lock.*#")):
        try:
            lk.unlink()
        except Exception:
            pass
    for p in list(folder.iterdir()):
        low = p.name.lower()
        if not low.endswith((".doc", ".xls")):
            continue
        ext_new = "docx" if low.endswith(".doc") else "xlsx"
        target = p.with_suffix("." + ext_new)
        if target.exists() and target.stat().st_size > 0:
            continue
        profile = tempfile.mkdtemp(prefix="lo_profile_")
        out_tmp = Path(profile) / "out"
        out_tmp.mkdir(parents=True, exist_ok=True)
        tmp_src = Path(profile) / p.name
        proc = None
        try:
            shutil.copyfile(p, tmp_src)
            cmd = [lo_bin, "-env:UserInstallation=file://" + profile, "--headless", "--norestore", "--nolockcheck",
                   "--convert-to", ext_new, str(tmp_src), "--outdir", str(out_tmp)]
            proc = subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                    start_new_session=True, preexec_fn=_lo_limits)
            proc.wait(timeout=LO_TIMEOUT)
            tmp_target = out_tmp / f"{p.stem}.{ext_new}"
            if not tmp_target.exists():
                matches = list(out_tmp.glob(f"*.{ext_new}"))
                if matches:
                    tmp_target = matches[0]
            if tmp_target.exists() and tmp_target.stat().st_size > 0:
                shutil.copyfile(tmp_target, target)
                if target.exists() and target.stat().st_size > 0:
                    p.unlink()
            else:
                print(f"  ⚠️ LibreOffice แปลง {p.name} ไม่สำเร็จ (exit {proc.returncode}) — เก็บไฟล์เดิมไว้", flush=True)
        except subprocess.TimeoutExpired:
            print(f"  ⚠️ LibreOffice แปลง {p.name} เกิน {LO_TIMEOUT} วินาที — หยุดแล้วข้ามไฟล์นี้", flush=True)
            try:
                os.killpg(proc.pid, signal.SIGKILL)
            except Exception:
                pass
            try:
                proc.wait(timeout=10)
            except Exception:
                pass
        except Exception as e:
            print(f"  ⚠️ LibreOffice {p.name}: {e}", flush=True)
        finally:
            shutil.rmtree(profile, ignore_errors=True)
    return True


def _escape_md(text: str) -> str:
    return text.replace("|", "\\|").replace("\n", " ")


def _rows_to_markdown(rows: list) -> str:
    if not rows:
        return ""
    max_cols = max(len(r) for r in rows)
    if max_cols == 0:
        return ""
    norm_rows = [r + [""] * (max_cols - len(r)) for r in rows]
    header = norm_rows[0]
    md_lines = [
        "| " + " | ".join(_escape_md(c) for c in header) + " |",
        "| " + " | ".join([":---"] * max_cols) + " |"
    ]
    for row in norm_rows[1:]:
        md_lines.append("| " + " | ".join(_escape_md(c) for c in row) + " |")
    return "\n".join(md_lines)


def _xlsx_sheets(z):
    shared = []
    if "xl/sharedStrings.xml" in z.namelist():
        root = ET.fromstring(z.read("xl/sharedStrings.xml"))
        for si in root.iter(f"{X_NS}si"):
            shared.append("".join(t.text or "" for t in si.iter(f"{X_NS}t")))
    names = {}
    if "xl/workbook.xml" in z.namelist():
        wb = ET.fromstring(z.read("xl/workbook.xml"))
        for i, sh in enumerate(wb.iter(f"{X_NS}sheet"), start=1):
            names[f"sheet{i}.xml"] = sh.get("name", f"sheet{i}")
    out = []
    for s in sorted(n for n in z.namelist() if n.startswith("xl/worksheets/sheet") and n.endswith(".xml")):
        rows = []
        root = ET.fromstring(z.read(s))
        for row in root.iter(f"{X_NS}row"):
            cells = []
            for c in row.iter(f"{X_NS}c"):
                v = c.find(f"{X_NS}v")
                txt = ""
                if v is not None and v.text is not None:
                    txt = shared[int(v.text)] if c.get("t") == "s" else v.text
                else:
                    is_el = c.find(f"{X_NS}is")
                    if is_el is not None:
                        txt = "".join(t.text or "" for t in is_el.iter(f"{X_NS}t"))
                cells.append((txt or "").strip())
            while cells and not cells[-1]:
                cells.pop()
            if cells:
                rows.append(cells)
        out.append((names.get(s.split("/")[-1], s.split("/")[-1]), rows))
    return out


def xlsx_to_content(path: Path):
    try:
        import zipfile
        z = zipfile.ZipFile(path)
    except Exception as e:
        return f"[Unconvertible: {e}]"
    md_chunks = [f"# {path.stem}\n"]
    for title, rows in _xlsx_sheets(z):
        md_chunks.append(f"\n## Sheet: {title}\n")
        md_chunks.append(_rows_to_markdown(rows) if rows else "*(Empty Sheet)*")
    return "\n".join(md_chunks)


def _para_text(p) -> str:
    return "".join(t.text or "" for t in p.iter(f"{W_NS}t")).strip()


def docx_to_content(path: Path):
    try:
        import zipfile
        z = zipfile.ZipFile(path)
        root = ET.fromstring(z.read("word/document.xml"))
    except Exception as e:
        return f"[Unconvertible: {e}]"
    md_lines = [f"# {path.stem}\n"]
    body = root.find(f"{W_NS}body")
    for el in (body if body is not None else root):
        if el.tag == f"{W_NS}tbl":
            raw_tbl = []
            for tr in el.findall(f"{W_NS}tr"):
                cells = [" ".join(x for x in (_para_text(p) for p in tc.iter(f"{W_NS}p")) if x) for tc in tr.findall(f"{W_NS}tc")]
                while cells and not cells[-1]:
                    cells.pop()
                if cells:
                    raw_tbl.append(cells)
            if raw_tbl:
                md_lines.append("\n" + _rows_to_markdown(raw_tbl) + "\n")
        elif el.tag == f"{W_NS}p":
            txt = _para_text(el)
            if txt:
                md_lines.append(f"{txt}\n")
    return "\n".join(md_lines)


def convert_fs_folder(folder: Path):
    convert_legacy_files(folder)
    made = []
    for p in sorted(folder.iterdir()):
        low = p.name.lower()
        if low.startswith("~$"):          # Office lock file of a document open in Excel/Word
            continue
        if low.endswith(".docx"):
            md = docx_to_content(p)
        elif low.endswith(".xlsx"):
            md = xlsx_to_content(p)
        else:
            continue
        p.with_suffix(".md").write_text(md, encoding="utf-8")
        made.append((p.name, len(md)))
    return made



# ==========================================
# Periods (v2): --period 2569Q2 / 2026Q2 / Q2/2569 / latest
# ==========================================

def parse_period(text: str):
    """-> (ce_year, quarter) or None. Accepts 2569Q2, 2569_Q2, 2569-Q2, Q2/2569, Q2_2569, 2026Q2, latest."""
    if not text:
        return None
    t = text.strip().upper().replace(" ", "")
    if t in ("LATEST", "LAST"):
        now = datetime.now()
        q_now = (now.month - 1) // 3 + 1
        y, q = (now.year, q_now - 1) if q_now > 1 else (now.year - 1, 4)
        return y, q
    m = re.fullmatch(r"(\d{4})[_\-/]?Q([1-4])", t) or re.fullmatch(r"Q([1-4])[_\-/]?(\d{4})", t)
    if not m:
        raise ValueError("period '%s' not understood (use e.g. 2569Q2, 2026Q2, Q2/2569 or latest)" % text)
    a, b = m.groups()
    y, q = (int(a), int(b)) if len(a) == 4 else (int(b), int(a))
    if y > 2400:
        y -= 543
    return y, q


def period_label(per) -> str:
    y, q = per
    return "%dQ%d (Q%d/%d)" % (y + 543, q, q, y + 543)


def period_end(per) -> datetime:
    y, q = per
    return datetime(y, {1: 3, 2: 6, 3: 9, 4: 12}[q], {1: 31, 2: 30, 3: 30, 4: 31}[q])


def mda_name_period(name: str):
    """MDA_Year2569_Q2(.pdf/.md) -> (2026, 2)"""
    m = re.search(r"Year(\d{4})_Q([1-4])", name)
    return (int(m.group(1)) - 543, int(m.group(2))) if m else None


def sec_zip_period(fid: str):
    """SEC iDisc zip path '.../202608/1086FIN14082026...zip' -> the period it most likely covers (by filing month).
    Quarterly filings are due within 45 days, annual within 60-90 days; verified after download by verify_fs_period()."""
    m = re.search(r"/(\d{4})(\d{2})/", "/" + fid)
    if not m:
        return None
    y, mo = int(m.group(1)), int(m.group(2))
    if mo <= 3:
        return (y - 1, 4)
    return (y, {4: 1, 5: 1, 6: 1, 7: 2, 8: 2, 9: 2, 10: 3, 11: 3, 12: 3}[mo])


def verify_fs_period(folder: Path, per) -> bool:
    """True when the downloaded statements are dated at the period end (English or Thai)."""
    end = period_end(per)
    en = "%d %s %d" % (end.day, end.strftime("%B"), end.year)
    th_month = {3: "มีนาคม", 6: "มิถุนายน", 9: "กันยายน", 12: "ธันวาคม"}[end.month]
    th = "%d %s %d" % (end.day, th_month, end.year + 543)
    for mf in folder.glob("*.md"):
        txt = mf.read_text(encoding="utf-8", errors="replace")[:6000]
        if en in txt or th in txt:
            return True
    return False


def fs2_quarter_from_headline(hl: str, dt: str):
    """'งบการเงิน ไตรมาสที่ 3/2569 (สอบทานแล้ว)' -> ('2569', 'Q3').  v1 used '"1" in headline', which read the
    digits of the year: Q3/2569 was saved as Q2 and anything in 2561 as Q1."""
    m = re.search(r"ไตรมาส(?:ที่)?\s*([1-4])\s*/\s*(25\d\d)", hl) or re.search(r"quarter\s*([1-4])\D+(20\d\d|25\d\d)", hl, re.I)
    if m:
        q, y = m.group(1), m.group(2)
        y = str(int(y) + 543) if y.startswith("20") else y
        return y, "Q" + q
    ym = re.search(r"25\d\d", hl)
    year = ym.group(0) if ym else (str(int(dt[:4]) + 543) if dt[:4].isdigit() else dt[:4])
    mq = re.search(r"ไตรมาส(?:ที่)?\s*([1-4])", hl)
    return year, ("Q" + mq.group(1) if mq else "Q?")


def _meta_path(p: Path) -> Path:
    return p.with_suffix(p.suffix + ".meta.json") if p.suffix else p / "_meta.json"


def write_meta(p: Path, **kw):
    try:
        _meta_path(p).write_text(json.dumps(kw, ensure_ascii=False, indent=1), encoding="utf-8")
    except Exception:
        pass


def read_meta(p: Path) -> dict:
    try:
        return json.loads(_meta_path(p).read_text(encoding="utf-8"))
    except Exception:
        return {}


def _strip_md_header(txt: str) -> str:
    """Remove the '# title / - Extracted Date / ---' header that extract_pdf_text puts on top of an .md."""
    if txt.startswith("# "):
        k = txt.find("\n---\n")
        if 0 <= k < 800:
            return txt[k + 5:].lstrip("\n")
    return txt


# ==========================================
# Combined files rebuilt from EVERYTHING on disk (v2)
# v1 wrote only the documents of the current run, so a --period run would have shrunk them.
# ==========================================

def _old_mda_headers(comb_path: Path) -> dict:
    """DATE/HEADLINE/SOURCE of each document in an existing combined_mda_all.md (for PDFs saved by v1)."""
    out = {}
    if not comb_path.exists():
        return out
    cur = None
    for ln in comb_path.read_text(encoding="utf-8", errors="replace").splitlines():
        if ln.startswith("# DOCUMENT:"):
            cur = ln.split(":", 1)[1].strip()
            out[cur] = {}
        elif cur and ln.startswith("- DATE:"):
            out[cur]["date"] = ln.split(":", 1)[1].strip()
        elif cur and ln.startswith("- HEADLINE:"):
            out[cur]["headline"] = ln.split(":", 1)[1].strip()
        elif cur and ln.startswith("- SOURCE:"):
            out[cur]["url"] = ln.split(":", 1)[1].strip()
        elif ln.strip() == "---":
            cur = None
    return out


def rebuild_combined_mda(base_dir: Path) -> Path:
    mda_dir = base_dir / "set" / "mda"
    comb_path = base_dir / "md" / "raw" / "combined_mda_all.md"
    old = _old_mda_headers(comb_path)
    docs = []
    for pdf in sorted(list(mda_dir.glob("MDA_*.pdf"))):
        if pdf.stem.endswith("_en"):
            continue                       # English MD&As go to md/mda only; extract_mda reads the Thai tables
        md = pdf.with_suffix(".md")
        meta = {**old.get(pdf.name, {}), **read_meta(pdf)}
        text = _strip_md_header(md.read_text(encoding="utf-8", errors="replace")) if md.exists() else ""
        docs.append((meta.get("date") or "", pdf.name, meta, text))
    if not docs:
        return comb_path
    docs.sort(key=lambda d: (d[0] or "9999", d[1]))
    with open(comb_path, "w", encoding="utf-8") as f:
        for date, name, meta, text in docs:
            f.write(f"\n# DOCUMENT: {name}\n- DATE: {date}\n- HEADLINE: {meta.get('headline', '')}\n- SOURCE: {meta.get('url', '')}\n\n---\n\n")
            f.write(text + "\n\n")
    print(f"  📦 combined_mda_all.md rebuilt from {len(docs)} MD&A files on disk", flush=True)
    return comb_path


def rebuild_combined_fs(base_dir: Path) -> Path:
    fs_dir = base_dir / "set" / "fs"
    comb_path = base_dir / "md" / "raw" / "combined_financial_all.md"
    folders = sorted([d for d in fs_dir.iterdir() if d.is_dir() and d.name.startswith("FS_")]) if fs_dir.exists() else []
    if not folders:
        return comb_path
    old_src = {}
    if comb_path.exists():
        cur = None
        for ln in comb_path.read_text(encoding="utf-8", errors="replace").splitlines():
            if ln.startswith("# PERIOD:"):
                cur = ln.split(":", 1)[1].strip()
            elif cur and ln.startswith("- SOURCE:"):
                old_src[cur] = ln.split(":", 1)[1].strip()
                cur = None
    with open(comb_path, "w", encoding="utf-8") as f:
        for d in folders:                       # names start with yyyymm, so this is chronological
            label = d.name[3:]
            url = read_meta(d).get("url") or old_src.get(label, "")
            f.write(f"\n# PERIOD: {label}\n- FOLDER: `{d.name}`\n- SOURCE: {url}\n\n---\n\n")
            for mf in sorted(d.glob("*.md")):
                f.write(f"\n## FILE: {mf.name}\n\n{mf.read_text(encoding='utf-8', errors='replace')}\n\n")
    print(f"  📦 combined_financial_all.md rebuilt from {len(folders)} SEC filings on disk", flush=True)
    return comb_path


def rebuild_combined_folders(base_dir: Path, sub: str, prefix: str, header: str, comb_name: str) -> Path:
    """FS2 / FS3: one block per folder, from everything on disk."""
    src = base_dir / "set" / sub
    comb_path = base_dir / "md" / "raw" / comb_name
    folders = sorted([d for d in src.iterdir() if d.is_dir() and d.name.startswith(prefix)]) if src.exists() else []
    if not folders:
        return comb_path
    with open(comb_path, "w", encoding="utf-8") as f:
        for d in folders:
            f.write(f"\n# {header}: `{d.name}`\n\n---\n\n")
            for mf in sorted(d.glob("*.md")):
                f.write(f"\n## FILE: {mf.name}\n\n{mf.read_text(encoding='utf-8', errors='replace')}\n\n")
    return comb_path


def rebuild_combined_oppday(base_dir: Path) -> Path:
    opp_dir = base_dir / "set" / "oppday"
    comb_path = base_dir / "md" / "raw" / "combined_oppday_all.md"
    links = {}
    lf = base_dir / "set" / "notebooklm" / "youtube_links_for_notebooklm.txt"
    if lf.exists():
        for ln in lf.read_text(encoding="utf-8").splitlines():
            m = re.search(r"^(\S+)\s*\|\s*Year\s*(\d{4})\s*Q(\d)\s*:\s*(\S+)", ln)
            if m:
                links[(m.group(2), m.group(3))] = (m.group(1), m.group(4))
    best = {}
    for md in sorted(opp_dir.glob("oppday_*.md")) if opp_dir.exists() else []:
        m = re.match(r"oppday_(\d{4})_Q(\d)_(\d+)(_en)?\.md$", md.name)
        if not m:
            continue
        key = (m.group(1), m.group(2))
        size = len(_strip_md_header(md.read_text(encoding="utf-8", errors="replace")).strip())
        score = (1 if (m.group(4) and size > 500) else 0, size)       # v2: English deck first when it has text
        if key not in best or score > best[key][0]:
            best[key] = (score, md)
    items = []
    for (y, q), (_, md) in best.items():
        date, yt = links.get((y, q), ("", "-"))
        items.append((date, y, q, md))
    if not items:
        return comb_path
    with open(comb_path, "w", encoding="utf-8") as f:
        for date, y, q, md in sorted(items, key=lambda x: (x[0] or "", x[1], x[2])):
            date_, yt = links.get((y, q), ("", "-"))
            f.write(f"\n# EVENT: Opportunity Day Year {y} Q{q}\n- DATE: {date_}\n- SLIDES: {md.with_suffix('.pdf').name}\n- YOUTUBE: {yt}\n\n---\n\n")
            f.write(_strip_md_header(md.read_text(encoding="utf-8", errors="replace")) + "\n\n")
    return comb_path


def merge_youtube_links(base_dir: Path, records: list):
    """Keep every link already in the file and add/replace the ones found now (v1 overwrote the file)."""
    lf = base_dir / "set" / "notebooklm" / "youtube_links_for_notebooklm.txt"
    lines = {}
    if lf.exists():
        for ln in lf.read_text(encoding="utf-8").splitlines():
            m = re.search(r"Year\s*(\d{4})\s*Q(\d)", ln)
            if m:
                lines[(m.group(1), m.group(2))] = ln
    for r in records:
        if r.get("youtube"):
            lines[(str(r["year"]), str(r["quarter"]))] = f"{r['date']} | Year {r['year']} Q{r['quarter']} : {r['youtube']}"
    lf.parent.mkdir(parents=True, exist_ok=True)
    lf.write_text("\n".join(v for _, v in sorted(lines.items())) + ("\n" if lines else ""), encoding="utf-8")


# ==========================================
# Clean per-quarter MD&A (md/mda/) and the machine index (v2)
# ==========================================

ESG_WORDS = re.compile(r"ESG|ความยั่งยืน|CSR|สิ่งแวดล้อม|ความรับผิดชอบต่อสังคม|ก๊าซเรือนกระจก|คาร์บอน|GREEN|ธรรมาภิบาล|"
                       r"Sustainab|Social|Environment|Governance|ชุมชน|รางวัล|award", re.I)
FIN_WORDS = re.compile(r"รายได้|กำไร|ต้นทุน|ค่าใช้จ่าย|ล้านบาท|สินทรัพย์|หนี้สิน|กระแสเงินสด|revenue|profit|cost|expense|"
                       r"million|THB|Baht|assets|liabilit|cash flow|EBITDA|ร้อยละ|%", re.I)


def _is_esg_page(t: str) -> bool:
    """Drop a page only when it is clearly ESG/CSR: several ESG words and (almost) no financial wording."""
    esg = len(ESG_WORDS.findall(t))
    fin = len(FIN_WORDS.findall(t))
    return esg >= 3 and fin <= 1


def build_clean_mda(base_dir: Path) -> list:
    """md/mda/MDA_<BE>_Q<q>[_en].md from set/mda/*.md: Thai repaired, ESG/CSR-only pages removed."""
    src, dst = base_dir / "set" / "mda", base_dir / "md" / "mda"
    dst.mkdir(parents=True, exist_ok=True)
    out = []
    old_hdr = _old_mda_headers(base_dir / "md" / "raw" / "combined_mda_all.md")
    for md in sorted(src.glob("MDA_*.md")) if src.exists() else []:
        m = re.match(r"MDA_Year(\d{4})_Q([1-4])(_edit)?(_en)?\.md$", md.name)
        if not m:
            continue
        be_y, q, edit, en = m.group(1), m.group(2), m.group(3) or "", m.group(4) or ""
        raw = md.read_text(encoding="utf-8", errors="replace")
        quality = (re.search(r"\*\*Quality\*\*:\s*(\w+)", raw) or [None, None])[1]
        body = _strip_md_header(raw)
        body, _ = fix_thai_text(body)                      # also repairs .md files written by v1
        parts = re.split(r"<!-- page (\d+) -->\n?", body)
        pages = [(int(parts[i]), parts[i + 1]) for i in range(1, len(parts) - 1, 2)] if len(parts) > 1 else [(1, body)]
        kept, dropped = [], []
        for no, t in pages:
            (dropped if _is_esg_page(t) else kept).append((no, t))
        text = "\n".join(t.strip() for _, t in kept).strip()
        if not quality:
            quality = "scanned" if len(text) < 200 else "ok"
        meta = {**old_hdr.get(md.with_suffix(".pdf").name, {}), **read_meta(md.with_suffix(".pdf"))}
        name = "MDA_%s_Q%s%s%s.md" % (be_y, q, edit, en)
        hdr = [f"# MD&A {be_y} Q{q}{' (English)' if en else ''}{' (แก้ไข)' if edit else ''}",
               f"- source: set/mda/{md.with_suffix('.pdf').name}" + (f" | {meta.get('url')}" if meta.get("url") else ""),
               f"- released: {meta.get('date', '-')} | quality: {quality} | pages kept {len(kept)}/{len(pages)}"
               + (f" | ESG/CSR pages removed: {', '.join(str(n) for n, _ in dropped)}" if dropped else ""),
               ""]
        if quality == "scanned" and len(text) < 200:
            hdr.append("> ⚠️ Scanned PDF without a text layer. Run: fetch_set.py <T> --rebuild-md --ocr")
        (dst / name).write_text("\n".join(hdr) + "\n" + text + "\n", encoding="utf-8")
        out.append({"file": name, "period": "%sQ%s" % (be_y, q), "lang": "en" if en else "th", "edit": bool(edit),
                    "quality": quality, "chars": len(text), "pages": len(pages), "esg_pages_removed": [n for n, _ in dropped]})
    return out


def write_index(symbol: str, base_dir: Path, mda_clean: list = None) -> Path:
    """md/index.json: per quarter, which documents exist and how good they are. Skills read this first."""
    idx = {"symbol": symbol, "generated": datetime.now().isoformat(timespec="seconds"), "quarters": {}, "annual": {}, "files": {}}
    Q = idx["quarters"]

    def slot(per):
        return Q.setdefault(per, {})
    for d in sorted((base_dir / "set" / "fs").glob("FS_*")) if (base_dir / "set" / "fs").exists() else []:
        per = sec_zip_period("/" + d.name[3:9] + "/")
        if per:
            k = "%dQ%d" % (per[0] + 543, per[1])
            slot(k)["sec_fs"] = d.name
    for d in sorted((base_dir / "set" / "fs2").glob("FS2_Year*")) if (base_dir / "set" / "fs2").exists() else []:
        m = re.search(r"FS2_Year(\d{4})_(Q[1-4])", d.name)
        if m:
            slot("%s%s" % (m.group(1), m.group(2)))["fs2"] = d.name
    for d in sorted((base_dir / "set" / "fs3").glob("FS3_Year*")) if (base_dir / "set" / "fs3").exists() else []:
        m = re.search(r"FS3_Year(\d{4})", d.name)
        if m:
            idx["annual"].setdefault(m.group(1), {})["fs3"] = d.name
    for r in mda_clean if mda_clean is not None else build_clean_mda(base_dir):
        slot(r["period"])["mda_" + r["lang"]] = {"file": "md/mda/" + r["file"], "quality": r["quality"], "chars": r["chars"],
                                                  "tokens_est": int(r["chars"] / (1.3 if r["lang"] == "th" else 4)),
                                                  "esg_pages_removed": r["esg_pages_removed"]}
    for md in sorted((base_dir / "set" / "oppday").glob("oppday_*.md")) if (base_dir / "set" / "oppday").exists() else []:
        m = re.match(r"oppday_(\d{4})_Q(\d)_\d+(_en)?\.md$", md.name)
        if m:
            slot("%dQ%s" % (int(m.group(1)) + 543, m.group(2)))["oppday_slides_en" if m.group(3) else "oppday_slides"] = "set/oppday/" + md.name
    selp = base_dir / "set" / "annual-report" / "_selection.json"
    if selp.exists():
        try:
            sj = json.loads(selp.read_text(encoding="utf-8"))
            if sj.get("selected"):
                idx["annual_report"] = {"file": "md/raw/combined_annual_report_all.md", "fiscal_year_be": sj["selected"]["fy_be"],
                                        "lang": sj["selected"]["lang"], "pages_kept": sj.get("kept"), "pages": sj.get("pages"),
                                        "chars": sj.get("chars"), "archive": "md/raw/combined_annual_report_archive.md",
                                        "all_documents": [{k: d[k] for k in ("file", "kind", "lang", "fy_be")} for d in sj.get("documents", [])]}
        except Exception:
            pass
    for md in sorted((base_dir / "set" / "oppday_t").glob("oppday_*.md")) if (base_dir / "set" / "oppday_t").exists() else []:
        m = re.match(r"oppday_(\d{4})_Q(\d)_", md.name)
        if m:
            slot("%dQ%s" % (int(m.group(1)) + 543, m.group(2)))["oppday_transcript"] = "set/oppday_t/" + md.name
    idx["quarters"] = dict(sorted(Q.items()))
    complete = [k for k, v in idx["quarters"].items() if "sec_fs" in v or "fs2" in v]
    idx["latest_quarter_with_statements"] = complete[-1] if complete else None
    for f in sorted((base_dir / "md" / "raw").glob("*.md")) if (base_dir / "md" / "raw").exists() else []:
        idx["files"]["md/raw/" + f.name] = f.stat().st_size
    for f in sorted((base_dir / "md" / "factsheets").glob("*")) if (base_dir / "md" / "factsheets").exists() else []:
        idx["files"]["md/factsheets/" + f.name] = f.stat().st_size
    p = base_dir / "md" / "index.json"
    p.write_text(json.dumps(idx, ensure_ascii=False, indent=1), encoding="utf-8")
    return p


def rebuild_md(symbol: str, base_dir: Path, ocr: bool = False, only_period=None):
    """--rebuild-md: re-extract the MD&A PDFs already on disk (Thai repair, scanned detection, optional OCR)
    and rebuild combined_mda_all.md, md/mda/, index.json. No network."""
    mda_dir = base_dir / "set" / "mda"
    print("\n" + "=" * 70, flush=True)
    print(f"🔧 [rebuild-md] re-extracting MD&A PDFs on disk{' with OCR' if ocr else ''}: {symbol}", flush=True)
    print("=" * 70, flush=True)
    stats = {}
    for pdf in sorted(mda_dir.glob("MDA_*.pdf")) if mda_dir.exists() else []:
        if only_period and mda_name_period(pdf.name) != only_period:
            continue
        md = pdf.with_suffix(".md")
        old = md.read_text(encoding="utf-8", errors="replace") if md.exists() else ""
        title = (old.splitlines()[0][2:] if old.startswith("# ") else pdf.stem)
        extract_pdf_text(pdf, md, title=title, ocr=ocr)
        inf = PDF_INFO.get(str(md), {})
        stats[inf.get("quality", "?")] = stats.get(inf.get("quality", "?"), 0) + 1
        print(f"  {pdf.name}: {inf.get('quality')} pages {inf.get('pages')} scanned {inf.get('scanned_pages')} "
              f"OCR {inf.get('ocr_pages')} Thai fixes {inf.get('thai_fixes')}", flush=True)
    rebuild_combined_mda(base_dir)
    clean = build_clean_mda(base_dir)
    write_index(symbol, base_dir, clean)
    print(f"  ✅ md/mda/: {len(clean)} files | quality: {stats}", flush=True)
    if stats.get("scanned") and not ocr:
        print(f"  💡 {stats['scanned']} scanned MD&A(s) have no text. Add --ocr (needs tesseract-ocr + tesseract-ocr-tha).", flush=True)
    return clean


# ==========================================
# Annual report (56-1 One Report): one lean file instead of every year x language (v2)
# ==========================================

def _thai_ratio(t: str) -> float:
    th = sum(1 for c in t if "ก" <= c <= "๎")
    la = sum(1 for c in t if "a" <= c.lower() <= "z")
    return th / max(1, th + la)


def classify_annual_doc(md: Path) -> dict:
    """kind (one_report / esg / structure / other), lang (th/en) and fiscal year (BE) of an annual-report .md."""
    t = md.read_text(encoding="utf-8", errors="replace")
    head = re.sub(r"\s+", " ", _strip_md_header(t)[:6000])
    name = md.stem.upper()
    if "ESG" in name or re.search(r"sustainability report|รายงานความยั่งยืน|รายงานการพัฒนาอย่างยั่งยืน", head[:1500], re.I):
        kind = "esg"
    elif "STRUCTURE" in name:
        kind = "structure"
    elif re.search(r"56-1|one report|annual report|รายงานประจำปี|แบบแสดงรายการข้อมูลประจำปี", head, re.I):
        kind = "one_report"
    elif re.search(r"56-1|one\s*report|annual\s*report|รายงาน\s*ประจ\S{0,3}\s*ป", re.sub(r"\s+", " ", t[:80000]), re.I):
        kind = "one_report"        # v3: cover page is a picture; the title only appears further in
    else:
        kind = "other"
    lang = "th" if _thai_ratio(t[:200000]) > 0.3 else "en"
    fy = None
    m = re.search(r"(?:รายงานประจำปี|one report|annual report|sustainability report|รายงานความยั่งยืน)\s*(?:ปี\s*)?(25[5-9]\d|20[1-4]\d)", head, re.I)
    if m:
        fy = int(m.group(1))
    else:
        cnt = {}
        for y in re.findall(r"\b(25[5-9]\d|20[1-4]\d)\b", t[:20000]):
            cnt[int(y)] = cnt.get(int(y), 0) + 1
        if cnt:
            fy = max(cnt, key=cnt.get)
    if fy and fy < 2400:
        fy += 543
    return {"file": md.name, "kind": kind, "lang": lang, "fy_be": fy, "chars": len(t)}


def build_annual_combined(base_dir: Path, lang_pref: str = "th", full: bool = False) -> dict:
    """combined_annual_report_all.md = the LATEST One Report only (English when published, else Thai), Part 1
    (business & performance) without ESG/CSR-only pages. Part 2 (governance) and Part 3 (financial statements,
    already in combined_fs3_all.md) are left out unless full=True. Every other document goes to
    combined_annual_report_archive.md, so nothing is lost."""
    src = base_dir / "set" / "annual-report"
    raw = base_dir / "md" / "raw"
    mds = sorted(f for f in src.glob("*.md") if not f.name.startswith("combined_")) if src.exists() else []
    if not mds:
        return {}
    docs = [classify_annual_doc(m) for m in mds]
    ors = [d for d in docs if d["kind"] == "one_report" and d["fy_be"]]
    sel = None
    if ors:
        latest = max(d["fy_be"] for d in ors)
        cands = [d for d in ors if d["fy_be"] == latest]
        # v4: preferred language first, then a report whose PDF really is in that language (a ".._2" copy may be)
        cands.sort(key=lambda d: (d["lang"] != lang_pref, -d["chars"]))
        sel = cands[0]
        for d in cands:
            pdf_ = next((p for p in src.iterdir() if p.stem == Path(d["file"]).stem and p.suffix.lower() == ".pdf"), None)
            if d["lang"] != sel["lang"]:
                break
            if pdf_ is None:
                continue
            pl = "th" if _thai_ratio("".join(extract_pdf_pages(pdf_)[0][:40])) > 0.3 else "en"
            if pl == d["lang"]:
                sel = d
                break
            print(f"  ⚠ {pdf_.name}: PDF is '{pl}' but {d['file']} is '{d['lang']}' — skipped (rename the PDF to an ...E... name)", flush=True)
    info = {"documents": docs, "selected": sel, "full": full}
    if sel:
        md = src / sel["file"]
        pdf = next((p for p in src.iterdir() if p.stem == md.stem and p.suffix.lower() == ".pdf"), None)
        pages = None
        if pdf:                                  # v4 (16/10/2569): the PDF must be in the same language as the .md —
            pp = extract_pdf_pages(pdf)[0]        # EKH ONE_REPORT_EKHT_Y2568.PDF was the ENGLISH report under a "T" name
            plang = "th" if _thai_ratio("".join(pp)[:200000]) > 0.3 else "en"
            if plang == sel["lang"]:
                pages = pp
            else:
                print(f"  ⚠ {pdf.name}: PDF is '{plang}' but {md.name} is '{sel['lang']}' — using the .md text "
                      f"(rename the PDF, e.g. to an ...E... name, to keep them apart)", flush=True)
        if pages is None:
            pages = re.split(r"<!-- page \d+ -->\n?", _strip_md_header(md.read_text(encoding="utf-8", errors="replace")))
        has_parts = any("#MARKER:PART_" in p for p in pages)
        kept, dropped_esg, dropped_part = [], 0, 0
        for i, p in enumerate(pages, 1):
            m = re.search(r"#MARKER:PART_(\d)", p)
            part = int(m.group(1)) if m else (0 if not has_parts else None)
            if part is None and kept:
                part = kept[-1][1]
            if not full and has_parts and part is not None and part >= 2:
                dropped_part += 1
                continue
            if not full and _is_esg_page(p):
                dropped_esg += 1
                continue
            kept.append((i, part or 0, p))
        text = "\n".join("<!-- page %d -->\n%s" % (i, p.strip()) for i, _, p in kept)
        with open(raw / "combined_annual_report_all.md", "w", encoding="utf-8") as f:
            f.write(f"\n# DOCUMENT: {md.stem}\n- FISCAL YEAR (BE): {sel['fy_be']} | LANGUAGE: {sel['lang']}\n"
                    f"- KEPT: {len(kept)}/{len(pages)} pages"
                    + ("" if full else f" | removed ESG/CSR-only pages: {dropped_esg} | removed Part 2-3 (governance, financial statements): {dropped_part}")
                    + "\n- OTHER YEARS / LANGUAGES / ESG REPORTS: md/raw/combined_annual_report_archive.md\n\n---\n\n")
            f.write(text + "\n")
        info.update({"pages": len(pages), "kept": len(kept), "esg_removed": dropped_esg, "part23_removed": dropped_part,
                     "chars": len(text)})
    with open(raw / "combined_annual_report_archive.md", "w", encoding="utf-8") as f:
        for d in sorted(docs, key=lambda d: (d["kind"], d["fy_be"] or 0, d["lang"])):
            if sel and d["file"] == sel["file"] and not full:
                pass                                   # the full text of the selected report is kept here too
            f.write(f"\n# DOCUMENT: {Path(d['file']).stem}\n- KIND: {d['kind']} | FISCAL YEAR (BE): {d['fy_be']} | LANGUAGE: {d['lang']}\n\n---\n\n")
            f.write(_strip_md_header((src / d["file"]).read_text(encoding="utf-8", errors="replace")) + "\n\n")
    (src / "_selection.json").write_text(json.dumps(info, ensure_ascii=False, indent=1), encoding="utf-8")
    if sel:
        print(f"  📦 combined_annual_report_all.md: One Report ปี {sel['fy_be']} ({sel['lang']}), {info['kept']}/{info['pages']} หน้า "
              f"(~{info['chars']:,} ตัวอักษร) | ฉบับอื่นทั้งหมด -> combined_annual_report_archive.md", flush=True)
        if lang_pref == "en" and sel["lang"] != "en":
            print("  💡 ไม่พบ One Report ภาษาอังกฤษของปีล่าสุด — ใช้ฉบับภาษาไทย", flush=True)
    return info

# ==========================================
# 1. SEC & SET Financial Statements
# ==========================================

def run_financial_statements(symbol: str, base_dir: Path, periods: int = 20, period=None, since=None) -> list:
    import zipfile
    print("\n" + "=" * 70, flush=True)
    print(f"📊 [1/9] ดึงงบการเงิน (FS) ย้อนหลัง {periods} งวด: {symbol}", flush=True)
    print("=" * 70, flush=True)
    fs_dir = base_dir / "set" / "fs"
    tmp_dir = base_dir / "set" / "tmp"

    if sec_idisc_skipped():
        print(f"  ⏭️ skip_sec_idisc = true in config.json -> ข้าม SEC iDisc (ใช้งบ/MD&A จากข่าว SET)", flush=True)
        return []
    pw_state = {}

    def sec_get(url, timeout=60):
        """urllib first; SEC iDisc answers 403 to Python clients (seen 2026-11-14), so fall back to a real browser
        request (Playwright). The error is printed, never swallowed."""
        try:
            return http_get(url, headers={"User-Agent": SEC_UA}, timeout=timeout)
        except Exception as e1:
            err = e1
        try:
            if "ctx" not in pw_state:
                from playwright.sync_api import sync_playwright
                pw_state["pw"] = sync_playwright().start()
                pw_state["br"] = pw_state["pw"].chromium.launch(headless=True, args=["--no-sandbox"])
                pw_state["ctx"] = pw_state["br"].new_context(user_agent=USER_AGENT)
                print(f"  ℹ️ SEC iDisc ปฏิเสธ urllib ({err!r}) -> ใช้ browser แทน", flush=True)
            r = pw_state["ctx"].request.get(url, timeout=timeout * 1000)
            if not r.ok:
                raise RuntimeError(f"HTTP {r.status}")
            return r.body()
        except Exception as e2:
            raise RuntimeError(f"urllib: {err!r}; browser: {e2!r}")

    try:
        try:
            html = sec_get(INDEX_FS.format(sym=symbol)).decode("utf-8", "ignore")
        except Exception as e:
            if "403" in str(e):   # SEC bot detection: not retried (polite fetch); FS2 / MD&A from SET news carry on
                print(f"  {SEC403_TAG} SEC iDisc ปฏิเสธ (HTTP 403) - ข้ามไป ใช้งบ/MD&A จากข่าว SET แทน: {e}", flush=True)
            else:
                print(f"  ❌ ดึงรายการงบจาก SEC iDisc ไม่ได้: {e}", flush=True)
            return []
        return _run_fs_downloads(symbol, base_dir, periods, period, html, sec_get, fs_dir, tmp_dir, since)
    finally:
        for k in ("br", "pw"):
            try:
                pw_state[k].close() if k == "br" else pw_state[k].stop()
            except Exception:
                pass


def _run_fs_downloads(symbol, base_dir, periods, period, html, sec_get, fs_dir, tmp_dir, since=None):
    import zipfile
    ids = re.findall(r"FILEID=([^\"'&<>\s]+\.zip)", html)
    zips = list(dict.fromkeys(ids))
    if not zips:
        return []

    if period:
        zips = [z for z in zips if sec_zip_period(z) == period]
        print(f"  🎯 --period {period_label(period)}: {len(zips)} SEC filing(s) match", flush=True)
        if not zips:
            print("  ⏳ ยังไม่พบงบของงวดนี้ใน SEC iDisc (ยังไม่ประกาศ?)", flush=True)
            return []
    else:
        zips = zips[:periods]
        if since:       # --quick: SEC paths are .../yyyymm/..., so filter by filing month (may include a few days before the cutoff)
            cut = (since.year, since.month)
            zips = [z for z in zips
                    if (mm := re.search(r"/(\d{4})(\d{2})/", "/" + z)) and (int(mm.group(1)), int(mm.group(2))) >= cut]
            print(f"  ⚡ --quick: {len(zips)} SEC filing(s) since {since:%Y-%m}", flush=True)

    downloaded = []
    for fid in zips:
        m = re.search(r"/(\d{6})/([^/]+)\.zip$", fid)
        label = f"{m.group(1)}_{m.group(2)[:20]}" if m else re.sub(r"\W+", "_", fid)[-30:]
        dest = fs_dir / f"FS_{label}"
        dest.mkdir(parents=True, exist_ok=True)
        url = SEC_DOWNLOAD.format(fid=fid)

        try:
            blob = sec_get(url)
            zpath = tmp_dir / f"temp_{label}.zip"
            zpath.write_bytes(blob)
            with zipfile.ZipFile(zpath) as z:
                z.extractall(dest)
            zpath.unlink(missing_ok=True)
            convert_fs_folder(dest)
            write_meta(dest, url=url, fid=fid)
            files = [p.name for p in dest.iterdir() if not p.name.endswith((".md", ".json"))]
            print(f"  ✅ บันทึก FS_{label} ({len(blob)//1024} KB) -> {', '.join(files)}", flush=True)
            if period and not verify_fs_period(dest, period):
                print(f"  ⚠️ FS_{label}: ไม่พบวันที่สิ้นงวด {period_end(period):%d/%m/%Y} ในงบ — ตรวจสอบว่าเป็นงบงวดที่ต้องการ", flush=True)
            downloaded.append({"label": label, "folder": dest.name, "url": url, "size": len(blob), "files": files})
        except Exception as e:
            print(f"  ❌ FS_{label}: {e}", flush=True)

    if downloaded:
        rebuild_combined_fs(base_dir)     # v2: from all filings on disk, not only this run

    return downloaded


def combine_fs(base_dir: Path, records: list = None) -> Path:
    fs_dir = base_dir / "set" / "fs"
    raw_dir = base_dir / "md" / "raw"
    comb_path = raw_dir / "combined_financial_all.md"

    if records:
        records_chrono = list(reversed(records))
        with open(comb_path, "w", encoding="utf-8") as f:
            for r in records_chrono:
                f.write(f"\n# PERIOD: {r['label']}\n- FOLDER: `{r['folder']}`\n- SOURCE: {r['url']}\n\n---\n\n")
                for mf in sorted((fs_dir / r["folder"]).glob("*.md")):
                    f.write(f"\n## FILE: {mf.name}\n\n{mf.read_text(encoding='utf-8', errors='replace')}\n\n")
    return comb_path


def parse_mda_name(headline: str, dt_str: str) -> str:
    ym = re.search(r"25\d\d", headline)
    year = ym.group(0) if ym else (str(int(dt_str[:4]) + 543) if dt_str[:4].isdigit() else dt_str[:4])

    # annual first (2026-11-26): a March year end says "ประจำปี สิ้นสุดวันที่ 31 มี.ค." and must not become Q1
    if any(k in headline for k in ["ประจำปี", "งวดปี"]) and not re.search(r"ไตรมาส(ที่)?\s*[1-3]", headline):
        q = "Q4"
    elif any(k in headline for k in ["ไตรมาสที่ 1", "ไตรมาส 1", "31 มี.ค."]):
        q = "Q1"
    elif any(k in headline for k in ["ไตรมาสที่ 2", "ไตรมาส 2", "30 มิ.ย."]):
        q = "Q2"
    elif any(k in headline for k in ["ไตรมาสที่ 3", "ไตรมาส 3", "30 ก.ย."]):
        q = "Q3"
    elif any(k in headline for k in ["ไตรมาสที่ 4", "ไตรมาส 4", "ประจำปี", "งวดปี", "31 ธ.ค."]):
        q = "Q4"
    else:
        q = "Q"

    edit = "_edit" if "แก้ไข" in headline else ""
    return f"MDA_Year{year}_{q}{edit}"


def parse_mda_name_en(headline: str, dt_str: str):
    """English SET headline -> MDA_Year<BE>_Q<q>_en, or None when it is not an MD&A."""
    if not re.search(r"management.{0,4}s? discussion|MD&A|explanation and analysis|analysis of (the )?operating results", headline, re.I):
        return None
    ym = re.search(r"(20\d\d|25\d\d)", headline)
    y = int(ym.group(1)) if ym else int(dt_str[:4])
    y = y + 543 if y < 2400 else y
    mq = re.search(r"(?:quarter|Q)\s*([1-4])\b", headline, re.I)
    if mq:
        q = mq.group(1)
    elif re.search(r"year|annual|31 Dec", headline, re.I):
        q = "4"
    else:
        return None
    return f"MDA_Year{y}_Q{q}{'_edit' if re.search(r'amend|revis', headline, re.I) else ''}_en"


def run_mda_and_news(symbol: str, base_dir: Path, years: int = 5, headless: bool = True, period=None, lang: str = "both") -> tuple:
    print("\n" + "=" * 70, flush=True)
    print(f"📑 [2/9] ดึงเอกสาร MD&A และข่าว SET ย้อนหลัง {years} ปี: {symbol}", flush=True)
    print("=" * 70, flush=True)
    from playwright.sync_api import sync_playwright

    mda_dir = base_dir / "set" / "mda"
    news_dir = base_dir / "set" / "news"
    tmp_dir = base_dir / "set" / "tmp"

    now = datetime.now()
    start_date = now - timedelta(days=years * 365 + 45)
    if period:     # only the news released after this quarter ended (filings come 45-90 days later)
        start_date = period_end(period)
        now = min(now, period_end(period) + timedelta(days=150))
    to_date_str = now.strftime("%d/%m/%Y")
    from_date_str = start_date.strftime("%d/%m/%Y")

    api_news_url = f"https://www.set.or.th/api/set/news/search?symbol={symbol}&fromDate={from_date_str.replace('/', '%2F')}&toDate={to_date_str.replace('/', '%2F')}&keyword=&lang=th"
    quote_news_url = f"https://www.set.or.th/th/market/product/stock/quote/{symbol}/news"

    captured_news = []
    downloaded_records = []

    with sync_playwright() as p:
        browser = p.chromium.launch(headless=headless, args=['--disable-blink-features=AutomationControlled', '--no-sandbox'])
        context = browser.new_context(user_agent=USER_AGENT, viewport={'width': 1920, 'height': 1080}, accept_downloads=True)
        page = context.new_page()

        def on_response(res):
            if "news/search" in res.url:
                try:
                    captured_news.extend(res.json().get("newsInfoList", []))
                except Exception:
                    pass
        page.on("response", on_response)

        try:
            page.goto(quote_news_url, wait_until="networkidle", timeout=30000)
            page.wait_for_timeout(2000)
        except Exception:
            pass

        if not captured_news:
            try:
                res = context.request.get(api_news_url, headers={"Referer": quote_news_url})
                captured_news = res.json().get("newsInfoList", [])
            except Exception:
                pass

        # v3: the quote page only loads its own default window (~5 years). When more years are asked for,
        # walk the news API backwards one year at a time until start_date (or until SET returns nothing).
        if not period and captured_news:
            try:
                oldest = min(datetime.strptime(x.get("datetime", "")[:10], "%Y-%m-%d") for x in captured_news if x.get("datetime"))
            except ValueError:
                oldest = now
            end = oldest - timedelta(days=1)
            empty_runs = 0
            while end > start_date and empty_runs < 2:
                beg = max(start_date, end - timedelta(days=364))
                url = (f"https://www.set.or.th/api/set/news/search?symbol={symbol}"
                       f"&fromDate={beg.strftime('%d/%m/%Y').replace('/', '%2F')}"
                       f"&toDate={end.strftime('%d/%m/%Y').replace('/', '%2F')}&keyword=&lang=th")
                got = []
                try:
                    res = context.request.get(url, headers={"Referer": quote_news_url})
                    got = res.json().get("newsInfoList", []) or []
                except Exception as e:
                    print(f"  ⚠️ ข่าวช่วง {beg:%d/%m/%Y}-{end:%d/%m/%Y}: {e}", flush=True)
                print(f"  📰 ข่าวย้อนหลัง {beg:%d/%m/%Y} - {end:%d/%m/%Y}: {len(got)} รายการ", flush=True)
                empty_runs = empty_runs + 1 if not got else 0
                captured_news.extend(got)
                end = beg - timedelta(days=1)
                page.wait_for_timeout(800)
            seen = set()
            captured_news = [x for x in captured_news if not (x.get("id") in seen or seen.add(x.get("id")))]
            print(f"  📰 รวมข่าวทั้งหมด {len(captured_news)} รายการ ตั้งแต่ "
                  f"{min(x.get('datetime', '')[:10] for x in captured_news)}", flush=True)

        if captured_news:
            # v2: merge with the list already on disk so a --period run does not shrink it
            nj = news_dir / f"{symbol}_news_list.json"
            merged = {}
            try:
                for it in json.loads(nj.read_text(encoding="utf-8")) if nj.exists() else []:
                    merged[it.get("id")] = it
            except Exception:
                pass
            for it in captured_news:
                merged[it.get("id")] = it
            all_news = sorted(merged.values(), key=lambda x: x.get("datetime", ""), reverse=True)
            nj.write_text(json.dumps(all_news, ensure_ascii=False, indent=2), encoding="utf-8")

        mda_keywords = [
            "คำอธิบายและวิเคราะห์ของฝ่ายจัดการ",
            "ชี้แจงผลการดำเนินงาน",
            "คำอธิบายของฝ่ายจัดการ",
            "รายงานผลการดำเนินงาน",
            "MD&A"
        ]

        mda_items = []
        for it in captured_news:
            hl = it.get("headline", "")
            tag = (it.get("tag") or "").lower()
            if any(k in hl for k in mda_keywords) or (tag == "mda"):
                mda_items.append(it)

        mda_links = []
        for it in mda_items:
            detail_url = f"https://www.set.or.th/th/market/news-and-alert/newsdetails?id={it['id']}&symbol={symbol}"
            try:
                res = context.request.get(detail_url, headers={"Referer": quote_news_url})
                links = re.findall(r"https?://weblink\.set\.or\.th/dat/news/[^\s\"\'<>]+\.pdf", res.text())
                if links:
                    mda_links.append((it["id"], it["datetime"][:10], it["headline"], links[0]))
            except Exception:
                pass

        if period:
            mda_links = [x for x in mda_links if mda_name_period(parse_mda_name(x[2], x[1])) == period]
            print(f"  🎯 --period {period_label(period)}: {len(mda_links)} Thai MD&A document(s)", flush=True)
        if lang in ("en", "both"):
            mda_links_en = _find_mda_en(symbol, context, from_date_str, to_date_str, period)
        else:
            mda_links_en = []
        if lang == "en":
            mda_links = []

        for idx, (news_id, dt, hl, pdf_url) in enumerate(mda_links + mda_links_en):
            base_name = parse_mda_name_en(hl, dt) if (news_id, dt, hl, pdf_url) in mda_links_en else parse_mda_name(hl, dt)
            pdf_path = mda_dir / f"{base_name}.pdf"
            md_path = mda_dir / f"{base_name}.md"
            body = b""
            try:
                resp = context.request.get(pdf_url, headers={"Referer": "https://www.set.or.th/"})
                if resp.body().startswith(b"%PDF"):
                    body = resp.body()
            except Exception:
                pass

            if not body:
                try:
                    with page.expect_download(timeout=10000) as download_info:
                        page.goto(pdf_url)
                    dl = download_info.value
                    temp_p = tmp_dir / f"tmp_{news_id}.pdf"
                    dl.save_as(str(temp_p))
                    body = temp_p.read_bytes()
                    temp_p.unlink(missing_ok=True)
                except Exception:
                    pass

            if body.startswith(b"%PDF"):
                pdf_path.write_bytes(body)
                write_meta(pdf_path, date=dt, headline=hl, url=pdf_url, news_id=news_id)
                full_txt = extract_pdf_text(body, md_path, title=f"{hl} ({dt})")
                q_ = PDF_INFO.get(str(md_path), {}).get("quality", "")
                print(f"  [{idx+1}/{len(mda_links) + len(mda_links_en)}] ✅ {pdf_path.name} -> {md_path.name} ({q_})", flush=True)
                downloaded_records.append({"date": dt, "headline": hl, "pdf": pdf_path.name, "md": md_path.name, "url": pdf_url, "text": full_txt})

        browser.close()

    if downloaded_records:
        rebuild_combined_mda(base_dir)    # v2: from all MD&A files on disk, not only this run

    return downloaded_records, captured_news


def _find_mda_en(symbol: str, context, from_date_str: str, to_date_str: str, period=None) -> list:
    """English MD&A links from the English SET news feed: [(news_id, date, headline, pdf_url)]."""
    url = (f"https://www.set.or.th/api/set/news/search?symbol={symbol}&fromDate={from_date_str.replace('/', '%2F')}"
           f"&toDate={to_date_str.replace('/', '%2F')}&keyword=&lang=en")
    ref = f"https://www.set.or.th/en/market/product/stock/quote/{symbol}/news"
    try:
        items = context.request.get(url, headers={"Referer": ref}).json().get("newsInfoList", [])
    except Exception:
        items = []
    out = []
    for it in items:
        hl, dt = it.get("headline", ""), (it.get("datetime") or "")[:10]
        name = parse_mda_name_en(hl, dt)
        if not name or (period and mda_name_period(name) != period):
            continue
        detail = f"https://www.set.or.th/en/market/news-and-alert/newsdetails?id={it['id']}&symbol={symbol}"
        try:
            links = re.findall(r"https?://weblink\.set\.or\.th/dat/news/[^\s\"\'<>]+\.pdf", context.request.get(detail, headers={"Referer": ref}).text())
            if links:
                out.append((it["id"], dt, hl, links[0]))
        except Exception:
            pass
    print(f"  🌐 English MD&A found: {len(out)}" + ("" if out else " (บริษัทอาจไม่ได้เผยแพร่ฉบับภาษาอังกฤษ)"), flush=True)
    return out


def combine_mda(base_dir: Path, records: list = None) -> Path:
    mda_dir = base_dir / "set" / "mda"
    raw_dir = base_dir / "md" / "raw"
    comb_path = raw_dir / "combined_mda_all.md"

    if records:
        records_chrono = sorted(records, key=lambda r: r["date"])
        with open(comb_path, "w", encoding="utf-8") as f:
            for r in records_chrono:
                f.write(f"\n# DOCUMENT: {r['pdf']}\n- DATE: {r['date']}\n- HEADLINE: {r['headline']}\n- SOURCE: {r['url']}\n\n---\n\n")
                f.write(r["text"] + "\n\n")
    return comb_path


def run_fs2(symbol: str, base_dir: Path, quarters: int = 2, headless: bool = True, captured_news: list = None, period=None) -> list:
    import zipfile
    print("\n" + "=" * 70, flush=True)
    print(f"📊 [3/9] ดึงงบการเงินจากข่าว SET (FS2) ย้อนหลัง {quarters} ไตรมาส: {symbol}", flush=True)
    print("=" * 70, flush=True)
    from playwright.sync_api import sync_playwright

    fs2_dir = base_dir / "set" / "fs2"
    tmp_dir = base_dir / "set" / "tmp"
    news_dir = base_dir / "set" / "news"

    news_list = captured_news
    if not news_list:
        news_json = news_dir / f"{symbol}_news_list.json"
        if news_json.exists():
            news_list = json.loads(news_json.read_text(encoding="utf-8"))

    quote_news_url = f"https://www.set.or.th/th/market/product/stock/quote/{symbol}/news"

    with sync_playwright() as p:
        browser = p.chromium.launch(headless=headless, args=['--disable-blink-features=AutomationControlled', '--no-sandbox'])
        context = browser.new_context(user_agent=USER_AGENT, viewport={'width': 1920, 'height': 1080}, accept_downloads=True)
        page = context.new_page()

        fs2_items = [
            i for i in (news_list or [])
            if "งบการเงิน ไตรมาสที่" in i.get("headline", "")
            or (
                "งบการเงิน" in i.get("headline", "")
                and "ไตรมาส" in i.get("headline", "")
                and i.get("tag") == "financial-statement"
            )
        ]
        fs2_items.sort(key=lambda x: x.get("datetime", ""), reverse=True)
        if period:
            want = ("%d" % (period[0] + 543), "Q%d" % period[1])
            target_items = [i for i in fs2_items if fs2_quarter_from_headline(i.get("headline", ""), i.get("datetime", "")[:10]) == want]
            print(f"  🎯 --period {period_label(period)}: {len(target_items)} FS2 item(s)", flush=True)
        else:
            target_items = fs2_items[:quarters]

        downloaded_records = []
        for idx, it in enumerate(target_items):
            news_id = it["id"]
            dt = it.get("datetime", "")[:10]
            hl = it.get("headline", "")
            year, q = fs2_quarter_from_headline(hl, dt)      # v2 fix: v1 read the year's digits
            label = f"FS2_Year{year}_{q}"
            dest = fs2_dir / label
            dest.mkdir(parents=True, exist_ok=True)

            detail_url = f"https://www.set.or.th/th/market/news-and-alert/newsdetails?id={news_id}&symbol={symbol}"
            links = []
            try:
                res = context.request.get(detail_url, headers={"Referer": quote_news_url})
                links = re.findall(r"https?://weblink\.set\.or\.th/dat/news/[^\s\"\'<>]+", res.text())
            except Exception:
                pass

            if not links:
                continue

            dl_url = links[0]
            body = b""
            try:
                resp = context.request.get(dl_url, headers={"Referer": "https://www.set.or.th/"})
                body = resp.body()
            except Exception:
                pass

            if body and len(body) > 1000:
                if body.startswith(b"PK") or dl_url.lower().endswith(".zip"):
                    zpath = tmp_dir / f"temp_fs2_{news_id}.zip"
                    zpath.write_bytes(body)
                    try:
                        with zipfile.ZipFile(zpath) as z:
                            z.extractall(dest)
                        zpath.unlink(missing_ok=True)
                        convert_fs_folder(dest)
                        for p_pdf in list(dest.glob("*.pdf")) + list(dest.glob("*.PDF")):
                            extract_pdf_text(p_pdf, dest / f"{p_pdf.stem}.md", title=f"SET News FS2 {label}")
                        downloaded_records.append({"label": label, "folder": dest.name, "headline": hl, "date": dt, "url": dl_url, "size": len(body)})
                    except Exception:
                        pass
                elif body.startswith(b"%PDF") or dl_url.lower().endswith(".pdf"):
                    pdf_path = dest / f"{label}.pdf"
                    md_path = dest / f"{label}.md"
                    pdf_path.write_bytes(body)
                    extract_pdf_text(body, md_path, title=f"SET News FS2 {label}")
                    downloaded_records.append({"label": label, "folder": dest.name, "headline": hl, "date": dt, "url": dl_url, "size": len(body)})

        browser.close()

    if downloaded_records:
        rebuild_combined_folders(base_dir, "fs2", "FS2_", "QUARTER / FOLDER", "combined_fs2_all.md")
    return downloaded_records


def run_fs3(symbol: str, base_dir: Path, years: int = 5, headless: bool = True, captured_news: list = None, period=None) -> list:
    import zipfile
    print("\n" + "=" * 70, flush=True)
    print(f"📊 [4/9] ดึงงบการเงินจากข่าว SET (FS3) ย้อนหลัง {years} ปี (งบการเงิน ประจำปี): {symbol}", flush=True)
    print("=" * 70, flush=True)
    from playwright.sync_api import sync_playwright

    fs3_dir = base_dir / "set" / "fs3"
    tmp_dir = base_dir / "set" / "tmp"
    news_dir = base_dir / "set" / "news"

    news_list = captured_news
    if not news_list:
        news_json = news_dir / f"{symbol}_news_list.json"
        if news_json.exists():
            news_list = json.loads(news_json.read_text(encoding="utf-8"))

    quote_news_url = f"https://www.set.or.th/th/market/product/stock/quote/{symbol}/news"

    with sync_playwright() as p:
        browser = p.chromium.launch(headless=headless, args=['--disable-blink-features=AutomationControlled', '--no-sandbox'])
        context = browser.new_context(user_agent=USER_AGENT, viewport={'width': 1920, 'height': 1080}, accept_downloads=True)
        page = context.new_page()

        fs3_items = [
            i for i in (news_list or [])
            if "งบการเงิน ประจำปี" in i.get("headline", "")
            or (
                "งบการเงิน" in i.get("headline", "")
                and "ประจำปี" in i.get("headline", "")
                and i.get("tag") == "financial-statement"
            )
        ]
        fs3_items.sort(key=lambda x: x.get("datetime", ""), reverse=True)
        if period:
            be = str(period[0] + 543)
            target_items = [i for i in fs3_items if be in i.get("headline", "")]
            print(f"  🎯 --period {period_label(period)}: {len(target_items)} annual FS item(s)", flush=True)
        else:
            target_items = fs3_items[:years]

        downloaded_records = []
        for idx, it in enumerate(target_items):
            news_id = it["id"]
            dt = it.get("datetime", "")[:10]
            hl = it.get("headline", "")
            ym = re.search(r"25\d\d", hl)
            year = ym.group(0) if ym else (str(int(dt[:4]) + 543) if dt[:4].isdigit() else dt[:4])
            label = f"FS3_Year{year}_Annual"
            dest = fs3_dir / label
            dest.mkdir(parents=True, exist_ok=True)

            detail_url = f"https://www.set.or.th/th/market/news-and-alert/newsdetails?id={news_id}&symbol={symbol}"
            links = []
            try:
                res = context.request.get(detail_url, headers={"Referer": quote_news_url})
                links = re.findall(r"https?://weblink\.set\.or\.th/dat/news/[^\s\"\'<>]+", res.text())
            except Exception:
                pass

            if not links:
                continue

            dl_url = links[0]
            body = b""
            try:
                resp = context.request.get(dl_url, headers={"Referer": "https://www.set.or.th/"})
                body = resp.body()
            except Exception:
                pass

            if body and len(body) > 1000:
                if body.startswith(b"PK") or dl_url.lower().endswith(".zip"):
                    zpath = tmp_dir / f"temp_fs3_{news_id}.zip"
                    zpath.write_bytes(body)
                    try:
                        with zipfile.ZipFile(zpath) as z:
                            z.extractall(dest)
                        zpath.unlink(missing_ok=True)
                        convert_fs_folder(dest)
                        for p_pdf in list(dest.glob("*.pdf")) + list(dest.glob("*.PDF")):
                            extract_pdf_text(p_pdf, dest / f"{p_pdf.stem}.md", title=f"SET News FS3 {label}")
                        print(f"  [{idx+1}/{len(target_items)}] ✅ บันทึก {label} ({len(body)//1024:,} KB)", flush=True)
                        downloaded_records.append({"label": label, "folder": dest.name, "headline": hl, "date": dt, "url": dl_url, "size": len(body)})
                    except Exception:
                        pass
                elif body.startswith(b"%PDF") or dl_url.lower().endswith(".pdf"):
                    pdf_path = dest / f"{label}.pdf"
                    md_path = dest / f"{label}.md"
                    pdf_path.write_bytes(body)
                    extract_pdf_text(body, md_path, title=f"SET News FS3 {label}")
                    print(f"  [{idx+1}/{len(target_items)}] ✅ บันทึก {label}.pdf -> {md_path.name}", flush=True)
                    downloaded_records.append({"label": label, "folder": dest.name, "headline": hl, "date": dt, "url": dl_url, "size": len(body)})

        browser.close()

    if downloaded_records:
        comb_path = rebuild_combined_folders(base_dir, "fs3", "FS3_", "ANNUAL / FOLDER", "combined_fs3_all.md")
        print(f"  📦 รวมไฟล์งบการเงินประจำปี FS3 สำเร็จ: {comb_path.relative_to(base_dir)}", flush=True)
    return downloaded_records


# ==========================================
# 4. Form 56-1 One Report (Robust Scraper)
# ==========================================

# ---------- v3: One Report naming (fiscal year BE, no overwrite) ----------
# Thai PDFs often lose vowels/tone marks ("รายงานประจำป 2564", "รายงาน ประจ าปี"), so the patterns are loose.
_FY_TITLE = [
    re.compile(r"รายงาน\s*ประจ\S{0,3}\s*ป\S{0,2}\s*(25[4-9]\d)"),
    re.compile(r"สิ้นสุด\S{0,6}\s*31\s*ธ\S{0,8}\s*(25[4-9]\d)"),
    re.compile(r"fiscal\s*year\s*end(?:ed|ing)?\s*(?:31\s*december|december\s*31,?)\s*(20[0-4]\d)", re.I),
    re.compile(r"(?:annual\s*report|one\s*report|annual)\s*(20[0-4]\d|25[4-9]\d)", re.I),
]
_FY_BS = re.compile(r"(?:31\s*ธ\S{0,8}\s*(25[4-9]\d)|December\s*31,?\s*(20[0-4]\d)|31\s*December\s*(20[0-4]\d))", re.I)


def _be(y: int) -> int:
    return y + 543 if y < 2400 else y


def annual_fiscal_year(text: str):
    """-> (fiscal year BE, strength). 2 = title on the first pages or a clear balance-sheet date majority,
    1 = a few balance-sheet dates only, 0 = nothing found."""
    head = re.sub(r"\s+", " ", _strip_md_header(text)[:8000])
    for rx in _FY_TITLE:
        m = rx.search(head)
        if m:
            return _be(int(m.group(1))), 2
    cnt = {}
    for a, b, c in _FY_BS.findall(text):
        y = _be(int(a or b or c))
        cnt[y] = cnt.get(y, 0) + 1
    if not cnt:
        return None, 0
    top = max(cnt, key=lambda k: (cnt[k], k))
    return top, (2 if cnt[top] >= 3 else 1)


def _same_file(a: Path, b: Path) -> bool:
    try:
        return a.stat().st_size == b.stat().st_size and a.read_bytes() == b.read_bytes()
    except OSError:
        return False


def _name_hint(stem: str, symbol: str, legacy: bool):
    """Fiscal year (BE) suggested by the file name, or None."""
    m = re.search(r"(20[0-4]\d)[01]\d[0-3]\d\d{6}$", stem)          # SET/SEC upload stamp 20190319160132 = published
    if m:
        return _be(int(m.group(1))) - 1
    m = re.search(r"_Y(\d{4})", stem)
    if m:
        y = int(m.group(1))
        if y < 2400:
            return y + 543                                         # _Y2024 = fiscal year in CE
        if legacy and re.fullmatch(r"ONE_REPORT_%sT_Y\d{4}" % re.escape(symbol.upper()), stem.upper()):
            return y - 1                                           # v1/v2 zip names used the year PUBLISHED
        return y
    return None


def normalize_annual_names(dest_dir: Path, symbol: str, hints: dict = None, dry: bool = False) -> list:
    """Rename every One Report / annual report in set/annual-report to <PREFIX>_<SYM><T|E>_Y<fiscal year BE>.PDF
    (+ its .md). PREFIX is E_ONE_REPORT when the file already used it, else ONE_REPORT. The year is read from the
    text (title on the first pages, else balance-sheet dates); the file name is only a fallback. An identical copy
    is moved to set/annual-report/_duplicates/ (nothing is deleted). Needs the .md files (run after extraction)."""
    if not dest_dir.exists():
        return []
    sym = symbol.upper()
    hints = {str(k): v for k, v in (hints or {}).items()}
    marker = dest_dir / ".naming_v3"
    legacy = not marker.exists()
    plan = []
    for pdf in sorted(p for p in dest_dir.iterdir() if p.is_file() and p.suffix.lower() == ".pdf"):
        md = pdf.with_suffix(".md")
        if not md.exists():
            continue
        info = classify_annual_doc(md)
        if info["kind"] != "one_report":
            continue
        fy, strength = annual_fiscal_year(md.read_text(encoding="utf-8", errors="replace"))
        hint = hints.get(str(pdf)) or _name_hint(re.sub(r"__dl\d+$", "", pdf.stem), sym, legacy)
        how = "text"
        if strength < 2:
            if hint:
                fy, how = hint, "file name"
            elif fy:
                how = "text (weak)"
        if not fy:
            print(f"  ⚠️ {pdf.name}: หาปีงบไม่ได้ — คงชื่อเดิม", flush=True)
            continue
        prefix = "E_ONE_REPORT" if pdf.stem.upper().startswith("E_ONE_REPORT") else "ONE_REPORT"
        lang = "T" if info["lang"] == "th" else "E"
        plan.append([pdf, f"{prefix}_{sym}{lang}_Y{fy}", how])

    # resolve clashes: identical file -> _duplicates, different file with the same name -> _2, _3 ...
    taken, final = {}, []
    for pdf, stem, how in sorted(plan, key=lambda x: (x[1] != x[0].stem, x[0].name)):   # files already right first
        if stem in taken:
            if _same_file(taken[stem], pdf):
                final.append((pdf, None, how))
                continue
            k = 2
            while f"{stem}_{k}" in taken:
                k += 1
            stem = f"{stem}_{k}"
        others = [q for q in dest_dir.iterdir() if q.is_file() and q.stem == stem and q.suffix.lower() == ".pdf"
                  and q not in [x[0] for x in plan]]
        if others:                                                  # a non-report file already owns the name
            stem = stem + "_2"
        taken[stem] = pdf
        final.append((pdf, stem, how))

    moves = [(pdf, stem, how) for pdf, stem, how in final if stem != pdf.stem]
    for pdf, stem, how in moves:
        print(f"  🏷️ {'[dry-run] ' if dry else ''}{pdf.name} -> "
              f"{(stem + pdf.suffix.upper()) if stem else '_duplicates/ (ซ้ำกับไฟล์อื่น)'}  [ปีจาก {how}]", flush=True)
    if dry:
        return moves
    staged = []
    for i, (pdf, stem, how) in enumerate(moves):                    # phase 1: temp names (no chain clashes)
        tmp = pdf.with_name(f"__ren{i}{pdf.suffix}")
        os.replace(pdf, tmp)
        if pdf.with_suffix(".md").exists():
            os.replace(pdf.with_suffix(".md"), tmp.with_suffix(".md"))
        staged.append((tmp, pdf, stem))
    for tmp, orig, stem in staged:                                  # phase 2: final names
        if stem is None:
            dup = dest_dir / "_duplicates"
            dup.mkdir(exist_ok=True)
            dst = dup / orig.name
        else:
            dst = dest_dir / (stem + orig.suffix.upper())
        os.replace(tmp, dst)
        if tmp.with_suffix(".md").exists():
            os.replace(tmp.with_suffix(".md"), dst.with_suffix(".md"))
    marker.write_text("One Report files named by fiscal year (fetch_set v3)\n", encoding="utf-8")
    return moves


def unpack_report_zips(dest_dir: Path, symbol: str) -> dict:
    """PDFs inside a .zip left in set/annual-report (by hand or by an older run): extract the ones not already on
    disk, then move the zip to _duplicates/ (nothing is deleted). -> {pdf path: fiscal-year hint}."""
    import zipfile
    hints = {}
    pdfs_on_disk = [q for q in dest_dir.iterdir() if q.is_file() and q.suffix.lower() == ".pdf"] if dest_dir.exists() else []
    for z in sorted(dest_dir.glob("*.zip")) if dest_dir.exists() else []:
        try:
            with zipfile.ZipFile(z) as zf:
                for info in zf.infolist():
                    if info.is_dir() or not info.filename.lower().endswith(".pdf"):
                        continue
                    data = zf.read(info.filename)
                    if any(q.stat().st_size == len(data) and q.read_bytes() == data for q in pdfs_on_disk):
                        print(f"  ⏭️ {z.name}: {Path(info.filename).name} มีอยู่แล้ว", flush=True)
                        continue
                    out = dest_dir / f"{Path(info.filename).stem}__dl{len(hints)}.PDF"
                    out.write_bytes(data)
                    pdfs_on_disk.append(out)
                    hints[str(out)] = _be(info.date_time[0]) - 1          # zip date = year published
                    print(f"  📦 {z.name}: {Path(info.filename).name} -> {out.name}", flush=True)
            dup = dest_dir / "_duplicates"
            dup.mkdir(exist_ok=True)
            os.replace(z, dup / z.name)
        except Exception as e:
            print(f"  ❌ {z.name}: {e}", flush=True)
    return hints


def run_reports(symbol: str, base_dir: Path, headless: bool = True, annual_lang: str = "th", annual_full: bool = False) -> list:
    import zipfile
    print("\n" + "=" * 70, flush=True)
    print(f"🏛️ [5/9] ดึงแบบ 56-1 One Report & ESG Report: {symbol}", flush=True)
    print("=" * 70, flush=True)
    from playwright.sync_api import sync_playwright

    dest_dir = base_dir / "set" / "annual-report"
    tmp_dir = base_dir / "set" / "tmp"
    raw_dir = base_dir / "md" / "raw"
    info_url = f"https://www.set.or.th/th/market/product/stock/quote/{symbol}/company-profile/information"

    all_downloads = []
    new_downloads = []          # v3: (pdf path, year hint BE) to be renamed by fiscal year

    with sync_playwright() as p:
        browser = p.chromium.launch(headless=headless, args=['--disable-blink-features=AutomationControlled', '--no-sandbox'])
        context = browser.new_context(user_agent=USER_AGENT, viewport={'width': 1920, 'height': 1080}, accept_downloads=True)
        page = context.new_page()

        try:
            page.goto(info_url, wait_until="networkidle", timeout=30000)
            page.wait_for_timeout(2500)
            anchors = page.query_selector_all("a[href*='.pdf'], a[href*='.zip']")
            for a in anchors:
                href = a.get_attribute("href") or ""
                txt = (a.inner_text() or "").strip().lower()
                if any(k in href.lower() or k in txt for k in ["one", "report", "56-1", "annual", "esg", "structure", "แบบ"]):
                    full_url = href if href.startswith("http") else f"https://www.set.or.th{href}"
                    all_downloads.append({'type': 'one_report', 'year': '', 'url': full_url})
        except Exception:
            pass

        headers_set = {'Referer': info_url}
        filing_dates = {}
        for lang_ in (["th", "en"] if annual_lang in ("en", "both") else ["th"]):     # v2: English reports too
            for ep, t in [("report/one", "one_report"), ("report/esg", "esg"), ("report/annual", "annual")]:
                try:
                    r = context.request.get(f"https://www.set.or.th/api/set/company/{symbol}/{ep}?lang={lang_}", headers=headers_set)
                    if r.ok:
                        for it in r.json():
                            if it.get('url'):
                                all_downloads.append({'type': t, 'year': it.get('year', ''), 'url': it['url'], 'lang': lang_})
                                # real filing date (SET receiveDate) -> sidecar read by migrate_thstock (owner 2026-11-14)
                                _y, _d = str(it.get('year') or ''), str(it.get('receiveDate') or '')[:10]
                                if _y.isdigit() and re.fullmatch(r"\d{4}-\d{2}-\d{2}", _d):
                                    filing_dates.setdefault(t, {}).setdefault(str(int(_y) + (543 if int(_y) < 2400 else 0)), _d)
                except Exception:
                    pass

        if not all_downloads and not sec_idisc_skipped():
            print("  🔍 กำลังค้นหาสำรองจาก SEC iDisc...", flush=True)
            try:
                idisc_url = INDEX_561.format(sym=symbol)
                page.goto(idisc_url, wait_until="domcontentloaded", timeout=20000)
                html_content = page.content()
                file_ids = re.findall(r"FILEID=([^\"\'&<>\s]+(?:\.zip|\.pdf)?)", html_content, re.IGNORECASE)
                for fid in list(dict.fromkeys(file_ids))[:5]:
                    dl_sec = SEC_DOWNLOAD.format(fid=fid) if "http" not in fid else SEC_DOWNLOAD.format(fid=fid.split("FILEID=")[-1])
                    all_downloads.append({"type": "one_report_sec", "year": "latest", "url": dl_sec})
            except Exception:
                pass

        unique_downloads = []
        seen_urls = set()
        for d in all_downloads:
            if d['url'] not in seen_urls:
                seen_urls.add(d['url'])
                unique_downloads.append(d)

        print(f"✅ พบรายงาน 56-1 / One Report: {len(unique_downloads)} รายการ", flush=True)

        for idx, item in enumerate(unique_downloads, start=1):
            url = item['url']
            url_name = Path(urllib.parse.urlparse(url).path).name
            ext = Path(url_name).suffix.lower()

            body = b""
            try:
                resp = context.request.get(url, headers={'Referer': info_url})
                if resp.ok and len(resp.body()) > 1000:
                    body = resp.body()
            except Exception:
                pass

            if not body or len(body) < 1000:
                try:
                    with page.expect_download(timeout=15000) as dl_info:
                        page.goto(url)
                    dl = dl_info.value
                    temp_dl = tmp_dir / f"tmp_rep_{idx}"
                    dl.save_as(str(temp_dl))
                    body = temp_dl.read_bytes()
                    temp_dl.unlink(missing_ok=True)
                except Exception:
                    pass

            if body and len(body) > 1000:
                is_pdf = body.startswith(b"%PDF") or ext == ".pdf"
                target_name = url_name if (ext in [".pdf", ".zip"] and url_name) else f"{symbol}_{item['type']}_{idx}.{'pdf' if is_pdf else 'zip'}"
                if is_pdf:
                    # v3: the SET file name has no year (E_ONE_REPORT_RJHT.PDF is the same name every year), so two
                    # years in one run overwrote each other. Skip a PDF we already have, else save under a temp name
                    # and rename it to _Y<fiscal year> after the text is extracted.
                    have = next((q for q in list(dest_dir.glob("*.pdf")) + list(dest_dir.glob("*.PDF"))
                                 if q.stat().st_size == len(body) and q.read_bytes() == body), None)
                    if have:
                        print(f"  ⏭️ มีอยู่แล้ว: {have.name}", flush=True)
                        continue
                    stem, sfx = Path(target_name).stem, Path(target_name).suffix or ".pdf"
                    dest_path = dest_dir / (f"{stem}__dl{idx}{sfx}" if item['type'] in ("one_report", "annual") else target_name)
                    y_hint = str(item.get('year') or '')
                    if y_hint.isdigit():
                        y_hint = int(y_hint) + (543 if int(y_hint) < 2400 else 0)
                        new_downloads.append((dest_path, y_hint))
                    else:
                        new_downloads.append((dest_path, None))
                else:
                    dest_path = tmp_dir / target_name
                dest_path.write_bytes(body)
                print(f"  ✅ บันทึกสำเร็จ: {dest_path.name} ({len(body)//1024:,} KB)", flush=True)

        browser.close()

    if filing_dates:
        try:        # merge into annual-report\_filing_dates.json  {"one_report": {"2568": "2026-03-13"}, "esg": {...}}
            fd_path = dest_dir / "_filing_dates.json"
            old = json.loads(fd_path.read_text(encoding="utf-8")) if fd_path.is_file() else {}
            for k, v in filing_dates.items():
                old.setdefault(k, {}).update(v)
            fd_path.write_text(json.dumps(old, ensure_ascii=False, indent=1, sort_keys=True), encoding="utf-8")
        except Exception as e:
            print(f"  ⚠️ เขียน _filing_dates.json ไม่สำเร็จ: {e}", flush=True)

    for zpath in sorted(list(tmp_dir.glob("*.zip")) + list(dest_dir.glob("*.zip"))):
        try:
            with zipfile.ZipFile(zpath, 'r') as zf:
                for info in zf.infolist():
                    if info.is_dir() or not info.filename.lower().endswith('.pdf'):
                        continue
                    fname = Path(info.filename).name
                    dt_year = info.date_time[0]
                    pub_be = dt_year + 543 if dt_year < 2500 else dt_year
                    data = zf.read(info.filename)
                    if any(q.stat().st_size == len(data) and q.read_bytes() == data
                           for q in list(dest_dir.glob("*.pdf")) + list(dest_dir.glob("*.PDF"))):
                        continue        # v3: already on disk (maybe under its fiscal-year name)
                    if 'onereport' in fname.lower():
                        # v3: the zip date is the year it was PUBLISHED; the real fiscal year is read from the text
                        t_path = dest_dir / f"ONE_REPORT_{symbol}T__dl{len(new_downloads)}.PDF"
                        new_downloads.append((t_path, pub_be - 1))
                    else:
                        t_path = dest_dir / fname
                    t_path.write_bytes(data)
            zpath.unlink(missing_ok=True)
        except Exception:
            pass

    for p in sorted(list(dest_dir.glob("*.pdf")) + list(dest_dir.glob("*.PDF"))):
        md_path = dest_dir / f"{p.stem}.md"
        if not md_path.exists():
            extract_pdf_text(p, md_path, title=p.stem)

    normalize_annual_names(dest_dir, symbol, hints={str(p): h for p, h in new_downloads if h})   # v3
    for pdf in sorted(list(dest_dir.glob("*__dl*.pdf")) + list(dest_dir.glob("*__dl*.PDF"))):
        md = pdf.with_suffix(".md")             # year unknown: drop the temp suffix if the plain name is free
        plain = pdf.with_name(re.sub(r"__dl\d+$", "", pdf.stem) + pdf.suffix)
        if not plain.exists():
            os.replace(pdf, plain)
            if md.exists():
                os.replace(md, plain.with_suffix(".md"))

    build_annual_combined(base_dir, lang_pref=annual_lang if annual_lang != "both" else "th", full=annual_full)   # v2

    return list(dest_dir.glob("*.pdf"))


# ==========================================
# 5. Opportunity Day & Transcripts
# ==========================================

def run_oppday(symbol: str, base_dir: Path, years: int = None, period=None, since=None) -> list:
    print("\n" + "=" * 70, flush=True)
    print(f"🎬 [6/9] ดึง Opportunity Day (PDF & YouTube Links): {symbol}", flush=True)
    print("=" * 70, flush=True)

    opp_dir = base_dir / "set" / "oppday"
    nb_dir = base_dir / "set" / "notebooklm"
    raw_dir = base_dir / "md" / "raw"

    list_url = f"https://www.set.or.th/api/set-content/company-oppday/{symbol}?status=ARCHIVE&lang=th"
    try:
        items = fetch_json(list_url, f"https://www.set.or.th/th/market/product/stock/quote/{symbol}/company-profile/oppday-company-snapshot")
    except Exception:
        return []

    if years and isinstance(items, list):
        items = [i for i in items if int(i.get("year") or 0) >= (datetime.now().year - years)]
    if period and isinstance(items, list):
        items = [i for i in items if int(i.get("year") or 0) in (period[0], period[0] + 543) and int(i.get("quarter") or 0) == period[1]]
        print(f"  🎯 --period {period_label(period)}: {len(items)} Opportunity Day event(s)", flush=True)

    if since and isinstance(items, list):          # --quick: only events on/after the cutoff date
        items = [i for i in items if (i.get("startDatetime") or "")[:10] >= since.strftime("%Y-%m-%d")]
        print(f"  ⚡ --quick: {len(items)} Opportunity Day event(s) since {since:%Y-%m-%d}", flush=True)

    en_urls = {}                                   # v2: English slide deck when the company uploads one
    try:
        for e in fetch_json(list_url.replace("lang=th", "lang=en"),
                            f"https://www.set.or.th/en/market/product/stock/quote/{symbol}/company-profile/oppday-company-snapshot") or []:
            if e.get("presentationUrl"):
                en_urls[e.get("id")] = e["presentationUrl"]
    except Exception:
        pass

    # event dates for the lake names (migrate_thstock.plan): slides are named by the EVENT date, not the PDF date
    ev_file = opp_dir / "events.json"
    try:
        ev_map = json.loads(ev_file.read_text(encoding="utf-8")) if ev_file.is_file() else {}
    except ValueError:
        ev_map = {}
    for it in (items if isinstance(items, list) else []):
        if it.get("id") and (it.get("startDatetime") or "")[:10]:
            ev_map[str(it["id"])] = {"date": it["startDatetime"][:10], "year": it.get("year"), "quarter": it.get("quarter")}
    if ev_map:
        opp_dir.mkdir(parents=True, exist_ok=True)
        ev_file.write_text(json.dumps(ev_map, ensure_ascii=False, indent=1, sort_keys=True), encoding="utf-8")

    records = []
    for it in (items or []):
        item_id = it.get("id")
        year = it.get("year")
        quarter = it.get("quarter")
        date_str = (it.get("startDatetime") or "")[:10]
        pres_url = it.get("presentationUrl")

        yt_url = None
        try:
            vdo = fetch_json(f"https://api.lcp.setgroup.or.th/api/v1/investor/vdo/{item_id}", "https://opportunity-day.setgroup.or.th/")
            raw_v = vdo.get("video_link", "") or vdo.get("image_path", "")
            m = re.search(r"(?:embed/|v=|vi/|live/|youtu\.be/)([a-zA-Z0-9_-]{11})", raw_v)
            if m:
                yt_url = f"https://youtu.be/{m.group(1)}"
        except Exception:
            pass

        filename, md_filename = None, None
        if pres_url:
            try:
                pdf_bytes = http_get(pres_url, headers={"Referer": "https://www.set.or.th/"})
                if pdf_bytes.startswith(b"%PDF"):
                    filename = f"oppday_{year}_Q{quarter}_{item_id}.pdf"
                    md_filename = f"oppday_{year}_Q{quarter}_{item_id}.md"
                    (opp_dir / filename).write_bytes(pdf_bytes)
                    extract_pdf_text(pdf_bytes, opp_dir / md_filename, title=f"Opportunity Day Presentation Year {year} Q{quarter}")
            except Exception:
                pass
        en_url = en_urls.get(item_id)
        if en_url and en_url != pres_url:
            try:
                pdf_en = http_get(en_url, headers={"Referer": "https://www.set.or.th/"})
                if pdf_en.startswith(b"%PDF"):
                    fn_en = f"oppday_{year}_Q{quarter}_{item_id}_en"
                    (opp_dir / f"{fn_en}.pdf").write_bytes(pdf_en)
                    extract_pdf_text(pdf_en, opp_dir / f"{fn_en}.md", title=f"Opportunity Day Presentation Year {year} Q{quarter} (English)")
                    print(f"  🌐 English slides: {fn_en}.pdf", flush=True)
            except Exception:
                pass

        records.append({
            "year": year,
            "quarter": quarter,
            "date": date_str,
            "file": filename,
            "md_file": md_filename,
            "youtube": yt_url
        })

    merge_youtube_links(base_dir, records)        # v2: keep links of earlier runs
    rebuild_combined_oppday(base_dir)             # v2: from all slide decks on disk
    return records


def download_subtitles_yt_dlp(url: str, output_template: str, cookie_file: str = None, target_dir: Path = None) -> bool:
    if target_dir is None:
        target_dir = Path(output_template).parent

    for lang in ["th", "en-orig", "en"]:
        for f in target_dir.glob("*.json3"):
            f.unlink(missing_ok=True)
        cmd = ["yt-dlp", "--skip-download", "--write-auto-subs", "--write-subs", "--sub-format", "json3", "--sub-langs", lang, "-o", output_template, url]
        if cookie_file and os.path.exists(cookie_file) and os.path.getsize(cookie_file) > 0:
            cmd.extend(["--cookies", cookie_file])
        else:
            cmd.extend(["--extractor-args", "youtube:player_client=android"])
        try:
            subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, check=True)
            if list(target_dir.glob("*.json3")):
                return True
        except subprocess.CalledProcessError:
            pass
    return False


def clean_sub_events(data: dict) -> list:
    results = []
    if 'events' in data:
        for event in data['events']:
            if 'segs' in event:
                text = "".join([seg.get('utf8', '') for seg in event['segs']]).strip()
                if text and text != '\n':
                    start_ms = event.get('tStartMs', 0)
                    start_sec = int(start_ms) / 1000
                    results.append({"timestamp": time.strftime('%H:%M:%S', time.gmtime(start_sec)), "text": text})
    return results


def run_transcripts_pipeline(stock_dir: Path, symbol: str, limit: int = None, overwrite: bool = False, cookie_file: str = "youtube_cookies.txt", since=None):
    print("\n" + "=" * 70, flush=True)
    print(f"🎙️ [7/9] สกัดบทถอดเสียง Opportunity Day (YouTube -> .md): {symbol}", flush=True)
    print("=" * 70, flush=True)

    links_file = stock_dir / "set" / "notebooklm" / "youtube_links_for_notebooklm.txt"
    if not links_file.exists():
        return False

    records = []
    with open(links_file, 'r', encoding='utf-8') as f:
        for line in f:
            clean = line.strip()
            if not clean or clean.startswith("#"):
                continue
            m_url = re.search(r'https?://[^\s]+', clean)
            if not m_url:
                continue
            url = m_url.group(0)
            m = re.search(r'(?:youtu\.be/|v=|embed/|live/|shorts/)([a-zA-Z0-9_-]{11})', url)
            vid = m.group(1) if m else ""
            m_meta = re.search(r'(\d{4}-\d{2}-\d{2})?\s*\|?\s*(?:Year\s*(\d{4}))?\s*Q(\d)', clean, re.IGNORECASE)
            records.append({
                "url": url,
                "video_id": vid,
                "date": m_meta.group(1) if m_meta else None,
                "year": m_meta.group(2) if m_meta else None,
                "quarter": m_meta.group(3) if m_meta else None
            })

    if since:       # --quick: only videos whose Oppday date is on/after the cutoff (undated lines are skipped)
        records = [r for r in records if r.get("date") and r["date"] >= since.strftime("%Y-%m-%d")]
        print(f"  ⚡ --quick: {len(records)} transcript(s) since {since:%Y-%m-%d}", flush=True)

    if limit and limit > 0:
        records = records[:limit]

    opp_t_dir = stock_dir / "set" / "oppday_t"
    raw_dir = stock_dir / "md" / "raw"
    tmp_dl_dir = opp_t_dir / "_raw_tmp"
    tmp_dl_dir.mkdir(parents=True, exist_ok=True)

    transcripts_parsed = []

    for rec in records:
        url = rec["url"]
        vid = rec["video_id"]
        date_str = rec.get("date") or "UNKNOWN_DATE"
        period_tag = f"{rec.get('year') or ''}_Q{rec.get('quarter') or ''}".strip("_")
        clean_filename = f"oppday_{period_tag}_{date_str}_{vid}.th_clean.md"
        dest_opp_t = opp_t_dir / clean_filename

        if dest_opp_t.exists() and not overwrite:
            try:
                content = dest_opp_t.read_text(encoding="utf-8")
                events = []
                for line in content.splitlines():
                    m_ev = re.match(r"^\[(\d{2}:\d{2}:\d{2})\]\s*(.+)$", line)
                    if m_ev:
                        events.append({"timestamp": m_ev.group(1), "text": m_ev.group(2)})
                transcripts_parsed.append({
                    "period": period_tag or date_str,
                    "date": date_str,
                    "url": url,
                    "events": events
                })
            except Exception:
                pass
            continue

        dl_template = str(tmp_dl_dir / "%(title)s.%(ext)s")
        ok = download_subtitles_yt_dlp(url, dl_template, cookie_file, target_dir=tmp_dl_dir)
        if not ok:
            continue

        json3_files = list(tmp_dl_dir.glob("*.json3"))
        if json3_files:
            try:
                with open(json3_files[0], 'r', encoding='utf-8') as f:
                    cleaned_events = clean_sub_events(json.load(f))
                
                md_lines = [
                    f"# Opportunity Day Transcript — {symbol} ({period_tag})",
                    f"- **Date**: {date_str}",
                    f"- **YouTube**: {url}",
                    "",
                    "---",
                    ""
                ]
                for ev in cleaned_events:
                    md_lines.append(f"[{ev.get('timestamp')}] {ev.get('text')}")
                dest_opp_t.write_text("\n".join(md_lines), encoding="utf-8")
                
                transcripts_parsed.append({
                    "period": period_tag or date_str,
                    "date": date_str,
                    "url": url,
                    "events": cleaned_events
                })
            except Exception:
                pass

    shutil.rmtree(tmp_dl_dir, ignore_errors=True)

    comb_trans_path = raw_dir / "combined_oppday_transcripts_all.md"
    with open(comb_trans_path, "w", encoding="utf-8") as f:
        for t in transcripts_parsed:
            f.write(f"\n# EVENT: OppDay Transcript {t['period']}\n- DATE: {t['date']}\n- YOUTUBE: {t['url']}\n\n---\n\n")
            for ev in t["events"]:
                f.write(f"[{ev.get('timestamp')}] {ev.get('text')}\n")
            f.write("\n\n")

    generate_oppday_guidance_tracker(symbol, stock_dir, transcripts_parsed)
    return True


def generate_oppday_guidance_tracker(symbol: str, base_dir: Path, transcripts: list):
    tracker_path = base_dir / "md" / "oppday_guidance_tracker.md"

    lines = [
        f"# Opportunity Day Guidance & Execution Tracker — {symbol}",
        f"**Tracking System**: Target vs. Actual Operational Milestones",
        f"- **Generated Date**: {datetime.now().strftime('%d/%m/%Y %H:%M')}",
        f"- **Reference Transcripts**: Archived under `md/raw/combined_oppday_transcripts_all.md`",
        "",
        "---",
        "",
        "## 🎯 สรุปเป้าหมายและการดำเนินงาน (Quarterly Management Guidance)",
        "",
        "| ไตรมาส (Quarter) | วันที่นำเสนอ | เป้าหมาย / Guidance ผู้บริหาร | แผน Capex / โครงการใหม่ | การประเมินผล (Beat/Miss/In-Line) |",
        "| :--- | :--- | :--- | :--- | :--- |"
    ]

    keywords = ["เป้า", "เติบโต", "growth", "revenue", "capex", "รายได้", "เตียง", "ขยาย", "ลงทุน", "margin", "กำไร"]

    for t in sorted(transcripts, key=lambda x: x.get("date") or "", reverse=True):
        period = t.get("period") or "-"
        dt = t.get("date") or "-"
        matched_sentences = []

        for ev in t.get("events", []):
            txt = ev.get("text", "")
            if any(k in txt.lower() for k in keywords) and len(txt) > 20:
                matched_sentences.append(txt)
                if len(matched_sentences) >= 3:
                    break

        guidance_extract = " ".join(matched_sentences[:2]).replace("|", "-") if matched_sentences else "ติดตามผลการดำเนินงานตามรอบบัญชี"
        lines.append(f"| **{period}** | {dt} | {guidance_extract[:180]}... | ตามแผนกลยุทธ์ | ยังไม่ประเมิน (ต้องเทียบกับผลจริง) |")

    lines.extend([
        "",
        "---",
        "",
        "> 💡 **Token Optimization Note**: เอกสารฉบับนี้สรุปใจความสำคัญของเป้าหมายผู้บริหาร ช่วยประหยัด Context Window ในการวิเคราะห์เปรียบเทียบผลประกอบการย้อนหลัง",
        ""
    ])

    tracker_path.write_text("\n".join(lines), encoding="utf-8")
    print(f"  ⭐ บันทึกสรุป Guidance Tracker: {tracker_path.relative_to(base_dir)} ({tracker_path.stat().st_size:,} bytes)", flush=True)


# ==========================================
# 6. JUMP+ Program Acquisition
# ==========================================

def run_jump_plus(symbol: str, base_dir: Path, headless: bool = True, skip_existing: bool = False) -> list:
    print("\n" + "=" * 70, flush=True)
    print(f"🚀 [8/9] ดึงข้อมูลโครงการ JUMP+ (Slides, Reports & Videos): {symbol}", flush=True)
    print("=" * 70, flush=True)

    jump_dir = base_dir / "set" / "jump-plus"
    raw_dir = base_dir / "md" / "raw"
    quote_jump_url = f"https://www.set.or.th/th/market/product/stock/quote/{symbol}/company-profile/jump-plus"
    from playwright.sync_api import sync_playwright

    downloaded_items = []

    with sync_playwright() as p:
        browser = p.chromium.launch(headless=headless, args=['--disable-blink-features=AutomationControlled', '--no-sandbox'])
        context = browser.new_context(user_agent=USER_AGENT, viewport={'width': 1920, 'height': 1080}, accept_downloads=True)
        page = context.new_page()

        try:
            page.goto(quote_jump_url, wait_until="networkidle", timeout=30000)
            page.wait_for_timeout(3000)
        except Exception:
            pass

        rows = page.query_selector_all("table tbody tr, .card-item, .table-row")
        dom_items = []
        for r in rows:
            text = r.inner_text().strip()
            if not text:
                continue
            pdf_url, vdo_url = None, None
            for a in r.query_selector_all("a"):
                href = a.get_attribute("href") or ""
                if not href:
                    continue
                if href.lower().endswith(".pdf") or "presentation" in href.lower():
                    pdf_url = href if href.startswith("http") else f"https://www.set.or.th{href}"
                elif "youtu" in href or "vdo" in href or "listed-company-presentation" in href:
                    vdo_url = href if href.startswith("http") else f"https://www.set.or.th{href}"
            dom_items.append({"text": text, "pdf_url": pdf_url, "vdo": vdo_url})

        page_html = page.content()
        raw_pdf_links = re.findall(r"https?://(?:weblink\.set\.or\.th|api\.lcp\.setgroup\.or\.th)[^\s\"\'<>]+\.pdf", page_html)
        all_pdfs = list(dict.fromkeys([d["pdf_url"] for d in dom_items if d["pdf_url"]] + raw_pdf_links))

        for idx, purl in enumerate(all_pdfs, start=1):
            fname = Path(urllib.parse.urlparse(purl).path).name
            fname = f"jump_{fname}" if fname.lower().endswith(".pdf") else f"jump_plus_slide_{idx}.pdf"
            dest_pdf = jump_dir / fname
            dest_md = jump_dir / f"{dest_pdf.stem}.md"
            if skip_existing and dest_pdf.exists():      # --quick: JUMP+ has no dates, so fetch only what is new
                continue

            try:
                resp = context.request.get(purl, headers={'Referer': quote_jump_url})
                body = resp.body()
                if body.startswith(b"%PDF"):
                    dest_pdf.write_bytes(body)
                    extract_pdf_text(body, dest_md, title=f"JUMP+ Document {fname}")
                    downloaded_items.append({"file": fname, "md": dest_md.name, "url": purl})
            except Exception:
                pass

        browser.close()

    comb_jump = raw_dir / "combined_jumpplus_all.md"
    md_files = sorted(list(jump_dir.glob("*.md")))
    if md_files:
        with open(comb_jump, "w", encoding="utf-8") as f:
            for mf in md_files:
                f.write(f"\n# DOCUMENT: {mf.name}\n\n---\n\n")
                f.write(mf.read_text(encoding="utf-8", errors="replace") + "\n\n")

    return downloaded_items


# ==========================================
# 7. Factsheets (SET & Jitta)
# ==========================================

def fetch_single_set_factsheet(symbol: str, dest_dir: Path, page, force: bool = False) -> tuple:
    sym = symbol.strip().upper()
    if sym in RESERVED_NAMES:
        return None, None, "reserved"

    md_path = dest_dir / f"factsheet_set_{sym}.md"

    if not force and md_path.exists() and md_path.stat().st_size > 200:
        return None, md_path, "skipped"

    urls_map = {k: v.format(sym=sym) for k, v in SET_API_TEMPLATES.items()}
    captured = page.evaluate("""async (m) => {
        const results = {};
        const promises = Object.entries(m).map(async ([k, u]) => {
            try {
                const r = await fetch(u);
                if (r.ok) results[k] = await r.json();
            } catch (e) {}
        });
        await Promise.all(promises);
        return results;
    }""", urls_map)

    if not captured or not captured.get("overview"):
        return None, None, "not_found"

    out_json = {
        "symbol": sym,
        "source": "set.or.th",
        "fetch_timestamp": time.strftime("%Y-%m-%dT%H:%M:%S+07:00"),
        "data": captured
    }
    
    raw_cache = dest_dir.parent / "raw"
    (raw_cache / f"_cache_factsheet_set_{sym}.json").write_text(json.dumps(out_json, ensure_ascii=False, indent=2), encoding="utf-8")
    # v2: the finance-sheet and snapshot skills read the price from here
    (dest_dir / f"factsheet_set_{sym}.json").write_text(json.dumps(out_json, ensure_ascii=False, indent=2), encoding="utf-8")
    md_path.write_text(generate_set_markdown(sym, out_json), encoding="utf-8")
    return None, md_path, "success"


def generate_set_markdown(symbol: str, data_dict: dict) -> str:
    sym = symbol.upper()
    d = data_dict.get("data", {})
    overview = d.get("overview", {}) or {}
    trading_list = d.get("trading_stat", []) or []
    latest_trade = trading_list[0] if trading_list and isinstance(trading_list, list) else {}

    price = latest_trade.get("close")
    market_cap = latest_trade.get("marketCap")
    pe = latest_trade.get("pe")
    pbv = latest_trade.get("pbv")
    d_yield = latest_trade.get("dividendYield")

    lines = [
        f"# ข้อมูลสรุปข้อสนเทศบริษัทจดทะเบียน (SET Factsheet) — {sym}",
        f"**{overview.get('name') or sym}** | ตลาด: {overview.get('market', 'SET')} | หมวดธุรกิจ: {overview.get('sectorName', '-')}\n",
        "---",
        "",
        "## 📌 สรุปภาวะตลาดและการซื้อขาย",
        f"- **ราคาล่าสุด**: `฿{price:.2f}`" if isinstance(price, (int, float)) else "- **ราคาล่าสุด**: `-`",
        f"- **Market Cap**: `{market_cap/1000000:,.2f} ล้านบาท`" if isinstance(market_cap, (int, float)) else "- **Market Cap**: `-`",
        f"- **P/E**: `{pe}` เท่า | **P/BV**: `{pbv}` เท่า | **Dividend Yield**: `{d_yield}%`",
        "",
        "---",
        "",
        "## 📊 ผลประกอบการสำคัญ (Company Highlights)",
        ""
    ]

    fin_list = d.get("company_highlights_financial", []) or []
    if fin_list and isinstance(fin_list, list):
        col_headers = [f"{item.get('year')} ({item.get('quarter', '')})" for item in fin_list]
        lines.append("| รายการบัญชี (ล้านบาท) | " + " | ".join(col_headers) + " |")
        lines.append("|:---| " + " | ".join(["---:"] * len(fin_list)) + " |")

        metrics = [
            ("สินทรัพย์รวม (Total Assets)", "totalAsset", True),
            ("หนี้สินรวม (Total Liabilities)", "totalLiability", True),
            ("ส่วนของผู้ถือหุ้น (Equity)", "equity", True),
            ("รายได้รวม (Total Revenue)", "totalRevenue", True),
            ("กำไรสุทธิ (Net Profit)", "netProfit", True),
            ("กำไรต่อหุ้น (EPS - บาท)", "eps", False),
            ("ROA (%)", "roa", False),
            ("ROE (%)", "roe", False),
            ("อัตรากำไรสุทธิ (NPM %)", "netProfitMargin", False),
            ("หนี้สินต่อทุน (D/E Ratio)", "deRatio", False)
        ]
        for label, key, is_amount in metrics:
            row_vals = []
            for item in fin_list:
                val = item.get(key)
                if val is None:
                    row_vals.append("-")
                elif isinstance(val, (int, float)):
                    row_vals.append(f"{val:,.2f}" if is_amount else (f"{val:.2f}%" if "%" in label else f"{val:.2f}"))
                else:
                    row_vals.append(str(val))
            lines.append(f"| **{label}** | " + " | ".join(row_vals) + " |")
        lines.append("")

    return "\n".join(lines)


def fetch_and_save_jitta(symbol: str, dest_dir: Path, session: requests.Session = None, force: bool = False) -> tuple:
    sym = symbol.strip().upper()
    if sym in RESERVED_NAMES:
        return None, None

    md_path = dest_dir / f"factsheet_jitta_{sym}.md"

    if not force and md_path.exists() and md_path.stat().st_size > 200:
        return None, md_path

    if session is None:
        session = requests.Session()
        session.headers.update({"User-Agent": USER_AGENT})

    url = f"https://www.jitta.com/stock/bkk:{sym.lower()}/factsheet"
    state = None
    try:
        resp = session.get(url, timeout=20)
        if resp.status_code == 200:
            m = re.search(r'window\.__APOLLO_STATE__\s*=\s*(\{.*?\});\s*(?:window\.|<\/script>)', resp.text, re.DOTALL)
            if m:
                state = json.loads(m.group(1))
    except Exception:
        pass

    if not state:
        return None, None

    apollo_data = state.get("apollo", {}).get("data", {}) if isinstance(state, dict) else {}
    stock_key = f"StockBKK:{sym}"
    stock_obj = apollo_data.get(stock_key, {})

    price = None
    price_ref = stock_obj.get("price")
    if isinstance(price_ref, dict) and "id" in price_ref:
        p_latest = apollo_data.get(price_ref["id"], {}).get("latest")
        if isinstance(p_latest, dict) and "id" in p_latest:
            price = apollo_data.get(p_latest["id"], {}).get("close")

    jitta_score = apollo_data.get(f"${stock_key}.jitta.intel.score({{\"limit\":40,\"sort\":\"DESC\"}}).last", {}).get("value")
    jitta_line = apollo_data.get(f"${stock_key}.jitta.intel.line({{\"limit\":120,\"sort\":\"DESC\"}}).last", {}).get("value")

    factsheet_rows = []
    annual_years_set = set()
    for k, v in apollo_data.items():
        if isinstance(v, dict) and v.get("__typename") == "FactsheetData":
            metric_name = v.get("name")
            if not metric_name:
                continue
            annual_dict, quarterly_dict = {}, {}
            for key_, refs in v.items():
                if not isinstance(refs, list):
                    continue
                is_fiscal, is_quarter = key_.startswith("fiscal"), key_.startswith("quarter")
                if not (is_fiscal or is_quarter):
                    continue
                for f_ref in refs:
                    f_id = f_ref.get("id") if isinstance(f_ref, dict) else None
                    val_obj = apollo_data.get(f_id, f_ref if isinstance(f_ref, dict) else {}) if f_id else (f_ref if isinstance(f_ref, dict) else {})
                    if not isinstance(val_obj, dict) or "value" not in val_obj:
                        continue
                    if is_fiscal:
                        yr = str(val_obj.get("year") or val_obj.get("id"))
                        annual_dict[yr] = val_obj.get("value")
                        annual_years_set.add(yr)
                    else:
                        # v2: quarterly values (the finance-sheet uses them for DPS, shares and early quarters)
                        y_, q_ = val_obj.get("year"), val_obj.get("quarter")
                        if not (y_ and q_):
                            mq = re.search(r"(\d{4})\D{0,3}Q?([1-4])\b", str(val_obj.get("id") or f_id or ""))
                            y_, q_ = (mq.group(1), mq.group(2)) if mq else (None, None)
                        if y_ and q_:
                            quarterly_dict["%sQ%s" % (y_, q_)] = val_obj.get("value")
            factsheet_rows.append({"metric": metric_name, "annual": annual_dict, "quarterly": quarterly_dict})

    payload = {
        "symbol": sym,
        "name": stock_obj.get("name") or sym,
        "price": price,
        "jitta_score": round(jitta_score, 2) if isinstance(jitta_score, (int, float)) else None,
        "jitta_line": round(jitta_line, 2) if isinstance(jitta_line, (int, float)) else None,
        "annual_years": sorted(list(annual_years_set), reverse=True),
        "quarter_periods": sorted({q for r in factsheet_rows for q in r.get("quarterly", {})}, reverse=True),
        "metrics": factsheet_rows
    }

    raw_cache = dest_dir.parent / "raw"
    (raw_cache / f"_cache_factsheet_jitta_{sym}.json").write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    # v2: also where the finance-sheet extractor looks first
    (dest_dir / f"factsheet_jitta_{sym}.json").write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"  Jitta: {len(payload['annual_years'])} years, {len(payload['quarter_periods'])} quarters", flush=True)

    years = payload.get("annual_years", [])[:8]
    metrics = {m["metric"]: m["annual"] for m in payload.get("metrics", [])}
    lines = [
        f"# ข้อมูลวิเคราะห์ทางการเงิน (Jitta FactSheet) — {sym}",
        f"**{payload.get('name')}** | แหล่งข้อมูล: Jitta.com\n",
        "---",
        "",
        "## 💎 ดัชนีมูลค่าตามแบบ Jitta (Valuation & Indicators)",
        f"- **JITTA SCORE**: `{payload.get('jitta_score')} / 10`",
        f"- **ราคาปัจจุบัน (Price)**: `฿{price}` | **Jitta Line**: `฿{jitta_line}`",
        "",
        "---",
        "",
        "## 📊 สถิติการเงินรายปีย้อนหลัง (10-Year Annual FactSheet)",
        ""
    ]
    if years:
        lines.append("| Financial Metric | " + " | ".join(years) + " |")
        lines.append("|:---| " + " | ".join(["---:"] * len(years)) + " |")
        for label, m_key in [("Total Revenue (ลบ.)", "total_revenue"), ("Net Profit (ลบ.)", "net_profit"), ("EPS (บาท)", "earning_per_share"), ("ROE %", "return_on_equity"), ("ROA %", "return_on_assets"), ("D/E Ratio", "debt_to_equity_ratio"), ("CFO (ลบ.)", "cash_from_op_activities")]:
            row_data = metrics.get(m_key, {})
            row_vals = [f"{row_data.get(y):,.2f}" if isinstance(row_data.get(y), (int, float)) else "-" for y in years]
            lines.append(f"| **{label}** | " + " | ".join(row_vals) + " |")
        lines.append("")

    md_path.write_text("\n".join(lines), encoding="utf-8")
    return None, md_path


# ==========================================
# 8. Finance Summary Generator
# ==========================================

def generate_finance_summary(symbol: str, base_dir: Path):
    summary_path = base_dir / "md" / "finance_summary.md"
    raw_cache = base_dir / "md" / "raw"
    set_cache = raw_cache / f"_cache_factsheet_set_{symbol}.json"
    jitta_cache = raw_cache / f"_cache_factsheet_jitta_{symbol}.json"

    fin_rows = []
    if set_cache.exists():
        try:
            d = json.loads(set_cache.read_text(encoding="utf-8"))
            fin_rows = d.get("data", {}).get("company_highlights_financial", [])
        except Exception:
            pass

    lines = [
        f"# ตารางสรุปงบการเงินและอัตราส่วนสำคัญ (Pre-Aggregated Financial Summary) — {symbol}",
        f"- **Symbol**: `{symbol}`",
        f"- **Compiled Date**: {datetime.now().strftime('%d/%m/%Y %H:%M')}",
        f"- **Heavy Data Source**: Archived in `md/raw/` (`combined_financial_all.md`, `combined_fs2_all.md`, `combined_fs3_all.md`)",
        "",
        "---",
        "",
        "## 📊 1. ผลการดำเนินงานและฐานะการเงิน 4 ปีย้อนหลัง / รายไตรมาสล่าสุด (SET Base)",
        ""
    ]

    if fin_rows:
        col_headers = [f"{item.get('year')} ({item.get('quarter', '')})" for item in fin_rows]
        lines.append("| ตัวชี้วัดสำคัญ (ล้านบาท) | " + " | ".join(col_headers) + " |")
        lines.append("|:---| " + " | ".join(["---:"] * len(fin_rows)) + " |")

        metrics = [
            ("รายได้รวม (Total Revenue)", "totalRevenue", True),
            ("กำไรสุทธิ (Net Profit)", "netProfit", True),
            ("สินทรัพย์รวม (Total Assets)", "totalAsset", True),
            ("หนี้สินรวม (Total Liabilities)", "totalLiability", True),
            ("ส่วนของผู้ถือหุ้น (Equity)", "equity", True),
            ("กำไรต่อหุ้น (EPS - บาท)", "eps", False),
            ("อัตรากำไรสุทธิ (NPM %)", "netProfitMargin", False),
            ("อัตราผลตอบแทนต่อผู้ถือหุ้น (ROE %)", "roe", False),
            ("หนี้สินต่อทุน (D/E Ratio)", "deRatio", False),
        ]
        for label, key, is_amt in metrics:
            r_vals = []
            for item in fin_rows:
                v = item.get(key)
                r_vals.append(f"{v:,.2f}" if isinstance(v, (int, float)) and is_amt else (f"{v:.2f}%" if isinstance(v, (int, float)) and "%" in label else (f"{v:.2f}" if isinstance(v, (int, float)) else "-")))
            lines.append(f"| **{label}** | " + " | ".join(r_vals) + " |")
        lines.append("")
    else:
        lines.append("*(ไม่มีข้อมูลงบการเงินจาก SET API)*\n")

    if jitta_cache.exists():
        try:
            jd = json.loads(jitta_cache.read_text(encoding="utf-8"))
            lines.extend([
                "---",
                "",
                "## 💎 2. ข้อมูลการประเมินมูลค่าและดัชนี Jitta (Jitta Valuation & Line)",
                f"- **Jitta Score**: `{jd.get('jitta_score')} / 10`",
                f"- **ราคาปัจจุบัน**: `฿{jd.get('price')}` | **Jitta Line (Fair Price)**: `฿{jd.get('jitta_line')}`",
                ""
            ])
        except Exception:
            pass

    lines.extend([
        "---",
        "",
        "> 💡 **Token Optimization Note**: เอกสารฉบับนี้จัดเก็บในรูปแบบ `.md` เพื่อให้ LLM โหลด Context ได้เร็วขึ้นและประหยัด Token สูงสุด",
        ""
    ])

    summary_path.write_text("\n".join(lines), encoding="utf-8")
    print(f"  ⭐ บันทึกสรุปงบการเงิน Pre-Aggregated: {summary_path.relative_to(base_dir)} ({summary_path.stat().st_size:,} bytes)", flush=True)


# ==========================================
# 9. Master Manifest Generator
# ==========================================

def generate_master_manifest(symbol: str, base_dir: Path):
    md_dir = base_dir / "md"
    raw_dir = base_dir / "md" / "raw"
    manifest_path = md_dir / "MANIFEST.md"

    raw_files = sorted(list(raw_dir.glob("*.md")))

    lines = [
        f"# {symbol} — สารบัญข้อมูลและการวิเคราะห์หลักทรัพย์ (Master Research Index)",
        "",
        f"- **ชื่อย่อหลักทรัพย์**: `{symbol}`",
        f"- **วันที่อัปเดต**: {datetime.now().strftime('%d/%m/%Y %H:%M:%S')}",
        f"- **Root Path**: `{base_dir.resolve()}`",
        "",
        "---",
        "",
        "## ⭐ 1. เอกสารสรุปเชิงโครงสร้างพร้อมวิเคราะห์ (Token-Optimized Summaries)",
        "> ออกแบบสำหรับ LLM Prompt, Context-Constrained Agents และ NotebookLM",
        "",
        "| เอกสารสรุป | คำอธิบาย | ขนาดไฟล์ |",
        "| :--- | :--- | :--- |",
        f"| [finance_summary.md](./finance_summary.md) | สรุปงบการเงินรวม 14Q + 5Y, อัตราส่วนทางการเงิน และ Valuation | {(md_dir / 'finance_summary.md').stat().st_size if (md_dir / 'finance_summary.md').exists() else 0:,} B |",
        f"| [oppday_guidance_tracker.md](./oppday_guidance_tracker.md) | ตารางเปรียบเทียบเป้าหมายผู้บริหาร (Guidance vs. Actual) | {(md_dir / 'oppday_guidance_tracker.md').stat().st_size if (md_dir / 'oppday_guidance_tracker.md').exists() else 0:,} B |",
        "",
        "---",
        "",
        "## 📑 2. ข้อมูลสรุปข้อสนเทศและสถิติ (FactSheets in `set/factsheet/`)",
        "> ใช้ไฟล์ `.md` ใน `set/factsheet/` เป็นหลัก (`md/factsheets/` เป็นสำเนาเก่า ไม่ใช้)",
        "",
        "| รายการ FactSheet | ลิงก์ไฟล์ Markdown | ขนาดไฟล์ |",
        "| :--- | :--- | :--- |",
        *[
            f"| **{label}** | [`../set/factsheet/{fname}`](../set/factsheet/{fname}) | "
            + (f"{(base_dir / 'set' / 'factsheet' / fname).stat().st_size:,} B |"
               if (base_dir / 'set' / 'factsheet' / fname).exists() else "❌ ไม่มีไฟล์ |")
            for label, fname in (
                ("Jitta 10Y Financial Statements (หลัก)", f"jitta-10Y-fs-{symbol}.md"),
                ("SET Factsheet (ตลาดหลักทรัพย์ฯ)", f"factsheet_set_{symbol}.md"),
                ("Jitta Factsheet (Score & Valuation)", f"factsheet_jitta_{symbol}.md"),
            )
        ],
        "",
        "---",
        "",
        "## 📦 3. คลังข้อความดิบขนาดใหญ่ (Heavy Raw Files in `md/raw/`)",
        "> ⚠️ **คำแนะนำ**: หลีกเลี่ยงการโหลดทั้งไฟล์เข้า LLM เพื่อประหยัด Token — ให้เข้าถึงด้วย Targeted Grep หรืออ่านเฉพาะหัวข้อที่ต้องการ",
        "",
        "| ชื่อไฟล์ใน `md/raw/` | ขนาดไฟล์ | คำอธิบาย |",
        "| :--- | :--- | :--- |",
    ]

    desc_map = {
        "combined_annual_report_all.md": "รายงานประจำปี, แบบ 56-1 One Report, ESG และโครงสร้างองค์กร",
        "combined_financial_all.md": "งบการเงินฉบับเต็มแปลงจาก SEC iDisc",
        "combined_fs2_all.md": "งบการเงินฉบับเผยแพร่ล่าสุดจากข่าว SET (FS2)",
        "combined_fs3_all.md": "งบการเงินฉบับประจำปีจากข่าว SET (FS3)",
        "combined_mda_all.md": "คำอธิบายและการวิเคราะห์ของฝ่ายจัดการ (MD&A)",
        "combined_oppday_all.md": "สไลด์นำเสนอ Opportunity Day สกัดข้อความ",
        "combined_oppday_transcripts_all.md": "บทถอดเสียง Opportunity Day (YouTube Transcripts) พร้อม Timestamp",
        "combined_jumpplus_all.md": "สไลด์และเอกสารโครงการ JUMP+ (Value Creation Plan)",
        "combined_filing_all.md": "หนังสือชี้ชวนและเอกสารยื่นแบบแสดงรายการข้อมูล (Filing)",
    }

    for rf in raw_files:
        desc = desc_map.get(rf.name, "ข้อความดิบรวมจากเอกสารตลาดหลักทรัพย์")
        lines.append(f"| [`{rf.name}`](./raw/{rf.name}) | {rf.stat().st_size:,} B | {desc} |")

    if not raw_files:
        lines.append("| *(ยังไม่มีไฟล์รวมข้อความดิบ)* | - | - |")

    lines.append("")
    idx_p = md_dir / "index.json"
    if idx_p.exists():
        try:
            idx = json.loads(idx_p.read_text(encoding="utf-8"))
            lines += ["---", "", "## 🗂️ 4. เอกสารรายไตรมาส (จาก `index.json`) — อ่านไฟล์ใน `md/mda/` แทน combined_mda_all.md", "",
                      f"งวดล่าสุดที่มีงบการเงิน: **{idx.get('latest_quarter_with_statements') or '-'}**", "",
                      "| งวด (พ.ศ.) | งบ SEC | งบ FS2 | MD&A ไทย | MD&A อังกฤษ | Oppday สไลด์ | Oppday ถอดเสียง |",
                      "| :--- | :---: | :---: | :--- | :--- | :---: | :---: |"]
            def mcell(d):
                if not d:
                    return "–"
                return "%s (%s, ~%sk tok)" % (d["file"].split("/")[-1], d["quality"], round(d.get("tokens_est", 0) / 1000, 1))
            for per, v in reversed(list(idx.get("quarters", {}).items())):
                lines.append("| %s | %s | %s | %s | %s | %s | %s |" % (
                    per, "✅" if v.get("sec_fs") else "–", "✅" if v.get("fs2") else "–", mcell(v.get("mda_th")), mcell(v.get("mda_en")),
                    "✅" if v.get("oppday_slides") else "–", "✅" if v.get("oppday_transcript") else "–"))
            lines.append("")
        except Exception:
            pass
    manifest_path.write_text("\n".join(lines), encoding="utf-8")
    print(f"\n🎉 สารบัญรวม Master Manifest ถูกสร้างเรียบร้อย: {manifest_path.relative_to(base_dir)}", flush=True)


# ==========================================
# 10. Automated 5-Year Coverage Audit
# ==========================================

def audit_5year_coverage(symbol: str, base_dir: Path, target_years: int = 5):
    current_year_be = datetime.now().year + 543
    expected_years = [current_year_be - i for i in range(target_years)]
    quarters = ["Q1", "Q2", "Q3", "Q4"]

    print("\n" + "=" * 70, flush=True)
    print(f"🔍 [AUDIT] ตรวจสอบความครบถ้วนของข้อมูลย้อนหลัง {target_years} ปี: {symbol}", flush=True)
    print(f"📅 ช่วงปีที่ตรวจสอบ (พ.ศ.): {expected_years[-1]} – {expected_years[0]}", flush=True)
    print("=" * 70, flush=True)

    warnings = []

    mda_dir = base_dir / "set" / "mda"
    existing_mda_files = [f.name for f in mda_dir.glob("MDA_*.md")] if mda_dir.exists() else []

    missing_mda = []
    for y in expected_years:
        for q in quarters:
            current_q = (datetime.now().month - 1) // 3 + 1
            if y == current_year_be and int(q[1]) > current_q:
                continue

            pattern = f"MDA_Year{y}_{q}"
            if not any(pattern in fname for fname in existing_mda_files):
                missing_mda.append(f"{y}-{q}")

    if missing_mda:
        warnings.append(f"⚠️ [MD&A] ขาดหาย {len(missing_mda)} งวด: {', '.join(missing_mda)}")
    else:
        print(f"  ✅ [MD&A] ครบถ้วนทุกงวดในช่วง {target_years} ปี ({len(existing_mda_files)} ฉบับ)", flush=True)

    rep_dir = base_dir / "set" / "annual-report"
    existing_rep = [f.name for f in rep_dir.glob("*.md")] if rep_dir.exists() else []
    expected_rep_years = [y for y in expected_years if y < current_year_be]
    missing_rep = []
    for y in expected_rep_years:
        if not any(str(y) in fname for fname in existing_rep):
            missing_rep.append(str(y))

    if missing_rep:
        warnings.append(f"⚠️ [56-1 One Report] ขาดหายประจำปี: {', '.join(missing_rep)}")
    else:
        print(f"  ✅ [56-1 One Report] ครบถ้วนทุกปี ({len(existing_rep)} ฉบับ)", flush=True)

    fs_dir = base_dir / "set" / "fs"
    fs_folders = [d.name for d in fs_dir.iterdir() if d.is_dir() and d.name.startswith("FS_")] if fs_dir.exists() else []
    if len(fs_folders) < (target_years * 4 - 3):
        warnings.append(f"⚠️ [Financial Statements] ตรวจพบงบ iDisc เพียง {len(fs_folders)} งวด (เป้าหมาย: ~{target_years * 4} งวด)")
    else:
        print(f"  ✅ [Financial Statements] พบงบการเงิน iDisc ทั้งหมด {len(fs_folders)} งวด", flush=True)

    print("-" * 70, flush=True)
    if warnings:
        print(f"🚨 สรุปข้อบกพร่อง/ไฟล์ที่ไม่ครบสำหรับ {symbol}:", flush=True)
        for w in warnings:
            print(f"   {w}", flush=True)
        print("💡 แนะนำ: ตรวจสอบหัวข้อข่าวที่ set.or.th ว่าบริษัทใช้คีย์เวิร์ดเฉพาะหรือไม่", flush=True)
    else:
        print(f"🎉 ตรวจสอบสมบูรณ์: ข้อมูลครบถ้วนตามเกณฑ์ {target_years} ปีย้อนหลังสำหรับ {symbol}", flush=True)
    print("=" * 70 + "\n", flush=True)


# ==========================================
# Core Processing Router
# ==========================================

def convert_raw_fs_folders(base_dir: Path) -> int:
    """--rebuild-md: a statement folder or .zip in set/fs, set/fs2 or set/fs3 that the owner downloaded by hand (or an
    older run left half done) has .xls/.doc/.xlsx/.docx/.pdf without a .md beside them. Unpack .zip files and convert
    those folders, so the combined files and the finance-sheet extractor see them. Folders whose files all have a .md
    are left alone."""
    import zipfile
    n = 0
    for sub, prefix in (("fs", "FS_"), ("fs2", "FS2_"), ("fs3", "FS3_")):
        root = base_dir / "set" / sub
        if not root.exists():
            continue
        for zf in sorted(x for x in root.iterdir() if x.is_file() and x.suffix.lower() == ".zip" and x.name.startswith(prefix)):
            dest = root / zf.stem
            dest.mkdir(parents=True, exist_ok=True)
            try:
                with zipfile.ZipFile(zf) as z:
                    z.extractall(dest)
                # Flatten if zip contained a single subfolder
                entries = list(dest.iterdir())
                if len(entries) == 1 and entries[0].is_dir():
                    inner = entries[0]
                    for item in list(inner.iterdir()):
                        shutil.move(str(item), str(dest / item.name))
                    inner.rmdir()
                zf.unlink()
                print(f"  📦 แตกไฟล์ set/{sub}/{zf.name} -> set/{sub}/{dest.name}/", flush=True)
            except Exception as e:
                print(f"  ❌ แตกไฟล์ set/{sub}/{zf.name} ไม่สำเร็จ: {e}", flush=True)
        for d in sorted(x for x in root.iterdir() if x.is_dir() and x.name.startswith(prefix)):
            srcs = [p for p in d.iterdir() if p.is_file() and not p.name.startswith(("~$", ".~lock."))
                    and p.suffix.lower() in (".xls", ".doc", ".xlsx", ".docx")]
            pdfs = [p for p in d.iterdir() if p.is_file() and p.suffix.lower() == ".pdf" and not p.with_suffix(".md").exists()]
            if (srcs and any(not p.with_suffix(".md").exists() for p in srcs)) or pdfs:
                try:
                    made = convert_fs_folder(d) if srcs else []
                    for p_pdf in pdfs:
                        extract_pdf_text(p_pdf, p_pdf.with_suffix(".md"), title=f"{d.name} - {p_pdf.stem}")
                        made.append((p_pdf.name, p_pdf.with_suffix(".md").stat().st_size if p_pdf.with_suffix(".md").exists() else 0))
                    print(f"  ➕ set/{sub}/{d.name}: {', '.join(m for m, _ in made) or 'ไม่มีไฟล์ที่แปลงได้'}", flush=True)
                    n += 1
                except Exception as e:
                    print(f"  ❌ set/{sub}/{d.name}: {e}", flush=True)
    return n


def convert_added_pdfs(base_dir: Path, ocr: bool = False, subs=("annual-report", "agm")) -> int:
    """--rebuild-md: a PDF placed by hand in set/annual-report or set/agm has no .md beside it. Extract it, so the
    combined files and the index can see it. Existing .md files are left alone."""
    n = 0
    for sub in subs:
        d = base_dir / "set" / sub
        if not d.exists():
            continue
        for pdf in sorted(p for p in d.iterdir() if p.is_file() and p.suffix.lower() == ".pdf"):
            md = pdf.with_suffix(".md")
            if md.exists() and md.stat().st_size > 0:
                continue
            try:
                extract_pdf_text(pdf, md, title=pdf.stem, ocr=ocr)
                inf = PDF_INFO.get(str(md), {})
                print(f"  ➕ {sub}/{pdf.name} -> {md.name} ({inf.get('quality')}, pages {inf.get('pages')})", flush=True)
                n += 1
            except Exception as e:
                print(f"  ❌ {sub}/{pdf.name}: {e}", flush=True)
    return n


LAKE_SCRIPTS = Path(__file__).resolve().parent      # this file lives next to naming.py / migrate_thstock.py


def build_oppday_text(symbol: str, lake_root: Path, dry: bool = False) -> int:
    """references/oppday_text/<YYYY-MM-DD>_<SET event id>.txt for EVERY Opportunity Day transcript in the lake
    (transcripts/<date>_Oppday_Q<n>-<BE>[_transcript].md): header (company, date + time, round, YouTube, source) and the YouTube
    captions regrouped into ~1-minute paragraphs '[MM:SS] text'. The event id/time come from the SET company-oppday API.
    Existing files are kept (never overwritten). Returns the number of files written (or that would be)."""
    tdir = lake_root / "TH" / symbol / "transcripts"
    out_dir = lake_root / "TH" / symbol / "references" / "oppday_text"
    files = sorted([*tdir.glob("*_Oppday_Q[1-4]-25??.md"), *tdir.glob("*_Oppday_Q[1-4]-25??_transcript.md")]) \
        if tdir.is_dir() else []
    if not files:
        return 0
    try:
        events = fetch_json(f"https://www.set.or.th/api/set-content/company-oppday/{symbol}?status=ARCHIVE&lang=th",
                            f"https://www.set.or.th/th/market/product/stock/quote/{symbol}/company-profile/oppday-company-snapshot")
    except Exception as e:
        print(f"  ⚠️ oppday_text: อ่านรายการ Oppday จาก SET ไม่ได้ ({e})", flush=True)
        return 0
    by_q = {(int(e.get("year") or 0), int(e.get("quarter") or 0)): e for e in events or []}
    n = 0
    for f in files:
        m = re.match(r"(\d{4}-\d{2}-\d{2})_Oppday_Q([1-4])-(\d{4})(?:_transcript)?(?:_v\d+)?\.md$", f.name)
        if not m:
            continue
        date, q, be = m.group(1), int(m.group(2)), int(m.group(3))
        ev = by_q.get((be - 543, q))
        if not ev:
            print(f"  ⚠️ oppday_text: ไม่พบ event ของ Q{q}/{be} ใน SET — ข้าม {f.name}", flush=True)
            continue
        dest = out_dir / f"{date}_{ev['id']}.txt"
        if dest.exists():
            continue
        raw = f.read_text(encoding="utf-8", errors="replace")
        yt = re.search(r"youtu\.be/([A-Za-z0-9_-]{11})", raw)
        segs = []
        for mm in re.finditer(r"^\[(\d{2}):(\d{2}):(\d{2})\]\s*(.*?)(?=^\[\d{2}:\d{2}:\d{2}\]|\Z)", raw, re.M | re.S):
            txt = re.sub(r"\s+", " ", mm.group(4)).strip()
            if txt:
                segs.append((int(mm.group(1)) * 3600 + int(mm.group(2)) * 60 + int(mm.group(3)), txt))
        if not segs:
            continue
        paras, start, buf = [], None, []
        for sec, txt in segs:
            if start is None:
                start = sec
            elif sec - start >= 60:
                paras.append((start, " ".join(buf)))
                start, buf = sec, []
            buf.append(txt)
        if buf:
            paras.append((start, " ".join(buf)))
        hhmm = lambda k: (ev.get(k) or "")[11:16]
        head = [
            "คำพูดผู้บริหาร / คำบรรยายอัตโนมัติ อาจถอดเสียงผิด · ตัวเลขต้องเทียบงบก่อนใช้", "",
            f"หุ้น: {symbol} ({ev.get('companyNameEN', '')}) · วันที่ {date} {hhmm('startDatetime')}-{hhmm('endDatetime')} · "
            f"รอบ Q{q}/{be - 543} · Earnings Call (OPPDAY)",
            f"รายละเอียด: การนำเสนอข้อมูลงบการเงิน ผลการดำเนินงานประจำ Q{q}/{be - 543}",
        ]
        if yt:
            head.append(f"YouTube: https://www.youtube.com/watch?v={yt.group(1)}")
        head += ["แหล่ง: SET Opportunity Day (https://opportunity-day.setgroup.or.th)", "", "สารบัญ: คำบรรยาย YouTube", "",
                 "=" * 60, "คำบรรยาย YouTube (คำบรรยายอัตโนมัติ YouTube) — ย่อหน้าละ ~1 นาที", "=" * 60]
        body = "\n".join(head + [f"[{s // 60:02d}:{s % 60:02d}] {t}" for s, t in paras]) + "\n"
        print(f"  📝 oppday_text/{dest.name}  ({len(paras)} ย่อหน้า)", flush=True)
        if not dry:
            dest.parent.mkdir(parents=True, exist_ok=True)
            with dest.open("w", encoding="utf-8-sig", newline="\r\n") as fh:      # same BOM + CRLF as the existing file
                fh.write(body)
        n += 1
    return n


def clean_staging_after_lake(symbol, base_dir: Path, items, registry, drive_root) -> int:
    """--clean-staging: delete a staged file ONLY when its lake copy exists and re-hashes identical (hash checked here, not
    trusted from the copy step). Never deletes: pointer/link items, TRUNCATED or needs_decision files, anything outside
    <base>/set/, or anything when the staging folder is on the Google Drive root. For every deleted file the matching file
    under the Drive Thstock copy (<drive_root>/<SYM>/<same relative path>) is compared read-only; missing / different /
    unreadable (unsynced) is written to mydata_bot\\logs\\staging_cleanup.csv. Nothing is ever written to Drive."""
    import csv
    drive_root = Path(drive_root) if drive_root else None
    if drive_root and str(base_dir.resolve()).lower().startswith(str(drive_root.resolve()).lower()):
        print("  ⛔ clean-staging ข้าม: โฟลเดอร์งานอยู่บน Google Drive เอง (ไม่ลบ)", flush=True)
        return 0
    set_dir = (base_dir / "set").resolve()
    log = LAKE_SCRIPTS.parent / "logs" / "staging_cleanup.csv"
    log.parent.mkdir(parents=True, exist_ok=True)
    fresh = not log.exists()
    removed, notsync = 0, 0
    with log.open("a", newline="", encoding="utf-8") as h:
        w = csv.writer(h)
        if fresh:
            w.writerow(["when", "ticker", "staging_file", "lake_file", "drive_status", "drive_file"])
        for it in items:
            if it.mode != "copy" or it.status not in ("NEW", "EXISTS_SAME"):
                continue
            src, dst = Path(it.src), Path(it.dst)
            try:
                if set_dir not in src.resolve().parents or not src.is_file() or not dst.is_file():
                    continue
                sha = registry.sha256_of(src)
                if registry.sha256_of(dst) != sha:
                    continue
            except OSError:
                continue
            dstat, dfile = "no-drive-root", ""
            if drive_root:
                dfile = drive_root / symbol / src.relative_to(base_dir)
                try:
                    if not dfile.is_file():
                        dstat = "MISSING-on-drive"
                    else:
                        dstat = "same" if registry.sha256_of(dfile) == sha else "DIFFERENT-on-drive"
                except OSError as e:
                    dstat = f"UNREADABLE-on-drive({e.__class__.__name__})"
            src.unlink()
            removed += 1
            notsync += dstat not in ("same", "no-drive-root")
            w.writerow([datetime.now().isoformat(timespec="seconds"), symbol, src, dst, dstat, dfile])
    for d in sorted((p for p in set_dir.rglob("*") if p.is_dir()), key=lambda p: len(p.parts), reverse=True):
        try:
            d.rmdir()                       # only empty folders
        except OSError:
            pass
    print(f"  🧹 ลบไฟล์พักที่ยืนยัน hash ใน data_lake แล้ว {removed} ไฟล์ (Drive ไม่ตรง/ยังไม่ sync: {notsync}) -> {log}", flush=True)
    return removed


def publish_to_lake(symbol: str, base_dir: Path, dry: bool = False, clean_staging: bool = False, drive_root=None) -> bool:
    """Copy what this run fetched into D:\\data_lake\\TH\\<SYM>\\{filings,transcripts,references}\\ under the lake
    naming standard  YYYY-MM-DD_<TYPE>_<PERIOD>[_<subtype>][_vN].<ext>  (names built ONLY by mydata_bot naming.py,
    classification/dates by migrate_thstock.plan). Copy-only: never overwrites or deletes; the set/ tree stays as is.
    Files whose date/period is not certain go to data_lake/etc/_migration/needs_decision_thstock.csv, not guessed."""
    import csv
    print("\n" + "=" * 70, flush=True)
    print(f"🏷️ data_lake naming ({'DRY RUN' if dry else 'copy'}): {symbol}", flush=True)
    print("=" * 70, flush=True)
    if not (LAKE_SCRIPTS / "migrate_thstock.py").is_file():
        print(f"  ⚠️ ไม่พบ {LAKE_SCRIPTS} — ข้ามขั้นตอนตั้งชื่อ data_lake ", flush=True)
        return False
    if base_dir.name.upper() != symbol.upper():
        print(f"  ⚠️ โฟลเดอร์ปลายทาง {base_dir.name} ไม่ตรงชื่อหุ้น {symbol} — ข้าม", flush=True)
        return False
    if os.name != "nt" and not os.environ.get("MYDATA_LAKE"):      # config.json holds Windows paths (D:/data_lake)
        cfg = json.loads((LAKE_SCRIPTS.parent / "config" / "config.json").read_text(encoding="utf-8"))
        lk = cfg["data_lake_dir"]
        os.environ["MYDATA_LAKE"] = ("/mnt/%s%s" % (lk[0].lower(), lk[2:])) if re.match(r"^[A-Za-z]:", lk) else lk
    sys.path.insert(0, str(LAKE_SCRIPTS))
    try:
        import migrate_thstock as mt
        import registry
        mt.TH = base_dir.parent                         # plan() reads <TH>/<SYM>/set/...
        items, needs, _skipped = mt.plan(symbol)
        items = mt.decide(items, symbol, "auto")
        new = [it for it in items if it.status == "NEW"]
        print(f"  items={len(items)} new={len(new)} needs_decision={len(needs)}", flush=True)
        for it in items:
            if it.status == "NEW" or dry:
                print(f"  {it.status:12} {it.mode:4} {it.folder:11} {it.dst.name}", flush=True)
        for n in needs:
            print(f"  ❓ {n[0]:13} {Path(n[1]).name} | {n[2]}", flush=True)
        if dry:
            build_oppday_text(symbol, mt.LAKE, dry=True)
            return True
        mp = mt.MIG / "mapping_thstock.csv"
        mt.MIG.mkdir(parents=True, exist_ok=True)
        fresh = not mp.exists()
        copied = 0
        with mp.open("a", newline="", encoding="utf-8") as mf:
            w = csv.writer(mf)
            if fresh:
                w.writerow(["ticker", "old_path", "new_path", "action", "sha256_src", "sha256_dst", "status"])
            for it in new:
                it.dst.parent.mkdir(parents=True, exist_ok=True)
                if it.mode == "link":
                    it.dst.write_text(mt.pointer(it), encoding="utf-8")
                    w.writerow([symbol, it.src, it.dst, "LINK", it.sha, "", "ok"])
                    copied += 1
                    continue
                shutil.copy2(it.src, it.dst)
                hd = registry.sha256_of(it.dst)
                ok = hd == it.sha
                w.writerow([symbol, it.src, it.dst, "COPY", it.sha, hd, "ok" if ok else "ERROR"])
                copied += ok
                if not ok:
                    print(f"  ❌ hash ไม่ตรง: {it.dst.name}", flush=True)
        if needs:
            nf = mt.MIG / "needs_decision_thstock.csv"
            nnew = not nf.exists()
            with nf.open("a", newline="", encoding="utf-8") as h:
                ww = csv.writer(h)
                if nnew:
                    ww.writerow(["ticker", "source_group", "path", "why"])
                ww.writerows([[symbol, *n] for n in needs])
        # 2026-11-20: every new PDF gets its .txt twin now, so agents and the packer can read it (JUMP+, IR, AGM ...)
        try:
            import ocr_lake
            made = [it.dst.name for it in new
                    if Path(it.dst).suffix.lower() == ".pdf" and Path(it.dst).is_file() and not Path(it.dst).name.endswith(".link.md")
                    and ocr_lake.twin_for(Path(it.dst), kinds=("pdf-text",), log=lambda m: None) == "new"]
            if made:
                print(f"  📝 .txt twin: {len(made)} file(s)", flush=True)
        except Exception as e:
            print(f"  ⚠️ txt twins: {e}", flush=True)
        try:
            build_oppday_text(symbol, mt.LAKE)
        except Exception as e:
            print(f"  ⚠️ oppday_text: {e}", flush=True)
        try:
            import rebuild_index
            rebuild_index.build([symbol])
        except Exception as e:
            print(f"  ⚠️ rebuild_index: {e}", flush=True)
        print(f"  ✅ คัดลอก {copied} ไฟล์ -> {mt.LAKE / 'TH' / symbol}", flush=True)
        if clean_staging:
            try:
                clean_staging_after_lake(symbol, base_dir, items, registry, drive_root)
            except Exception as e:
                print(f"  ⚠️ clean-staging: {e}", flush=True)
        return True
    except Exception as e:
        print(f"  ❌ data_lake naming ล้มเหลว: {e}", flush=True)
        return False
    finally:
        if str(LAKE_SCRIPTS) in sys.path:
            sys.path.remove(str(LAKE_SCRIPTS))


def rebuild_all_md(sym: str, base_dir: Path, args, period=None) -> bool:
    """The --rebuild-md work (offline). False when --names-dry-run stopped it before the combined files."""
    rebuild_md(sym, base_dir, ocr=OCR_ENABLED, only_period=period)
    if convert_raw_fs_folders(base_dir):          # v3: statement folders added by hand (FS3_Year2563_Annual ...)
        rebuild_combined_fs(base_dir)
    for sub, pre, hdr, name in (("fs2", "FS2_", "QUARTER / FOLDER", "combined_fs2_all.md"),
                                ("fs3", "FS3_", "ANNUAL / FOLDER", "combined_fs3_all.md")):
        rebuild_combined_folders(base_dir, sub, pre, hdr, name)
    ar_dir = base_dir / "set" / "annual-report"
    zip_hints = unpack_report_zips(ar_dir, sym) if not getattr(args, "names_dry_run", False) else {}
    convert_added_pdfs(base_dir, ocr=OCR_ENABLED)   # PDFs the owner put in by hand (no .md yet)
    normalize_annual_names(ar_dir, sym, hints=zip_hints, dry=getattr(args, "names_dry_run", False))   # v3
    if getattr(args, "names_dry_run", False):
        print("🔎 --names-dry-run: แสดงแผนเปลี่ยนชื่อเท่านั้น ยังไม่ได้เปลี่ยนและยังไม่ได้สร้าง combined", flush=True)
        return False
    build_annual_combined(base_dir, lang_pref=args.annual_lang if args.annual_lang != "both" else "th", full=args.annual_full)
    rebuild_combined_oppday(base_dir)
    write_index(sym, base_dir)
    generate_master_manifest(sym, base_dir)
    print(f"🎉 rebuild-md เสร็จ: {base_dir / 'md' / 'index.json'}", flush=True)
    return True


def process_single_stock(sym: str, target_dir: str, args) -> bool:
    global OCR_ENABLED
    base_dir = get_base_dir(sym, target_dir)
    init_directories(base_dir)
    OCR_ENABLED = bool(getattr(args, "ocr", False))
    period = parse_period(args.period) if getattr(args, "period", None) else None
    since = None

    if getattr(args, "rebuild_md", False):          # v2: offline re-processing of what is already on disk
        rebuild_all_md(sym, base_dir, args, period)
        return True

    if getattr(args, "quick", False):
        # --quick: SEC FS + Oppday + transcripts + JUMP+ + factsheets for the last N days, then rebuild-md, then lake.
        # MD&A, FS2, FS3 and the One Report are not fetched (use --period / a normal run for those).
        since = datetime.now() - timedelta(days=args.quick_days)
        args.skip_mda = args.skip_fs2 = args.skip_fs3 = args.skip_reports = True
        args.overwrite_factsheet = True            # refresh the price/data
        args.names_dry_run = False
        print(f"\n⚡ --quick: last {args.quick_days} days (since {since:%Y-%m-%d}): FS, Oppday, transcripts, JUMP+, "
              f"factsheets -> rebuild-md -> lake", flush=True)

    if period:
        print(f"\n🎯 โหมดเฉพาะงวด --period {period_label(period)}: ดึงเฉพาะเอกสารของงวดนี้ แล้วรวมเข้ากับไฟล์เดิม", flush=True)
        if not args.with_reports:
            args.skip_reports = True
        if not args.with_jump_plus:
            args.skip_jump_plus = True
        if not args.with_transcripts:
            args.skip_transcripts = True
        if period[1] != 4:
            args.skip_fs3 = True
        args.overwrite_factsheet = True            # refresh price for the new quarter

    print("\n" + "=" * 70, flush=True)
    print(f"🚀 เริ่มกระบวนการดึงข้อมูลและจัดโครงสร้าง Markdown-Centric: {sym}", flush=True)
    print(f"📂 Root Output Directory: {base_dir}", flush=True)
    print("=" * 70, flush=True)

    factsheets_dir = base_dir / "md" / "factsheets"
    if not args.skip_set_factsheet:
        print(f"\n[*] [SET] กำลังดึงข้อมูล SET Factsheet...", flush=True)
        try:
            from playwright.sync_api import sync_playwright
            with sync_playwright() as p:
                browser = p.chromium.launch(
                    headless=not args.headful,
                    args=['--disable-blink-features=AutomationControlled', '--no-sandbox']
                )
                context = browser.new_context(user_agent=USER_AGENT, viewport={'width': 1920, 'height': 1080})
                page = context.new_page()
                try:
                    page.goto(f"https://www.set.or.th/th/market/product/stock/quote/{sym}/factsheet", wait_until="domcontentloaded", timeout=30000)
                    page.wait_for_timeout(2000)
                except Exception:
                    pass

                fetch_single_set_factsheet(sym, dest_dir=factsheets_dir, page=page, force=args.overwrite or getattr(args, "overwrite_factsheet", False))
                browser.close()
        except Exception as e:
            print(f"⚠️ ดึง SET Factsheet ล้มเหลว: {e}", flush=True)

    if not args.skip_jitta:
        print(f"[*] [Jitta] กำลังดึงข้อมูล Jitta Factsheet...", flush=True)
        try:
            fetch_and_save_jitta(sym, dest_dir=factsheets_dir, force=args.overwrite or getattr(args, "overwrite_factsheet", False))
        except Exception as e:
            print(f"⚠️ ดึง Jitta Factsheet ล้มเหลว: {e}", flush=True)

    if not args.factsheets_only:
        sec_fs = None
        if not args.skip_fs:
            sec_fs = run_financial_statements(sym, base_dir, periods=args.fs_periods, period=period, since=since)

        captured_news = None
        if not args.skip_mda:
            mda_res, captured_news = run_mda_and_news(sym, base_dir, years=args.mda_years, headless=not args.headful,
                                                      period=period, lang=args.mda_lang)

        if not args.skip_fs2:
            q2 = args.fs2_quarters
            # SEC iDisc gave nothing (403 / skip_sec_idisc): SET news is the only FS history -> take as many quarters
            # as we wanted from SEC, not just the newest 2 (TRT 2026-12-02 got only Q2-Q3 2569)
            if sec_fs is not None and not sec_fs and not period and not since and q2 < args.fs_periods:
                q2 = args.fs_periods
                print(f"  ℹ️ ไม่ได้งบจาก SEC iDisc -> ดึง FS2 จากข่าว SET {q2} ไตรมาสแทน {args.fs2_quarters}", flush=True)
            run_fs2(sym, base_dir, quarters=q2, headless=not args.headful, captured_news=captured_news, period=period)

        if not args.skip_fs3:
            run_fs3(sym, base_dir, years=args.fs3_years, headless=not args.headful, captured_news=captured_news, period=period)

        if not args.skip_reports:
            run_reports(sym, base_dir, headless=not args.headful, annual_lang=args.annual_lang, annual_full=args.annual_full)

        if not args.skip_oppday:
            run_oppday(sym, base_dir, years=args.oppday_years, period=period, since=since)

        if not args.skip_transcripts:
            try:
                run_transcripts_pipeline(stock_dir=base_dir, symbol=sym, limit=args.limit, overwrite=args.overwrite, since=since)
            except Exception as e:
                print(f"⚠️ ดึงบทถอดความ YouTube ล้มเหลว: {e}", flush=True)

        if not args.skip_jump_plus:
            try:
                run_jump_plus(sym, base_dir, headless=not args.headful, skip_existing=bool(since))
            except Exception as e:
                print(f"⚠️ ดึงข้อมูล JUMP+ ล้มเหลว: {e}", flush=True)

    if since:       # --quick: the rebuild-md step on what is on disk now
        try:
            rebuild_all_md(sym, base_dir, args, None)
        except Exception as e:
            print(f"⚠️ rebuild-md ล้มเหลว: {e}", flush=True)

    raw_dir = base_dir / "md" / "raw"
    # v2: only tidy combined files left inside set/ by older code. v1 searched the whole stock folder, so a backup
    # such as md.bak/raw/combined_*.md was moved over the freshly built files.
    for item in list((base_dir / "set").rglob("combined_*.md")):
        shutil.move(str(item), str(raw_dir / item.name))

    generate_finance_summary(sym, base_dir)
    clean = build_clean_mda(base_dir)                  # v2: md/mda/ one clean file per quarter
    idx_path = write_index(sym, base_dir, clean)        # v2: md/index.json
    generate_master_manifest(sym, base_dir)

    if period:
        k = "%dQ%d" % (period[0] + 543, period[1])
        got = json.loads(idx_path.read_text(encoding="utf-8")).get("quarters", {}).get(k, {})
        print("\n" + "=" * 70, flush=True)
        print(f"📋 สรุปเอกสารงวด {period_label(period)}:", flush=True)
        for key, lab in (("sec_fs", "งบการเงิน SEC"), ("fs2", "งบการเงิน FS2 (ข่าว SET)"), ("mda_th", "MD&A ไทย"),
                         ("mda_en", "MD&A อังกฤษ"), ("oppday_slides", "Oppday สไลด์"), ("oppday_transcript", "Oppday ถอดเสียง")):
            v = got.get(key)
            print(f"   {'✅' if v else '⏳'} {lab}: {v['file'] + ' (' + v['quality'] + ')' if isinstance(v, dict) else (v or 'ยังไม่มี')}", flush=True)
    else:
        audit_5year_coverage(sym, base_dir, target_years=args.mda_years)

    if not getattr(args, "no_lake", False):
        _in_default = STAGING_DEFAULT.resolve() in base_dir.resolve().parents
        _clean = (not getattr(args, "keep_staging", False)) if _in_default else getattr(args, "clean_staging", False)
        _ok = publish_to_lake(sym, base_dir, dry=getattr(args, "lake_dry_run", False),
                              clean_staging=_clean, drive_root=getattr(args, "drive_root", None))
        try:
            from common import audit
            audit(sym, "fetch_set_publish_to_lake", files=0, status="SUCCESS" if _ok else "FAILED",
                  actor=getattr(args, "actor", None) or "fetch_set")
        except Exception:
            pass

    nlm_mode = getattr(args, "nlm", "ask") or "ask"
    if not getattr(args, "no_lake", False) and nlm_mode != "off":
        if nlm_mode == "auto" and not getattr(args, "lake_dry_run", False):
            print(f"\n📓 NotebookLM (auto): {sym}", flush=True)
            try:
                sys.path.insert(0, str(Path(__file__).resolve().parent))
                import nlm_update
                rc = nlm_update.update(sym, apply=True, actor=getattr(args, "actor", None) or "fetch_set")
                if rc == 2:
                    print(f"  ⚠️ NotebookLM was not updated: it needs your decision (see the REFUSED message above). "
                          f"The fetch itself is fine. Options: python -X utf8 scripts/nlm_sync.py {sym}", flush=True)
                elif rc:
                    print(f"  ⚠️ NotebookLM update did not finish (rc={rc}); the fetch itself is fine. "
                          f"Retry: python -X utf8 scripts/nlm_update.py {sym} --apply", flush=True)
            except Exception as e:
                print(f"  ⚠️ NotebookLM update error: {e}; the fetch itself is fine.", flush=True)
        else:
            print(f"\n📓 NotebookLM: not updated in this run. Check / update with:\n"
                  f"     python -X utf8 scripts/nlm_update.py {sym}           (dry run)\n"
                  f"     python -X utf8 scripts/nlm_update.py {sym} --apply   (stage new files + upload)", flush=True)

    print("\n" + "=" * 70, flush=True)
    print(f"🎉 ดำเนินการเสร็จสมบูรณ์: {sym}", flush=True)
    print(f"  📄 Master Index        : {base_dir / 'md' / 'MANIFEST.md'}", flush=True)
    print(f"  ⭐ Pre-Aggregated Fin  : {base_dir / 'md' / 'finance_summary.md'}", flush=True)
    print(f"  ⭐ Guidance Tracker    : {base_dir / 'md' / 'oppday_guidance_tracker.md'}", flush=True)
    print(f"  📁 Factsheets Dir      : {base_dir / 'md' / 'factsheets'}", flush=True)
    print(f"  📦 Heavy Raw Archive   : {base_dir / 'md' / 'raw'}", flush=True)
    print(f"  🗂️ Index / clean MD&A  : {base_dir / 'md' / 'index.json'} | {base_dir / 'md' / 'mda'}", flush=True)
    print("=" * 70, flush=True)
    return True


def parse_stock_file(file_path: Path) -> list:
    if not file_path.exists():
        raise FileNotFoundError(f"ไม่พบไฟล์รายการหุ้น: {file_path}")
    stocks = []
    with open(file_path, "r", encoding="utf-8") as f:
        for line in f:
            clean = line.strip()
            if not clean or clean.startswith("#"):
                continue
            raw_sym = clean.split(";")[0].split(",")[0].split()[0]
            sym = re.sub(r'[^A-Za-z0-9_-]', '', raw_sym).strip().upper()
            if sym and sym not in stocks and sym not in RESERVED_NAMES:
                stocks.append(sym)
    return stocks


# ---------------------------------------------------------------- one run at a time + "stop after current stock"
RUN_DIR = Path(__file__).resolve().parent.parent / "data" / "fetch_set"
LOCK_FILE = RUN_DIR / "run.lock"
STOP_FILE = RUN_DIR / "STOP"


def _common():
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import common
    return common


def running_pid():
    """PID of a fetch_set run that is running now, or None (a lock left by a crashed run is ignored)."""
    try:
        pid = int(LOCK_FILE.read_text(encoding="utf-8").split()[0])
    except (OSError, ValueError, IndexError):
        return None
    return pid if _common().pid_alive(pid) else None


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


def request_stop():
    """Ask a running fetch_set to stop after the stock it is on."""
    RUN_DIR.mkdir(parents=True, exist_ok=True)
    STOP_FILE.write_text(datetime.now().isoformat(timespec="seconds"), encoding="utf-8")


def main():
    parser = argparse.ArgumentParser(
        description="Unified Thai Equities Research Acquisition Engine (Markdown-Centric & Token-Optimized)"
    )
    parser.add_argument("symbol", type=str, nargs="*", default=[],
                        help="One or more tickers and/or .txt files of tickers, e.g. VIH BCH CHG,RJH or watchlist.txt")
    parser.add_argument("--file", "-f", type=str, nargs="+", default=None, help="Batch input file(s) of stock symbols")
    parser.add_argument("--out", type=str, default=None, help="Root destination directory")
    parser.add_argument("--fs-periods", type=int, default=20, help="FS quarters from SEC (Default: 20)")
    parser.add_argument("--fs2-quarters", type=int, default=2, help="FS quarters from SET news (Default: 2)")
    parser.add_argument("--fs3-years", type=int, default=5, help="Annual FS years from SET news (Default: 5)")
    parser.add_argument("--mda-years", type=int, default=5, help="Years for MD&A (Default: 5)")
    parser.add_argument("--oppday-years", type=int, default=None, help="Years for Oppday (Default: all)")
    parser.add_argument("--limit", type=int, default=None, help="Limit number of transcripts")
    parser.add_argument("--overwrite", action="store_true", help="Overwrite existing files")
    parser.add_argument("--headful", action="store_true", help="Run browser visibly")

    parser.add_argument("--factsheets-only", action="store_true", help="Only fetch factsheets")
    parser.add_argument("--skip-fs", action="store_true", help="Skip SEC FS")
    parser.add_argument("--skip-fs2", action="store_true", help="Skip SET FS2")
    parser.add_argument("--skip-fs3", action="store_true", help="Skip SET FS3")
    parser.add_argument("--skip-mda", action="store_true", help="Skip MD&A")
    parser.add_argument("--skip-reports", action="store_true", help="Skip 56-1 One Report")
    parser.add_argument("--skip-oppday", action="store_true", help="Skip OppDay slides")
    parser.add_argument("--skip-transcripts", action="store_true", help="Skip Oppday Transcripts")
    parser.add_argument("--skip-jump-plus", action="store_true", help="Skip JUMP+ program")
    parser.add_argument("--skip-set-factsheet", action="store_true", help="Skip SET factsheet")
    parser.add_argument("--skip-jitta", action="store_true", help="Skip Jitta factsheet")

    # v2
    parser.add_argument("--period", type=str, default=None,
                        help="Fetch only this quarter and merge it into the existing files: 2569Q2, 2026Q2, Q2/2569 or latest")
    parser.add_argument("--quick", action="store_true",
                        help="Routine update: SEC FS + Oppday + transcripts + JUMP+ + SET/Jitta factsheets for the last "
                             "--quick-days days (JUMP+: only new files), then rebuild-md, then publish to the lake. "
                             "Skips MD&A, FS2, FS3 and One Report.")
    parser.add_argument("--quick-days", type=int, default=90, help="Window for --quick in days (default 90)")
    parser.add_argument("--rebuild-md", action="store_true",
                        help="No download: re-extract PDFs on disk (Thai repair, OCR), rebuild md/mda, combined files, index.json")
    parser.add_argument("--names-dry-run", action="store_true",
                        help="With --rebuild-md: extract new PDFs, then only PRINT how set/annual-report would be renamed")
    parser.add_argument("--ocr", action="store_true", help="OCR scanned PDFs with Tesseract tha+eng (slow; needs tesseract-ocr-tha)")
    parser.add_argument("--mda-lang", choices=["th", "en", "both"], default="both", help="MD&A language(s) to download (default both)")
    parser.add_argument("--with-reports", action="store_true", help="With --period: also fetch the 56-1 One Report")
    parser.add_argument("--with-transcripts", action="store_true", help="With --period: also fetch new Oppday transcripts")
    parser.add_argument("--with-jump-plus", action="store_true", help="With --period: also fetch JUMP+ documents")
    parser.add_argument("--annual-lang", choices=["en", "th", "both"], default="th",
                        help="One Report language for combined_annual_report_all.md (default th since 16/10/2569: "
                             "English translations can mislabel table rows; en falls back to th)")
    parser.add_argument("--annual-full", action="store_true",
                        help="Keep the whole latest One Report (governance, financial statements, ESG pages)")

    parser.add_argument("--no-lake", action="store_true",
                        help="Do not copy the result into D:\\data_lake\\TH\\<SYM> with the lake naming standard")
    parser.add_argument("--keep-staging", action="store_true",
                        help="Do not clean the default local staging folder after the lake copy (cleaning is ON by default there)")
    parser.add_argument("--clean-staging", action="store_true",
                        help="After the lake copy, delete staged files whose lake copy re-hashes identical (use with THSTOCK=/mnt/d/thstock); "
                             "logs to logs/staging_cleanup.csv whether the same file on the Drive Thstock copy is missing/different/unreadable")
    parser.add_argument("--drive-root", default=os.environ.get("THSTOCK_DRIVE", "/mnt/g/My Drive/00_AI_Project/Thstock" if os.name != "nt" else "G:/My Drive/00_AI_Project/Thstock"),
                        help="Google Drive Thstock folder compared (read-only) by --clean-staging; default env THSTOCK_DRIVE")
    parser.add_argument("--lake-dry-run", action="store_true",
                        help="Only print the data_lake file names that would be created (nothing copied)")

    parser.add_argument("--stop", action="store_true",
                        help="Ask a running fetch_set to stop after the stock it is on, then exit")
    parser.add_argument("--nlm", choices=["off", "ask", "auto"], default="ask",
                        help="NotebookLM after publishing: off = say nothing, ask = print the update command (default), "
                             "auto = stage new lake files and upload them (nlm_update.py --apply)")
    parser.add_argument("--actor", default="fetch_set", help="Who started the run (audit log), e.g. MANUAL_DASHBOARD")
    args = parser.parse_args()
    target_dir = args.out

    if args.stop:
        pid = running_pid()
        if not pid:
            print("[stop] No fetch_set run is running.", flush=True)
            return 0
        request_stop()
        try:
            _common().audit("fetch_set", "fetch_set_stop_requested", actor=args.actor)
        except Exception:
            pass
        print(f"[stop] Stop requested: run PID {pid} will stop after its current stock.", flush=True)
        return 0

    # Inputs: tickers (space or comma separated) and/or text files, mixed freely. Order kept, duplicates dropped.
    stocks, sources = [], []

    def _add(sym):
        sym = re.sub(r'[^A-Za-z0-9_-]', '', sym).strip().upper()
        if sym and sym not in stocks and sym not in RESERVED_NAMES:
            stocks.append(sym)

    for item in list(args.file or []) + list(args.symbol or []):
        p = Path(item)
        if p.suffix.lower() in (".txt", ".lst", ".csv") or p.is_file():
            try:
                for s in parse_stock_file(p):
                    _add(s)
                sources.append(str(p))
            except FileNotFoundError as e:
                print(f"❌ {e}", flush=True)
                return 1
        else:
            for s in item.split(","):
                _add(s)

    if not stocks:
        parser.print_help()
        return 1

    if not acquire_lock():
        print(f"[busy] Another fetch_set run is running (PID {running_pid()}). Wait for it, or stop it with --stop.", flush=True)
        return 1
    try:
        return _run_stocks(stocks, sources, target_dir, args)
    finally:
        release_lock()


def _run_stocks(stocks, sources, target_dir, args):
    if len(stocks) == 1 and not sources:
        process_single_stock(stocks[0], target_dir, args)
        return 0

    print(f"📋 โหลดรายชื่อหุ้นทั้งหมด {len(stocks)} บริษัท: {', '.join(stocks)}"
          + (f" (จาก {', '.join(sources)})" if sources else ""), flush=True)
    failed = []
    for idx, s in enumerate(stocks, start=1):
        if STOP_FILE.exists():
            STOP_FILE.unlink(missing_ok=True)
            print(f"\n[stop] Stop requested: {idx - 1}/{len(stocks)} done; not run: {', '.join(stocks[idx - 1:])}", flush=True)
            break
        print(f"\n[{idx}/{len(stocks)}] >>> ประมวลผล: {s} <<<", flush=True)
        try:
            process_single_stock(s, target_dir, args)
        except Exception as e:
            failed.append(s)
            print(f"❌ เกิดข้อผิดพลาดกับหุ้น {s}: {e}", flush=True)
    if failed:
        print(f"\n⚠️ ล้มเหลว {len(failed)}/{len(stocks)}: {', '.join(failed)}", flush=True)
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())