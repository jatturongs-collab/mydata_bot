#!/usr/bin/env python3
"""broker_email.py - broker papers that arrive by email. Ported 2026-11-16 from C:/ai/script/fetch_email
(fetch_gmail_bls.py, fetch_ks.ps1, fetch_ks_email.py); storing is done by fetch_broker.publish().

  Gmail (IMAP, GMAIL_USER / GMAIL_APP_PASSWORD in mydata_bot/.env - read by common.load_env, never printed)
    Bualuang  research@service.bualuang.co.th   "Research : ..."   -> each "<TICKER> - ... อ่านฉบับเต็ม" link
    Yuanta    noreply@yuanta.co.th              "บทวิเคราะห์ประจำวัน" -> each "- <TICKER> - ... ข้อมูลเพิ่มเติมคลิก" PDF
  Outlook (Kasikorn, noreply@kasikornsecurities.com) through ks_outlook.ps1: list -> save -> delete
    "KS: <TICKER> ..." -> PDF attachments; "KS: Healthcare Sector ..." -> <lake>/etc/sectors/Hospital/

An email is moved to Trash (Gmail) / Deleted Items (Outlook) ONLY when every paper in it for a known stock was
published to the lake or was already there. A failed download keeps the email for the next run (the old scripts
trashed it anyway). Emails whose papers are all for stocks outside known_tickers() are left untouched.
"""
import datetime as dt
import email
import email.utils
import imaplib
import json
import re
import subprocess
from email.header import decode_header
from pathlib import Path

import broker_portals as P
from common import LAKE, ROOT, load_env, queue

KS_PS1 = Path(__file__).with_name("ks_outlook.ps1")
KS_SECTOR_FOLDER = "Hospital"          # where the old script filed "KS: Healthcare Sector" (data/sector/Hospital)
NOT_TICKERS = {
    "SECTOR", "STRATEGY", "DAILY", "VIEW", "TIMING", "PACK", "TRACKING", "UPDATE", "CUSTOMER", "SERVICE",
    "OUTPERFORM", "NEUTRAL", "UNDERPERFORM", "BUY", "HOLD", "SELL", "REVISED", "FILE", "ATTACHED", "QUICK", "FLASH",
    "STOP", "LOSS", "PM", "AM", "TH", "EN", "INDEX", "SET", "SET50", "MARKET", "FUNDAMENTAL", "MOMENTUM", "MACRO",
    "WEEKLY", "BIWEEKLY", "REPORT", "RESEARCH", "BLS", "YUANTA", "NOTE", "KS"}


def known_tickers():
    """Stocks whose emailed papers are kept: the queue (holdlist + watchlist, blacklist out) plus every stock that
    already has a folder in <lake>/TH/."""
    out = set(queue())
    th = LAKE / "TH"
    if th.is_dir():
        out |= {p.name.upper() for p in th.iterdir() if p.is_dir() and not p.name.startswith(("_", "."))}
    return out - NOT_TICKERS


def gmail_credentials():
    env = load_env()
    return env.get("GMAIL_USER", ""), env.get("GMAIL_APP_PASSWORD", "")


def download_email_pdf(url: str, dest_dir: Path, prefix: str):
    """Follow a (tracking) link to the PDF; save as <prefix><original name>. Returns (path or None, error)."""
    try:
        r = P.SESSION.get(url, headers=P.PDF_HEADERS, timeout=45, allow_redirects=True)
    except Exception as e:
        return None, f"{type(e).__name__}: {e}"
    if r.status_code != 200 or not r.content.startswith(b"%PDF") or len(r.content) < 512:
        return None, f"HTTP {r.status_code}, not a PDF"
    m = re.search(r'filename\*?=(?:UTF-8\'\')?"?([^";]+)"?', r.headers.get("Content-Disposition") or "", re.I)
    orig = (m.group(1).strip() if m else "") or r.url.split("/")[-1].split("?")[0] or "paper.pdf"
    orig = re.sub(r'[\\/*?:"<>|\r\n]+', "_", orig).strip()
    if not orig.lower().endswith(".pdf"):
        orig += ".pdf"
    name = orig if orig.upper().startswith(prefix.upper()) else prefix + orig
    dest_dir.mkdir(parents=True, exist_ok=True)
    path = dest_dir / name
    path.write_bytes(r.content)
    return path, ""


def ks_ticker(subject: str, stocks: set):
    """'KS: PR9 (Outperform) - ...' -> 'PR9'; 'KS: (แก้ไข BCH) ...' -> 'BCH'; 'KS: Healthcare Sector ...' -> sector
    marker; macro / strategy / unknown -> None. Port of Get-KSTicker in fetch_ks.ps1."""
    m = re.match(r"^\s*KS\s*:\s*(.*)$", subject or "")
    if not m:
        return None
    after = m.group(1).strip()
    if re.match(r"^Healthcare Sector\b", after, re.I):
        return "__HEALTHCARE_SECTOR__"
    p = re.match(r"^\((.*?)\)", after)
    if p:
        for tok in re.findall(r"[A-Za-z0-9&-]+", p.group(1)):
            t = tok.strip("&-").upper()
            if t in stocks and t not in NOT_TICKERS:
                return t
    header = re.split(r"\s+-\s+", after, maxsplit=1)[0].strip()
    if re.search(r"\b(Sector|Strategy|Timing|Daily View|Stat Pack|Tracking|Flight Watch|Outbreak Tracker|"
                 r"W\(Hole\) in One|Fundamental Momentum|Customer Service)\b", header, re.I):
        return None
    for tok in re.findall(r"[A-Za-z0-9&-]+", header):
        t = tok.strip("&-").upper()
        if t in stocks and t not in NOT_TICKERS:
            return t
    return None


def run_ks(mode: str, **args) -> list[dict]:
    """ks_outlook.ps1 -Mode list|save|delete; returns its JSON lines."""
    cmd = ["powershell.exe", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-File", str(KS_PS1),
           "-Mode", mode]
    for k, v in args.items():
        cmd += [f"-{k}", str(v)]
    p = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=900,
                       stdin=subprocess.DEVNULL, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    out = [json.loads(l) for l in p.stdout.splitlines() if l.startswith("{")]
    if p.returncode != 0:
        raise RuntimeError(f"ks_outlook.ps1 {mode} failed ({p.returncode}): {(p.stderr or p.stdout)[-300:]}")
    return out


def decode_mime_str(val: str | None) -> str:
    if not val:
        return ""
    out = []
    for part, enc in decode_header(val):
        if isinstance(part, bytes):
            out.append(part.decode(enc or "utf-8", errors="replace"))
        else:
            out.append(str(part))
    return "".join(out).strip()


def parse_email_date(msg, subject: str = "") -> str:
    # If subject has DD/MM/YYYY (e.g. FW: บทวิเคราะห์ประจำวัน 07/10/2026), use the original report date
    m_sub = re.search(r"\b(\d{2})/(\d{2})/(20\d{2})\b", subject or "")
    if m_sub:
        try:
            d_obj = dt.date(int(m_sub.group(3)), int(m_sub.group(2)), int(m_sub.group(1)))
            return d_obj.isoformat()
        except ValueError:
            pass
    date_hdr = msg.get("Date")
    if date_hdr:
        try:
            dt_obj = email.utils.parsedate_to_datetime(date_hdr)
            return dt_obj.strftime("%Y-%m-%d")
        except Exception:
            pass
    return dt.date.today().strftime("%Y-%m-%d")


def get_html_body(msg) -> str:
    html_parts, plain_parts = [], []
    if msg.is_multipart():
        for part in msg.walk():
            ct = part.get_content_type()
            cd = str(part.get("Content-Disposition") or "")
            if "attachment" in cd.lower():
                continue
            payload = part.get_payload(decode=True)
            if not payload:
                continue
            charset = part.get_content_charset() or "utf-8"
            try:
                text = payload.decode(charset, errors="replace")
            except LookupError:
                text = payload.decode("utf-8", errors="replace")
            if ct == "text/html":
                html_parts.append(text)
            elif ct == "text/plain":
                plain_parts.append(text)
    else:
        payload = msg.get_payload(decode=True)
        if payload:
            charset = msg.get_content_charset() or "utf-8"
            try:
                html_parts.append(payload.decode(charset, errors="replace"))
            except LookupError:
                html_parts.append(payload.decode("utf-8", errors="replace"))
    return "\n".join(html_parts) if html_parts else "\n".join(plain_parts)


def extract_bls_items(subject: str, html: str, known_tickers: set[str]) -> list[tuple[str, str]]:
    """Returns list of (ticker, url) from a BLS research email."""
    results: list[tuple[str, str]] = []

    # Replace <a href="...">...อ่านฉบับเต็ม...</a> with marker
    marked = re.sub(
        r'<a[^>]+href=["\']([^"\']+)["\'][^>]*>(?:(?!</a).)*?อ่านฉบับเต็ม(?:(?!</a).)*?</a>',
        r" [BLS_LINK:\1] ",
        html,
        flags=re.S | re.I,
    )
    marked = re.sub(r"<style[^>]*>.*?</style>", " ", marked, flags=re.S | re.I)
    text = re.sub(r"<[^>]+>", " ", marked)
    text = re.sub(r"&nbsp;|&#160;", " ", text)
    text = re.sub(r"\s+", " ", text)

    # Fallback ticker from subject: "Research : N รายงานใหม่ - <TICKER> - ..."
    subj_ticker = None
    m_sub = re.search(r"Research\s*:.*?\-\s*([A-Z0-9&-]{2,10})\s*\-", subject, re.I)
    if m_sub:
        cand = m_sub.group(1).strip().upper()
        if cand in known_tickers:
            subj_ticker = cand

    segments = text.split("[BLS_LINK:")
    for i in range(len(segments) - 1):
        before = segments[i]
        rest = segments[i + 1]
        url_end = rest.find("]")
        if url_end == -1:
            continue
        url = rest[:url_end].strip().replace("&amp;", "&")
        window = before[-450:]

        # Look for "<TICKER> - " or "<TICKER>- " in the window preceding อ่านฉบับเต็ม
        found_ticker = None
        for m_tk in re.finditer(r"\b([A-Z][A-Z0-9&-]{1,9}?)\s*-\s+", window):
            cand = m_tk.group(1).strip().upper()
            if cand in known_tickers:
                found_ticker = cand
        if not found_ticker and len(segments) == 2 and subj_ticker:
            found_ticker = subj_ticker

        if found_ticker and url:
            results.append((found_ticker, url))

    return results


def extract_yuanta_items(html: str, known_tickers: set[str]) -> list[tuple[str, str]]:
    """Returns list of (ticker, pdf_url) from a Yuanta daily research email."""
    results: list[tuple[str, str]] = []

    marked = re.sub(
        r'<a[^>]+href=["\'](https?://cms\.yuanta\.co\.th/emt/[^"\']+\.pdf)["\'][^>]*>',
        r" [YUANTA_PDF:\1] ",
        html,
        flags=re.S | re.I,
    )
    marked = re.sub(r"<style[^>]*>.*?</style>", " ", marked, flags=re.S | re.I)
    text = re.sub(r"<[^>]+>", " ", marked)
    text = re.sub(r"&nbsp;|&#160;", " ", text)
    text = re.sub(r"\s+", " ", text)

    # Focus on section starting from บทวิเคราะห์หุ้นรายตัว (or ความเห็นนักวิเคราะห์) if present
    start_idx = text.find("บทวิเคราะห์หุ้นรายตัว")
    if start_idx == -1:
        start_idx = text.find("ความเห็นนักวิเคราะห์")
    if start_idx == -1:
        return results

    sec_text = text[start_idx:]
    tech_idx = sec_text.find("บทวิเคราะห์ทางเทคนิค")
    if tech_idx != -1:
        sec_text = sec_text[:tech_idx]
    segments = sec_text.split("[YUANTA_PDF:")
    for i in range(len(segments) - 1):
        before = segments[i]
        rest = segments[i + 1]
        url_end = rest.find("]")
        if url_end == -1:
            continue
        pdf_url = rest[:url_end].strip().replace("&amp;", "&")
        window = before[-350:]

        found_ticker = None
        for m_tk in re.finditer(r"-\s*([A-Z][A-Z0-9&-]{1,9})\s*-", window):
            cand = m_tk.group(1).strip().upper()
            if cand in known_tickers:
                found_ticker = cand

        if found_ticker and pdf_url:
            results.append((found_ticker, pdf_url))

    return results


def trash_message(M: imaplib.IMAP4_SSL, msg_id: bytes) -> None:
    try:
        M.store(msg_id, "+X-GM-LABELS", "\\Trash")
    except Exception:
        pass
    M.store(msg_id, "+FLAGS", "\\Deleted")


def sort_ids_by_report_date(M: imaplib.IMAP4_SSL, ids: list[bytes], limit: int = 0) -> list[bytes]:
    """Fetch headers in batches, sort message IDs by parsed report date (newest first), then apply limit."""
    if not ids:
        return []
    dated: list[tuple[int, str, int, bytes]] = []
    chunk_size = 100
    for i in range(0, len(ids), chunk_size):
        chunk = ids[i : i + chunk_size]
        _, h_data = M.fetch(b",".join(chunk), "(BODY.PEEK[HEADER.FIELDS (FROM SUBJECT DATE)])")
        if not h_data:
            continue
        for item in h_data:
            if not isinstance(item, tuple) or len(item) < 2:
                continue
            m_seq = re.match(rb"^(\d+)\s", item[0])
            if not m_seq:
                continue
            mid = m_seq.group(1)
            msg = email.message_from_bytes(item[1])
            subj = decode_mime_str(msg.get("Subject"))
            r_date = parse_email_date(msg, subj)
            if "gold corner" in subj.lower():
                prio = 0
            elif subj.lower().startswith("fw:") and not re.search(r"\b\d{2}/\d{2}/20\d{2}\b", subj):
                prio = 1
            else:
                prio = 2
            dated.append((prio, r_date, int(mid), mid))
    dated.sort(key=lambda x: (x[0], x[1], x[2]), reverse=True)
    sorted_ids = [x[3] for x in dated]
    return sorted_ids[:limit] if limit > 0 else sorted_ids
