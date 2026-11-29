#!/usr/bin/env python3
"""broker_portals.py - where broker papers are found on the web. Ported 2026-11-16 from
C:/ai/script/fetch_paper/download_analyst_consensus.py and download_sector_reports.py; only the reading part:
downloading, naming and storing are done by fetch_broker.py (staging -> publish -> lake).

  fetch_ticker_consensus(T)        Settrade IAA consensus page: coverage, rating, TP per broker + paper links
  fetch_extra_broker_papers(T, d)  Settrade research CMS, Finansia Syrus (FSSIA), Asia Plus (ASPS), Pi (PI), Yuanta
  fetch_sector_catalog()           Settrade business-analysis CSV: sector / industry papers

Polite (mydata_bot rule): one session, honest User-Agent, at least DELAY seconds between requests, no parallel
downloads. If a site refuses the bot, the caller records the failure and moves on; there is no workaround.
Settrade's page state (window.__NUXT__) is a JavaScript expression: it is evaluated by Node.js inside an empty
vm sandbox (no require, no file system, 5 s limit), never with new Function in the main Node context.
"""
import csv
import io
import json
import re
import subprocess
import threading
import time
import urllib.parse
from datetime import date, datetime, timedelta

import requests

UA = "MyData-research-bot/1.0 (personal stock research; polite, rate-limited)"
DELAY = 1.5                     # seconds between two requests to any site
HEADERS = {"User-Agent": UA, "Accept": "text/html,application/xhtml+xml,application/json;q=0.9,*/*;q=0.8",
           "Accept-Language": "th,en-US;q=0.9,en;q=0.8", "Referer": "https://www.settrade.com/"}
PDF_HEADERS = {"User-Agent": UA, "Accept": "application/pdf,*/*", "Referer": "https://www.settrade.com/"}
SECTOR_CSV_URL = "https://media.settrade.com/common/settrade/research-and-iaa/businessanalysis.csv"


class PoliteSession(requests.Session):
    """requests.Session that waits DELAY seconds between requests and always sends the honest User-Agent."""
    _lock = threading.Lock()
    _last = 0.0

    def __init__(self):
        super().__init__()
        self.headers["User-Agent"] = UA

    def request(self, method, url, *args, **kwargs):
        with PoliteSession._lock:
            wait = PoliteSession._last + DELAY - time.monotonic()
            if wait > 0:
                time.sleep(wait)
            PoliteSession._last = time.monotonic()
        hdrs = dict(kwargs.pop("headers", None) or {})
        hdrs["User-Agent"] = UA
        return super().request(method, url, *args, headers=hdrs, **kwargs)


SESSION = PoliteSession()


def log(msg: str):
    print(f"[{datetime.now():%Y-%m-%d %H:%M:%S}] {msg}", flush=True)


NODE_EVAL_SCRIPT = r"""
const vm = require('vm');
const code = require('fs').readFileSync(0, 'utf-8');
const box = Object.create(null);
const nuxt = vm.runInNewContext('(' + code + ')', box, {timeout: 5000});
const iaa = (((((nuxt || {}).state || {}).equity || {}).stock || {}).common || {}).iaaConsensus || null;
console.log(JSON.stringify(iaa));
"""


def parse_consensus_with_node(nuxt_code: str):
    """window.__NUXT__ = <expression>: evaluated in an empty vm sandbox; returns the iaaConsensus dict or None."""
    try:
        proc = subprocess.run(["node", "-e", NODE_EVAL_SCRIPT], input=nuxt_code, capture_output=True,
                              text=True, encoding="utf-8", timeout=15,
                              creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        if proc.returncode == 0 and proc.stdout.strip():
            return json.loads(proc.stdout)
    except Exception:
        pass
    return None


def download_pdf(url: str, dest, max_retries: int = 3):
    """url -> dest (a PDF, at least 512 bytes, %PDF header). Returns (ok, error)."""
    from pathlib import Path
    dest = Path(dest)
    dest.parent.mkdir(parents=True, exist_ok=True)
    err = ""
    for attempt in range(1, max_retries + 1):
        try:
            r = SESSION.get(url, headers=PDF_HEADERS, timeout=60, stream=True)
            if r.status_code != 200:
                err = f"HTTP {r.status_code}"
                if r.status_code in (401, 403, 404, 410, 429):
                    break                                   # refused or gone: no retry, no workaround
            else:
                tmp = dest.with_name(dest.name + ".tmp")
                with open(tmp, "wb") as f:
                    for chunk in r.iter_content(65536):
                        f.write(chunk)
                with open(tmp, "rb") as f:
                    head = f.read(5)
                if tmp.stat().st_size < 512 or not head.startswith(b"%PDF"):
                    tmp.unlink(missing_ok=True)
                    err = "not a PDF"
                    break
                tmp.replace(dest)
                return True, ""
        except Exception as e:
            err = f"{type(e).__name__}: {e}"
        time.sleep(1.5 * attempt)
    return False, err


def iso_date(s) -> str | None:
    """'2026-11-13T11:36:21+07:00' / '2026-11-13' / '23/01/2569' (Thai, Buddhist year) / '23/01/2026' -> 'YYYY-MM-DD'."""
    s = str(s or "").strip()
    m = re.match(r"(\d{4})-(\d{2})-(\d{2})", s)
    if m:
        y, mo, d = map(int, m.groups())
    else:
        m = re.match(r"(\d{1,2})/(\d{1,2})/(\d{4})$", s)
        if not m:
            return None
        d, mo, y = map(int, m.groups())
        if y >= 2400:
            y -= 543
    try:
        return date(y, mo, d).isoformat()
    except ValueError:
        return None


def sector_slug(name: str) -> str:
    """'Health Care Services' / 'Food & Beverage' -> English folder name without spaces."""
    return re.sub(r"[^A-Za-z0-9]+", "-", name).strip("-") or "Other"


def fetch_sector_catalog(update_only: bool = True) -> list[dict]:
    """Settrade business-analysis CSV -> one dict per paper. update_only: File_1 / *update* files (the weekly ones)."""
    r = SESSION.get(SECTOR_CSV_URL, headers=PDF_HEADERS, timeout=30)
    r.raise_for_status()
    items = []
    for row in csv.DictReader(io.StringIO(r.content.decode("utf-8-sig"))):
        sub = (row.get("SubSector") or "").strip()
        for k in range(1, 10):
            url = (row.get(f"File_{k}") or "").strip()
            if not url:
                continue
            fn = url.split("/")[-1].split("?")[0]
            is_update = k == 1 or "update" in fn.lower()
            if update_only and not is_update:
                continue
            items.append({"subsector": sub, "folder": sector_slug(sub), "sector": (row.get("Sector") or "").strip(),
                          "industry_group": (row.get("IndustryGroup") or "").strip(),
                          "research_house": (row.get("ResearchHouse") or "").strip(),
                          "publish_date": (row.get(f"Date_{k}") or "").strip(), "file_url": url, "filename": fn,
                          "is_update": is_update})
    return items


def parse_consensus_with_regex(html_text: str, ticker: str):
    """Pure Python regex fallback when Node is unavailable."""
    items = []
    # Match broker blocks containing PDF URLs
    matches = re.finditer(
        r'brokerName:\s*\"([^\"]+)\".*?(?:lastUpdateDate:\s*\"([^\"]+)\".*?)?(?:lastResearchURL|fullResearchURL):\s*\"(https?:[^\"]+?\.pdf)\"',
        html_text, re.DOTALL
    )
    for m in matches:
        broker = m.group(1).strip()
        date = (m.group(2) or "").strip()
        raw_url = m.group(3).strip()
        clean_url = raw_url.replace(r"\u002F", "/")
        filename = clean_url.split("/")[-1]
        items.append({
            "symbol": ticker.upper(),
            "brokerName": broker,
            "analystName": None,
            "recommend": None,
            "targetPrice": None,
            "lastUpdateDate": date,
            "lastResearchURL": clean_url,
            "filename": filename
        })
    return {"info": {"consensuses": items}}

def parse_iaa(ticker: str, iaa_data: dict | None) -> tuple[dict | None, list[dict], list[dict]]:
    """Parses Settrade iaaConsensus dict into (summary_data, research_items, raw_consensuses)."""
    if iaa_data is None:
        return None, [], []

    ticker_clean = ticker.strip().upper()
    raw_overall = (iaa_data.get("overall") or {}) if iaa_data else {}
    overall_list = (raw_overall.get("overall") or []) if isinstance(raw_overall, dict) else []
    overall_summary = (overall_list[0] or {}) if overall_list else {}

    info_section = (iaa_data.get("info") or {}) if iaa_data else {}
    consensuses = list((info_section.get("consensuses") if isinstance(info_section, dict) else None) or [])

    # Filter and construct research paper items
    research_items = []
    for c in consensuses:
        pdf_url = c.get("lastResearchURL") or c.get("fullResearchURL")
        if not pdf_url or not isinstance(pdf_url, str):
            continue

        pdf_url = pdf_url.replace(r"\u002F", "/")
        if not pdf_url.lower().endswith(".pdf"):
            continue

        filename = pdf_url.split("/")[-1].split("?")[0]
        broker_name = c.get("brokerName", "Unknown")
        analyst_name = c.get("analystName", "")
        recommend = c.get("recommend", "")
        target_price = c.get("targetPrice")
        last_update = c.get("lastUpdateDate", "")

        research_items.append({
            "ticker": ticker_clean,
            "broker": broker_name,
            "analyst": analyst_name,
            "recommend": recommend,
            "target_price": target_price,
            "publish_date": last_update,
            "filename": filename,
            "file_url": pdf_url
        })

    summary_data = {
        "ticker": ticker_clean,
        "fetch_timestamp": datetime.now().isoformat(),
        "total_coverage": overall_summary.get("totalCoverage", len(consensuses)),
        "buy_count": overall_summary.get("buy"),
        "hold_count": overall_summary.get("hold"),
        "sell_count": overall_summary.get("sell"),
        "last_price": overall_summary.get("lastPrice"),
        "median_target_price": overall_summary.get("medianTargetPrice"),
        "average_target_price": overall_summary.get("averageTargetPrice"),
        "bullish_percent": overall_summary.get("bullish"),
        "bearish_percent": overall_summary.get("bearish"),
        "available_papers_count": len(research_items)
    }

    return summary_data, research_items, consensuses


def fetch_ticker_consensus(ticker: str):
    """
    Fetches consensus data from Settrade for a specific ticker.
    Returns (summary_dict, list_of_research_items, raw_consensuses, parsed_by).
    """
    ticker_clean = ticker.strip().upper()
    url = f"https://www.settrade.com/th/equities/quote/{ticker_clean}/analyst-consensus"
    
    try:
        resp = SESSION.get(url, headers=HEADERS, timeout=20)
        if resp.status_code == 404:
            log(f"[-] [{ticker_clean}] Page not found (HTTP 404)")
            return None, [], [], "none"
        resp.raise_for_status()
    except Exception as e:
        log(f"[!] [{ticker_clean}] Failed to fetch web page: {e}")
        return None, [], [], "none"

    html_text = resp.text

    # Extract window.__NUXT__ snippet
    m = re.search(r'<script>\s*window\.__NUXT__\s*=\s*(.*?);\s*</script>', html_text, re.DOTALL)
    iaa_data = None
    parsed_by = "none"
    if m:
        nuxt_code = m.group(1)
        iaa_data = parse_consensus_with_node(nuxt_code)
        if iaa_data:
            parsed_by = "node"
    
    # Fallback to regex if Node.js was not available or failed
    if not iaa_data:
        iaa_data = parse_consensus_with_regex(html_text, ticker_clean)
        parsed_by = "regex"

    summary_data, research_items, consensuses = parse_iaa(ticker_clean, iaa_data)
    return summary_data, research_items, consensuses, parsed_by


def _is_within_since_days(pub_date: str, since_days: int) -> bool:
    """Returns True if pub_date (YYYY-MM-DD) is empty/unparseable or within since_days."""
    if not pub_date or since_days <= 0:
        return True
    try:
        d = date.fromisoformat(pub_date[:10])
        cutoff = date.today() - timedelta(days=since_days)
        return d >= cutoff
    except Exception:
        return True


def fetch_fnsyrus_papers(ticker: str, since_days: int = 30) -> list[dict]:
    """Fetches public company research PDFs for ticker from Finansia Syrus (fnsyrus.com)."""
    ticker_clean = ticker.strip().upper()
    url = f"https://www.fnsyrus.com/mc03/research/default.aspx?c=3&i=5&search={ticker_clean}"
    items = []
    seen_urls = set()
    try:
        resp = SESSION.get(url, headers=HEADERS, timeout=20)
        if resp.status_code != 200:
            return []
        for m in re.finditer(r"(/uploads/research/[^\s\"'<>]+\.pdf)", resp.text, re.I):
            rel = m.group(1)
            fn = rel.split("/")[-1]
            # Verify ticker matches (<TICKER>TB) or (<TICKER> TB) in filename
            if not re.search(rf"\({re.escape(ticker_clean)}\s*TB\)", fn, re.I):
                continue
            full_url = "https://www.fnsyrus.com" + rel
            if full_url in seen_urls:
                continue
            pub_date = ""
            m_dt = re.match(r"^(20\d{2})(\d{2})(\d{2})", fn)
            if m_dt:
                pub_date = f"{m_dt.group(1)}-{m_dt.group(2)}-{m_dt.group(3)}"
            if not _is_within_since_days(pub_date, since_days):
                continue
            seen_urls.add(full_url)
            items.append({
                "ticker": ticker_clean,
                "broker": "FSSIA",
                "analyst": "",
                "recommend": "",
                "target_price": None,
                "publish_date": pub_date,
                "filename": fn,
                "orig_filename": fn,
                "file_url": full_url,
            })
    except Exception as e:
        log(f"[!] [{ticker_clean}] FNSYRUS fetch warning: {e}")
    return items


def fetch_asp_papers(ticker: str, since_days: int = 30) -> list[dict]:
    """Fetches public company research PDFs for ticker from Asia Plus (asiaplus.co.th)."""
    ticker_clean = ticker.strip().upper()
    date_from = (date.today() - timedelta(days=since_days)).isoformat() if since_days > 0 else ""
    date_to = date.today().isoformat() if since_days > 0 else ""
    asp_headers = {
        **HEADERS,
        "Content-Type": "application/json",
        "x-base-url": f"api/research/category-filter?page=1&category=&date_form={date_from}&date_to={date_to}&sort=last&keyword={ticker_clean}",
    }
    items = []
    seen_urls = set()
    try:
        resp = SESSION.get("https://www.asiaplus.co.th/api", headers=asp_headers, timeout=20)
        if resp.status_code != 200:
            return []
        rows = ((resp.json().get("data") or {}).get("data") or {}).get("data") or []
        for r in rows:
            title = (r.get("title") or "").strip()
            if not re.match(rf"^{re.escape(ticker_clean)}\b", title, re.I):
                continue
            raw_files_str = r.get("raw_file")
            if not raw_files_str:
                continue
            try:
                raw_files = json.loads(raw_files_str) if isinstance(raw_files_str, str) else raw_files_str
            except Exception:
                continue
            if not raw_files or not isinstance(raw_files, list):
                continue
            rel_pdf = raw_files[0]
            if not rel_pdf or not str(rel_pdf).lower().endswith(".pdf"):
                continue
            full_url = f"https://www.asiaplus.co.th/api/image?imageUrl={rel_pdf}"
            if full_url in seen_urls:
                continue
            pub_date = (r.get("start_date") or r.get("created_at") or "")[:10]
            if not _is_within_since_days(pub_date, since_days):
                continue
            seen_urls.add(full_url)
            ymd = pub_date.replace("-", "") if len(pub_date) == 10 else ""
            orig_fn = str(rel_pdf).split("/")[-1]
            fn = f"{ymd}_ASPS_{ticker_clean}_{orig_fn}" if ymd else f"ASPS_{ticker_clean}_{orig_fn}"
            items.append({
                "ticker": ticker_clean,
                "broker": "ASPS",
                "analyst": "",
                "recommend": "",
                "target_price": None,
                "publish_date": pub_date,
                "filename": fn,
                "orig_filename": orig_fn,
                "file_url": full_url,
            })
    except Exception as e:
        log(f"[!] [{ticker_clean}] ASP fetch warning: {e}")
    return items


def fetch_pi_papers(ticker: str, since_days: int = 30) -> list[dict]:
    """Fetches public company research PDFs for ticker from Pi Financial (pi.financial)."""
    ticker_clean = ticker.strip().upper()
    date_from = (
        (date.today() - timedelta(days=since_days)).isoformat()
        if since_days > 0
        else f"{datetime.now().year - 1}-01-01"
    )
    params = {
        "categoryId": "40415278-230f-4d93-8603-c099b9b0a393",
        "dateFrom": date_from,
        "dateTo": f"{datetime.now().year}-12-31",
        "symbol": ticker_clean.lower(),
        "limit": 20,
    }
    items = []
    seen_urls = set()
    try:
        resp = SESSION.get("https://www.pi.financial/api/insight-articles", params=params, headers=HEADERS, timeout=20)
        if resp.status_code != 200:
            return []
        rows = (resp.json().get("response") or {}).get("data") or []
        for r in rows:
            title = (r.get("title") or "").strip()
            if not re.match(rf"^{re.escape(ticker_clean)}\b", title, re.I):
                continue
            rep_url = r.get("reportUrl")
            if not rep_url or rep_url in seen_urls:
                continue
            pub_date = (r.get("publishedDate") or "")[:10]
            if not _is_within_since_days(pub_date, since_days):
                continue
            seen_urls.add(rep_url)
            ymd = pub_date.replace("-", "") if len(pub_date) == 10 else ""
            asset_id = str(rep_url).rstrip("/").split("/")[-1][:8]
            fn = f"{ymd}_PI_{ticker_clean}_{asset_id}.pdf" if ymd else f"PI_{ticker_clean}_{asset_id}.pdf"
            items.append({
                "ticker": ticker_clean,
                "broker": "PI",
                "analyst": "",
                "recommend": "",
                "target_price": None,
                "publish_date": pub_date,
                "filename": fn,
                "orig_filename": f"{asset_id}.pdf",
                "file_url": rep_url,
            })
    except Exception as e:
        log(f"[!] [{ticker_clean}] PI fetch warning: {e}")
    return items


_YUANTA_PORTAL_CACHE: list[dict] | None = None
YUANTA_BASE_URL = "https://cms.yuanta.co.th/newresearchcenter/"


def parse_yuanta_portal_html(html: str) -> list[dict]:
    """Parses Yuanta research.php HTML table rows into structured paper dicts."""
    rows = re.findall(
        r"<tr[^>]*>.*?(\d{2}/\d{2}/\d{4}).*?<a\s+href=(openfile\.php\?file=[^\s>\"']+)[^>]*>(.*?)</a>",
        html,
        re.S | re.I,
    )
    parsed = []
    seen_files = set()
    for dt_str, href, raw_title in rows:
        title = re.sub(r"<[^>]+>", " ", raw_title)
        title = re.sub(r"\s+", " ", title).strip()
        qs = urllib.parse.parse_qs(urllib.parse.urlparse(href).query)
        orig_file = re.sub(r'[\\/*?:"<>|]+', "_", (qs.get("file") or [""])[0]).strip()
        if not orig_file or orig_file in seen_files:
            continue
        # Keep only company research (7_*) and analyst notes (a4_*)
        if not orig_file.lower().startswith(("7_", "a4_")):
            continue
        if not orig_file.lower().endswith(".pdf"):
            orig_file += ".pdf"

        m_tk = re.match(r"^([A-Z0-9&-]{2,10})\s*[-–]", title, re.I)
        if not m_tk:
            continue
        ticker = m_tk.group(1).strip().upper()

        d_str, m_str, y_str = dt_str.split("/")
        y_int = int(y_str)
        if y_int >= 2500:
            y_int -= 543
        pub_date = f"{y_int:04d}-{int(m_str):02d}-{int(d_str):02d}"
        ymd = f"{y_int:04d}{int(m_str):02d}{int(d_str):02d}"

        # Normalize URL without session-specific striu token
        doc_id = (qs.get("id") or [""])[0]
        clean_href = f"openfile.php?file={orig_file}&id={doc_id}&channel=web&striu=" if doc_id else href.split("&striu=")[0] + "&striu="
        full_url = urllib.parse.urljoin(YUANTA_BASE_URL, clean_href)
        seen_files.add(orig_file)

        fn = f"YUANTA_{ticker}_{ymd}_{orig_file}"
        parsed.append({
            "ticker": ticker,
            "broker": "YUANTA",
            "analyst": "",
            "recommend": "",
            "target_price": None,
            "publish_date": pub_date,
            "filename": fn,
            "orig_filename": orig_file,
            "title": title,
            "file_url": full_url,
        })
    return parsed


def _get_yuanta_portal_index() -> list[dict]:
    """Fetches and caches Yuanta type=7 (Company) and type=a4 (Analyst Note) index pages once per run."""
    global _YUANTA_PORTAL_CACHE
    if _YUANTA_PORTAL_CACHE is not None:
        return _YUANTA_PORTAL_CACHE
    combined: list[dict] = []
    seen_orig = set()
    for rtype in ("7", "a4"):
        url = f"{YUANTA_BASE_URL}research.php?type={rtype}&language=T"
        try:
            resp = SESSION.get(url, headers=HEADERS, timeout=20)
            if resp.status_code == 200:
                for it in parse_yuanta_portal_html(resp.text):
                    if it["orig_filename"] not in seen_orig:
                        seen_orig.add(it["orig_filename"])
                        combined.append(it)
        except Exception as e:
            log(f"[!] Yuanta portal index (type={rtype}) warning: {e}")
    _YUANTA_PORTAL_CACHE = combined
    return _YUANTA_PORTAL_CACHE


def fetch_yuanta_papers(ticker: str, since_days: int = 30) -> list[dict]:
    """Fetches public company research PDFs for ticker from Yuanta (cms.yuanta.co.th) within since_days."""
    ticker_clean = ticker.strip().upper()
    items = []
    seen_orig = set()

    # 1. Check cached recent index (type=7 & type=a4)
    for it in _get_yuanta_portal_index():
        if it["ticker"] == ticker_clean and _is_within_since_days(it["publish_date"], since_days):
            seen_orig.add(it["orig_filename"])
            items.append(dict(it))

    return items


_SETTRADE_CMS_SESSION: PoliteSession | None = None
_SETTRADE_PAGE_PDF_CACHE: dict[str, str] = {}
SETTRADE_STOCK_CATE_UUID = "c2b75714-6f90-4680-92cb-320c2492f099"
SETTRADE_CMS_HEADERS = {
    **HEADERS,
    "Accept": "application/json, text/plain, */*",
    "Referer": "https://www.settrade.com/th/research/analyst-research/main",
    "x-channel": "WEB_SETTRADE",
}


def _get_settrade_cms_session() -> PoliteSession:
    global _SETTRADE_CMS_SESSION
    if _SETTRADE_CMS_SESSION is None:
        s = SESSION
        try:
            s.get("https://www.settrade.com/th/research/analyst-research/main", headers=HEADERS, timeout=20)
        except Exception:
            pass
        _SETTRADE_CMS_SESSION = s
    return _SETTRADE_CMS_SESSION


def _resolve_settrade_cms_pdf(session: PoliteSession, page_url: str) -> str:
    if not page_url:
        return ""
    if page_url in _SETTRADE_PAGE_PDF_CACHE:
        return _SETTRADE_PAGE_PDF_CACHE[page_url]
    path = urllib.parse.urlparse(page_url).path
    if not path:
        return ""
    try:
        resp = session.get(
            "https://www.settrade.com/api/cms/v1/pages/path",
            params={"path": path, "device": "Desktop"},
            headers=SETTRADE_CMS_HEADERS,
            timeout=20,
        )
        if resp.status_code == 200 and resp.text:
            rd = (resp.json().get("body") or {}).get("researchDetail") or {}
            file_url = (rd.get("fileUrl") or "").strip()
            _SETTRADE_PAGE_PDF_CACHE[page_url] = file_url
            return file_url
    except Exception:
        pass
    return ""


def fetch_settrade_research_papers(ticker: str, since_days: int = 30) -> list[dict]:
    """Fetches broker research PDFs for ticker from Settrade Analyst Research CMS within since_days."""
    ticker_clean = ticker.strip().upper()
    days = since_days if since_days > 0 else 30
    start_dt = (date.today() - timedelta(days=days)).strftime("%d/%m/%Y")
    end_dt = date.today().strftime("%d/%m/%Y")
    params = {
        "cate": SETTRADE_STOCK_CATE_UUID,
        "symbol": ticker_clean,
        "startDate": start_dt,
        "endDate": end_dt,
        "pageIndex": 0,
        "pageSize": 50,
    }
    items = []
    seen_urls = set()
    try:
        session = _get_settrade_cms_session()
        resp = session.get(
            "https://www.settrade.com/api/cms/v1/research-settrade/search",
            params=params,
            headers=SETTRADE_CMS_HEADERS,
            timeout=20,
        )
        if resp.status_code != 200 or not resp.text:
            return []
        rows = ((resp.json().get("researchItems") or {}).get("items")) or []
        for r in rows:
            sym_raw = (r.get("symbol") or "").strip().upper()
            sym_tokens = [p.strip() for p in re.split(r"[,;\s]+", sym_raw) if p.strip()]
            title = (r.get("title") or "").strip()
            if ticker_clean not in sym_tokens and f"({ticker_clean})" not in title.upper():
                continue
            pub_date = (r.get("stratDate") or "")[:10]
            if not _is_within_since_days(pub_date, since_days):
                continue
            page_url = (r.get("url") or "").strip()
            file_url = _resolve_settrade_cms_pdf(session, page_url)
            if not file_url or not file_url.lower().endswith(".pdf") or file_url in seen_urls:
                continue
            seen_urls.add(file_url)
            ymd = pub_date.replace("-", "") if len(pub_date) == 10 else "00000000"
            source = re.sub(r'[\\/*?:"<>|\s]+', "_", (r.get("source") or "SETTRADE").strip()).strip("_")
            orig_fn = urllib.parse.unquote(file_url.split("/")[-1].split("?")[0])
            clean_orig = re.sub(r'[\\/*?:"<>|\s]+', "_", orig_fn).strip("_")
            if not clean_orig.lower().endswith(".pdf"):
                clean_orig += ".pdf"
            if ticker_clean not in clean_orig.upper():
                fn = f"{ymd}_{source}_{ticker_clean}_{clean_orig}"
            else:
                fn = f"{ymd}_{source}_{clean_orig}"
            items.append({
                "ticker": ticker_clean,
                "broker": r.get("source") or "SETTRADE",
                "analyst": "",
                "recommend": "",
                "target_price": None,
                "publish_date": pub_date,
                "filename": fn,
                "orig_filename": clean_orig,
                "title": title,
                "page_url": page_url,
                "file_url": file_url,
            })
    except Exception as e:
        log(f"[!] [{ticker_clean}] Settrade CMS fetch warning: {e}")
    return items


def fetch_extra_broker_papers(ticker: str, since_days: int = 30) -> list[dict]:
    """Aggregates public research papers from Settrade CMS, FNSYRUS, ASPS, PI, and YUANTA within since_days."""
    out = []
    for fn in (fetch_settrade_research_papers, fetch_fnsyrus_papers, fetch_asp_papers, fetch_pi_papers, fetch_yuanta_papers):
        out.extend(fn(ticker, since_days=since_days))
    return out
