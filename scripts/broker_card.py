#!/usr/bin/env python3
"""broker_card.py - text and reading card of one broker / research PDF. Ported 2026-11-16 from
C:/ai/script/fetch_paper/paper_pack.py (card_text, Thai repair, date and broker detection); folder walking,
_pack/ and index.json are gone - fetch_broker.py stores everything in the data lake and broker_research.db.

card (<name>.card.md beside the PDF), at most ~4,500 chars:
    ## Header   sector, date, report type, rating, target, close, upside - when printed on page 1
    ## What's new? / Our view / Investment Topics / Flash Points ...  the summary box, wrapped bullets joined
    ## Page 1   the body paragraphs (no disclaimer, analyst block, sidebar, table)
Broker papers are opinion (references/): context and cross-checks, never a figure in a report.
"""
import datetime as dt
import os
import re
import shutil
import subprocess
import tempfile

CARD_CHARS = 4500
CARD_VERSION = 4         # raise when card_text() changes: every card is rebuilt and its text refreshed in the DB

try:
    import pymupdf
except ImportError:
    try:
        import fitz as pymupdf
    except ImportError:
        pymupdf = None

# glyphs that legacy fonts leave in extracted Thai text
FIX = [("\u0477", "\u0e48"), ("\u0478", "\u0e49"), ("\u049f", "\u0e49"), ("\u0479", "\u0e4a"), ("\u047a", "\u0e4b"),
       ("\u0e4d\u0e32", "\u0e33")]
RE_DOUBLE = re.compile(r"([\u0e31\u0e34-\u0e3a\u0e47-\u0e4e])\1+")
RE_JUNK = re.compile(r"[\u00b9\u00ba\u00d7\ufffd\uf000-\uf8ff\u200b-\u200d]")
RE_SPACE_AM = re.compile(r"(?<=[\u0e01-\u0e2e\u0e48-\u0e4b]) +(?=[\u0e33\u0e48-\u0e4b\u0e31\u0e34-\u0e3a])")   # "ก ำไร", "ต ่ำ"
RE_PAGE = re.compile(r"\[\[หน้า (\d+)\]\]")
RE_DROP = re.compile(
    r"disclaimer|underwriter|financial instruments|prospectus|or its affiliates|should study the information|"
    r"securities mentioned|including but not limit|depositary receipt|structured notes|related document before|"
    r"PREPARED BY|ANALYST CERTIFICATION|FOUND AT THE END|License no|@[\w.-]+\.(com|co\.th)|\+66 ?\d|"
    r"Fundamental Investment Analyst|^Analyst\b|^Source ?:|ข้อมูลนี้จัดทำ|การลงทุนมีความเสี่ยง|ธุรกรรมที่มีส่วนได้เสีย|"
    r"Kasikorn Securities Public|KS EQUITY|^RESEARCH\s*$|\d+ of \d+|"
    # derivative-warrant / structured-note notices (Yuanta prints one on top of page 1), US-distribution notices
    r"ใบสำคัญแสดงสิทธิ|อนุพันธ์แฝง|Derivative Warrants?|Market Maker|structured?\s+notes?\b|หนังสือชี้ชวน|ก่อนการตัดสินใจลงทุน|"
    r"foreign broker-dealer|registered in the USA|Rule 15a-6|important disclosures|"
    # analyst contact / registration
    r"^Research Analyst|Registration No|เลขทะเบียนนักวิเคราะห์|^จัดทำโดย|นักวิเคราะห์ปัจจัยพื้นฐาน|,\s*IAA\b|^E-?mail\b|^Tel\b|^ID\s+\d|"
    r"^ที่มา\s*:|^Source\s*:|"
    # sidebar labels that carry no value of their own
    r"^Investment fundamentals|^Valuation\s*:|^Maintain (Rating|Target)|^Share price perf|^Rel\. to SET|^(OVER|UNDER)WEIGHT$|"
    r"^แนวโน้มราคา|^แนวรับ|^แนวต้าน|^Technical Chart|"
    # broker letterhead / page counters / LHS label column
    r"เลขที่ \d+.*(ถนน|แขวง|อาคาร)|โทร\.?\s*0\d|หน้า \d+ จาก \d+|^Fundamental Analyst|\|\s*COMPANY FOCUS|"
    r"^[A-Z0-9 &().,'-]+ (PCL|PUBLIC COMPANY LIMITED)\.?$", re.I)
# sidebar "label <value>" pairs: the label is dropped, and the value line after it when the label has none inline
RE_KV = re.compile(
    r"^(Bloomberg code|Reuters code|Market cap(?:itali[sz]ation)?|Corporate Gov\.?\s*Rating|CG Scor(?:e|ing)|SET ESG Ratings?|"
    r"Anti-?corruption[^:]*|\d+[MD]?[- ]?(?:day )?avg\.?[^:(]*|Outstanding shares|No\. of shares[^:]*|Free float|Foreign limit|"
    r"Par value|CHANGE IN TP|TP vs CONSENSUS|TICKER|VALUATION|TOTAL SHARES)\s*(?:\([^)]*\))?\s*:?\s*(.*)$", re.I)
# blocks skipped whole: (start, end) - the end line is skipped too; None = up to the next blank line
BLOCKS = [(re.compile(r"^Research Analyst|^Analyst\s*:?\s*$|^จัดทำโดย", re.I), None),
          (re.compile(r"^Major shareholders", re.I), re.compile(r"^Source\b|^ที่มา"))]
# the start of the forecast table / chart: nothing after it on the page is prose
RE_TABLE = re.compile(r"^(Financial outlook|KEY STOCK DATA|Year to Dec|Year end Dec|YE Dec|Company Financials|"
                      r"Financial (summary|highlights)|Key financials|Price chart|Share price perf|Technical Chart|EPS \(บาท\)|"
                      r"Company profile|Key statistics|STOCK INFORMATION|FORECASTS & VALUATION)", re.I)
# summary-box headings, in the words each broker uses
SECTION_HEADS = [(r"what[’'`]?s new\??", "What’s new?"), (r"our view", "Our view"),
                 (r"investment topics?", "Investment Topics"), (r"valuation and recommendation", "Valuation and Recommendation"),
                 (r"flash points?", "Flash Points"), (r"impact insight", "Impact Insight"), (r"execution", "Execution"),
                 (r"(?:key |investment )?highlights?", "Highlights"), (r"investment (?:thesis|summary)", "Investment Summary")]
RE_HEAD = [(re.compile(r"^(?:%s)\s*:?$" % rx, re.I), name) for rx, name in SECTION_HEADS]
RE_BULLET = re.compile(r"^[►•▪■●◆❖➢➤▶]\s*")
RATING_WORDS = r"STRONG BUY|TRADING BUY|TBUY|BUY|HOLD|SELL|REDUCE|NEUTRAL|ACCUMULATE|OUTPERFORM|UNDERPERFORM|SWITCH|TAKE PROFIT"
RE_RATING = re.compile(r"^(?:\((?:unchanged|maintained?|upgraded?|downgraded?|new|initiated?)\)\s*)?(%s)\b(?:\s*\([^)]*\))?$" % RATING_WORDS, re.I)
RE_NUM = re.compile(r"^(?:\((?:unchanged|maintained?|new|revised|raised|cut)\)\s*)?(?:THB|Bt\.?|฿)?\s*\d[\d,]*(?:\.\d+)?\s*(?:บาท)?$", re.I)
RE_PCT = re.compile(r"^[+\-−]?\s*\d+(?:\.\d+)?\s*%$")
RE_TYPE = re.compile(r"^(company (update|report|note)|earnings (review|preview|results?)|results? (flash|review|preview)|flash ?note|"
                     r"analyst note|quick (update|note)|update|equity research\s*[-–]\s*.+|sector (update|report)|"
                     r"initiation(?: of coverage)?|trading idea)$", re.I)
# header fields: (field, whole-line regex - the last group is the inline value, value check)
HDR_LABELS = [
    ("sector", re.compile(r"^(?:Thailand\s*:|Sector\s*:?|THAILAND\s*/)\s*(.*)$", re.I),
     re.compile(r"^[A-Za-z][A-Za-z &/,.-]{1,40}$")),                  # LHS: "SECTOR" then "HEALTH" on the next line
    ("tp_up", re.compile(r"^Target Price\s*/\s*Upside\s*:?\s*(.*)$", re.I), re.compile(r"^.+/.+%$")),
    ("prev", re.compile(r"^(?:Previous Target(?: Price)?|Previous TP|PRIOR TP|Prior target)\s*(?:\(THB\))?\s*:?\s*(.*)$", re.I), RE_NUM),
    ("target", re.compile(r"^(?:12M Target(?: Price)?|Target Price|Fair (?:price|value)|Target)\s*(?:\(THB\))?\s*:?\s*(.*)$", re.I), RE_NUM),
    ("upside", re.compile(r"^(?:TP upside \(downside\)|UP/DOWNSIDE|Upside \(Downside\)|Upside)\s*:?\s*(.*)$", re.I), RE_PCT),
    ("close", re.compile(r"^(?:Price \(THB\)|CLOSE|Close price|Last price|Close)\s*:?\s*(.*)$", re.I), RE_NUM),
    ("close_px", re.compile(r"^Price\s*\(([^)]*\d{4})\)\s*:?\s*(.*)$", re.I), RE_NUM),     # "Price (Oct 22, 2026): Bt198.50"
    ("rating", re.compile(r"^Rating\s*:?\s*(.*)$", re.I), RE_RATING),
]
HDR_ORDER = [("sector", "Sector"), ("date", "Date"), ("type", "Report type"), ("rating", "Rating"), ("target", "Target price"),
             ("prev", "Previous target"), ("close", "Close price"), ("upside", "Upside")]
# when page 1 only says it in a sentence (ASPS, KS, PI): rating, target and upside read from the Thai / English text
RE_TH_RATING = re.compile(r"(?:คำแนะนำ|แนะนำ)\s*[“\"]?\s*(ซื้อเก็งกำไร|ทยอยซื้อ|ทยอยขาย|ขายทำกำไร|ซื้อ|ถือ|ขาย)")
RE_TH_TARGET = re.compile(r"(?:ราคาเหมาะสม|ราคาเป้าหมาย|มูลค่าพื้นฐาน|มูลค่าเหมาะสม)(?:ปี\s*\d{4})?\s*(?:ที่)?\s*(\d[\d,]*(?:\.\d+)?)\s*บาท")
RE_TX_UPSIDE = re.compile(r"\bupside\s*(?:of\s*)?([+\-]?\d+(?:\.\d+)?%)", re.I)
META_VERSION = 2          # raise when meta() learns something new: undated entries of an older version are read again
TH_MONTHS = {"มกราคม": 1, "ม.ค.": 1, "กุมภาพันธ์": 2, "ก.พ.": 2, "มีนาคม": 3, "มี.ค.": 3, "เมษายน": 4, "เม.ย.": 4, "พฤษภาคม": 5, "พ.ค.": 5,
             "มิถุนายน": 6, "มิ.ย.": 6, "กรกฎาคม": 7, "ก.ค.": 7, "สิงหาคม": 8, "ส.ค.": 8, "กันยายน": 9, "ก.ย.": 9, "ตุลาคม": 10, "ต.ค.": 10,
             "พฤศจิกายน": 11, "พ.ย.": 11, "ธันวาคม": 12, "ธ.ค.": 12}
EN_MONTHS = {m: i for i, m in enumerate("jan feb mar apr may jun jul aug sep oct nov dec".split(), 1)}
RE_TH_DATE = re.compile(r"(\d{1,2})\s*(%s)\s*(?:พ\.?\s?ศ\.?\s*)?(25\d{2})" % "|".join(re.escape(m) for m in sorted(TH_MONTHS, key=len, reverse=True)))
RE_EN_DMY = re.compile(r"\b(\d{1,2})\s+(jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\.?,?\s+(20\d{2})\b", re.I)
RE_EN_MDY = re.compile(r"\b(jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\.?\s+(\d{1,2}),?\s+(20\d{2})\b", re.I)
BROKERS = [("LHS", r"แลนด์ แอนด์ เฮ้าส์|Land and Houses Securities|^LHS_"), ("KS", r"kasikorn|KS Research|_T SA|KS Quick"), ("FSSIA", r"FSS INTERNATIONAL|fssia"), ("SCB EIC", r"SCB.?EIC|Economic Intelligence"),
           ("Bualuang", r"bualuang"), ("KKP", r"kiatnakin|KKP"), ("DAOL", r"\bDAOL\b"), ("Krungsri", r"krungsri"),
           ("Maybank", r"maybank"), ("CGS", r"CGS|CIMB"), ("Yuanta", r"yuanta"), ("Thanachart", r"thanachart"), ("InnovestX", r"innovest")]
KINDS = [("results", r"results? at first glance|earnings review|results flash|ผลประกอบการ"), ("sector", r"sector|industry|กลุ่ม|อุตสาหกรรม"),
         ("quick update", r"quick update"), ("company", r"company report|company update|equity research")]


def clean(t):
    for a, b in FIX:
        t = t.replace(a, b)
    t = RE_JUNK.sub("", RE_DOUBLE.sub(r"\1", t))
    t = RE_SPACE_AM.sub("", t)
    t = re.sub(r"ํ([่-๋])า", lambda m: m.group(1) + "ำ", t)   # "ตํ่า" -> "ต่ำ" (KS fonts)
    return re.sub(r"(?<=[\u0e01-\u0e2e]) \u0e32", "\u0e33", t)      # "ก าไร" -> "กำไร": า never starts a word


def pages_of(pdf, ocr=False):
    """Text per page: from the sibling .txt if it has text, else from the PDF, else OCR when asked."""
    txt = os.path.splitext(pdf)[0] + ".txt"
    if os.path.isfile(txt):
        raw = open(txt, encoding="utf-8", errors="replace").read()
        parts = RE_PAGE.split(raw)
        pages = [parts[i + 1] for i in range(1, len(parts) - 1, 2)] if len(parts) > 2 else [raw]
        if sum(len(p.strip()) for p in pages) > 400:
            return pages, "txt"
    pages = []
    if pymupdf is not None:
        try:
            pages = [p.get_text() for p in pymupdf.open(pdf)]
        except Exception:
            pages = []
    if sum(len(p.strip()) for p in pages) > 400:
        return pages, "pdf"
    if ocr and pymupdf is not None and shutil.which("tesseract"):
        out = []
        with tempfile.TemporaryDirectory() as tmp:
            doc = pymupdf.open(pdf)
            for i, p in enumerate(doc):
                if i >= 2:                                   # the card needs the first pages only
                    break
                png = os.path.join(tmp, "p%d.png" % i)
                p.get_pixmap(dpi=200).save(png)
                r = subprocess.run(["tesseract", png, "-", "-l", "tha+eng", "--psm", "4"], capture_output=True, text=True)
                out.append(r.stdout)
            n = len(doc)
        if sum(len(p.strip()) for p in out) > 400:
            return out + [""] * (n - len(out)), "ocr"
    return pages, "none"


def _letters(s):
    return len(re.findall(r"[A-Za-zก-ฮ]", s))


def _join(a, b, gap):
    """Join a wrapped line b onto a. Thai wraps between words without a space, so Thai-to-Thai joins tight unless the
    PDF line ended with a space (gap)."""
    if not a:
        return b
    tight = re.search(r"[฀-๿]$", a) and re.match(r"[฀-๿]", b) and not gap
    return a + ("" if tight else " ") + b


def _date_line(s):
    """The date when the whole line is one (a time such as '10:07 AM' may follow), else None."""
    if len(s) > 40:
        return None
    for rx in (RE_TH_DATE, RE_EN_DMY, RE_EN_MDY):
        m = rx.search(s)
        if m and not _letters(re.sub(r"\b[AP]M\b", "", s[:m.start()] + s[m.end():])):
            return m.group(0)
    return None


def _scan_page(text, hdr, first):
    """One page -> (summary sections [(title, [bullets])], body lines [(line, ended_with_space)]). Header fields go into
    hdr (first value wins); every line used by the header or a section is kept out of the body."""
    raw = clean(text).split("\n")
    lines = [re.sub(r"\s+", " ", r).strip() for r in raw]
    gaps = [r != r.rstrip() for r in raw]
    n, used = len(lines), set()

    def next_line(i):
        j = i + 1
        while j < n and not lines[j]:
            j += 1
        return j if j < n else None

    # 1. header: "label value" or "label" + value on the next line
    for i, s in enumerate(lines):
        if not s or len(s) > 60 or i in used:
            continue
        if RE_TYPE.match(s):
            hdr.setdefault("type", s)
            used.add(i)
            continue
        d = _date_line(s)
        if d and not re.match(r"(?i)close|price", s):
            hdr.setdefault("date", d)
            used.add(i)
            continue
        if RE_RATING.match(s) and s.split("(")[0].strip().isupper():
            hdr.setdefault("rating", s)
            used.add(i)
            continue
        for field, rx, ok in HDR_LABELS:
            m = rx.match(s)
            if not m:
                continue
            val, at = m.group(m.lastindex).strip(), None
            if field == "close" and val and _date_line(val):          # Yuanta "Close: 27 Jul 2026", price on a later line
                hdr.setdefault("close_date", val)
                used.add(i)
                break
            if ok is not None and not (val and ok.match(val)):
                j = next_line(i)
                val, at = (lines[j], j) if j is not None and ok.match(lines[j]) else (None, None)
            if not val:
                continue                                              # a label without a value: try the next pattern
            if field == "tp_up":
                tp, _, up = val.partition("/")
                hdr.setdefault("target", tp.strip())
                hdr.setdefault("upside", up.strip())
            elif field == "close_px":
                hdr.setdefault("close", val)
                hdr.setdefault("close_date", m.group(1))
            else:
                hdr.setdefault(field, val)
            used.add(i)
            if at is not None:
                used.add(at)
            break
    if first:                                                         # said only in a sentence (ASPS, KS, PI)
        flat = " ".join(lines)
        for field, rx in (("rating", RE_TH_RATING), ("target", RE_TH_TARGET), ("upside", RE_TX_UPSIDE)):
            m = rx.search(flat)
            if m and field not in hdr:
                hdr[field] = m.group(1)

    # 2. summary sections: a heading, then bullets (wrapped lines joined) up to a blank line, the next heading,
    #    noise, the table, or a line already printed higher on the page (a running header)
    sections, i = [], 0
    while i < n:
        title = next((name for rx, name in RE_HEAD if lines[i] and rx.match(lines[i])), None) if i not in used else None
        if not title:
            i += 1
            continue
        used.add(i)
        bullets, j, pending = [], i + 1, False
        earlier = set(lines[:i])
        while j < n:
            s = lines[j]
            if not s:
                if bullets:
                    break
                j += 1
                continue
            if j in used or any(rx.match(s) for rx, _ in RE_HEAD) or RE_DROP.search(s) or RE_TABLE.match(s) or s in earlier:
                break
            m = RE_BULLET.match(s)
            if m or not bullets:
                bullets.append(s[m.end():] if m else s)
            else:
                bullets[-1] = _join(bullets[-1], s, pending)
            pending = gaps[j]
            used.add(j)
            j += 1
        bullets = [b for b in (x.strip() for x in bullets) if b]
        if bullets:
            sections.append((title, bullets))
        i = j

    # 3. body: what is left, without noise, sidebar, analyst blocks and the table
    body, skip_to, block_start, skip_value, bullet = [], None, 0, False, False
    in_block = False
    content = sum(len(b) for _, bs in sections for b in bs)
    for i, s in enumerate(lines):
        if in_block:                                                  # inside a skipped block
            if (skip_to is None and not s) or (skip_to is not None and s and skip_to.match(s)) or i - block_start > 16:
                in_block = False
            continue
        if i in used or not s:
            continue
        if skip_value:                                                # the value line of a sidebar label
            skip_value = False
            if len(s) < 40:
                continue
        blk = next((end for start, end in BLOCKS if start.search(s)), False)
        if blk is not False:
            in_block, skip_to, block_start = True, blk, i
            continue
        kv = RE_KV.match(s)
        if kv:
            skip_value = not kv.group(2).strip()
            continue
        if RE_TABLE.match(s):
            if content + sum(len(x) for x, _ in body) >= 300:
                break                                                 # the rest of the page is the table
            continue
        if RE_DROP.search(s):
            continue
        if RE_BULLET.match(s) and not RE_BULLET.sub("", s):         # a bullet glyph alone on its line (Pi)
            bullet = True
            continue
        if _letters(s) < 6 or (len(s) < 28 and _letters(s) < len(s) * 0.55):     # table debris: numbers, tickers, units
            continue
        body.append((("• " + s) if bullet else s, gaps[i]))
        bullet = False
    return sections, body


def _paragraphs(body, budget):
    out, size = [], 0
    for s, gap in body:
        if size + len(s) > budget:
            break
        out.append((s, gap))
        size += len(s) + 1
    # join wrapped lines into paragraphs; a bullet, a numbered point or a short heading starts a new line,
    # and so does the line after a short heading. "Short" is against the column width: 3/4 of the typical long line
    widths = sorted(len(s) for s, _ in out if len(s) >= 40)
    limit = min(60, int(widths[len(widths) // 2] * 0.75)) if widths else 60
    text, prev_short, prev_gap = "", False, False
    for s, gap in out:
        short = len(s) < limit and not re.search(r"[ก-ฮ]{6}", s)
        if not text:
            text = s
        elif re.match(r"^[►•▪■\-–]|^\d+[.)] ", s) or short or prev_short:
            text += "\n" + s
        else:
            text = _join(text, s, prev_gap)
        prev_short, prev_gap = short, gap
    return text.strip()


def card_text(pages):
    """Page 1 as a reading card: header (rating, target, close, upside ...), the summary-box bullets, then the body.
    Page 2 (and 3) add body only when page 1 is nearly empty."""
    hdr, sections, body = {}, [], []
    for k, pg in enumerate(pages[:3]):
        secs, bd = _scan_page(pg, hdr if k == 0 else {}, k == 0)
        sections += secs
        body += bd
        if sum(len(b) for _, bs in sections for b in bs) + sum(len(s) for s, _ in body) >= 1200:
            break
    if hdr.get("close") and hdr.get("close_date"):
        hdr["close"] = "%s (%s)" % (hdr["close"], hdr["close_date"])
    parts = []
    head = ["- %s: %s" % (name, hdr[key]) for key, name in HDR_ORDER if hdr.get(key)]
    if head:
        parts.append("## Header\n" + "\n".join(head))
    for title, bullets in sections:
        parts.append("## %s\n%s" % (title, "\n".join("- " + b for b in bullets)))
    budget = max(1500, CARD_CHARS - sum(len(p) + 2 for p in parts))
    text = _paragraphs(body, budget)
    if text:
        parts.append(("## Page 1\n" if parts else "") + text)
    return "\n\n".join(parts).strip()


def _ymd(y, m, d):
    try:
        v = dt.date(int(y), int(m), int(d))
    except ValueError:
        return None
    return v.isoformat() if 2010 <= v.year <= dt.date.today().year + 1 else None


def paper_date(stem, text, manual=None):
    """(date, where it came from). Order: paper_dates.txt (the owner's own entry) > the file name > the top of page 1.

    name   20260508... / 260508_... at the start, or an 8-digit date anywhere between non-digits (VIH_20260508)
    text   the publication date printed at the top of the first page (first 600 characters only, so a date deeper
           in the paper - a price date, a meeting date - is not mistaken for it): Thai "8 พฤษภาคม พ.ศ. 2569",
           "8 May 2026", "May 8, 2026"
    """
    if manual:
        return manual, "manual"
    m = re.match(r"(\d{8})", stem)
    if m and _ymd(m.group(1)[:4], m.group(1)[4:6], m.group(1)[6:]):
        return _ymd(m.group(1)[:4], m.group(1)[4:6], m.group(1)[6:]), "name"
    m = re.match(r"(\d{6})(?=\D)", stem)
    if m and _ymd("20" + m.group(1)[:2], m.group(1)[2:4], m.group(1)[4:]):
        return _ymd("20" + m.group(1)[:2], m.group(1)[2:4], m.group(1)[4:]), "name"
    for m in re.finditer(r"(?<!\d)(20\d{2})(\d{2})(\d{2})(?!\d)", stem):
        if _ymd(*m.groups()):
            return _ymd(*m.groups()), "name"
    head = text[:600]
    hits = []
    for m in RE_TH_DATE.finditer(head):
        hits.append((m.start(), _ymd(int(m.group(3)) - 543, TH_MONTHS[m.group(2)], m.group(1))))
    for m in RE_EN_DMY.finditer(head):
        hits.append((m.start(), _ymd(m.group(3), EN_MONTHS[m.group(2)[:3].lower()], m.group(1))))
    for m in RE_EN_MDY.finditer(head):
        hits.append((m.start(), _ymd(m.group(3), EN_MONTHS[m.group(1)[:3].lower()], m.group(2))))
    hits = sorted(h for h in hits if h[1])
    return (hits[0][1], "text") if hits else (None, None)


def manual_dates(folder):
    """<folder>/paper_dates.txt: `<file name or stem> = YYYY-MM-DD`, one per line, # for comments. For papers whose date
    is neither in the file name nor on the first page."""
    out = {}
    p = os.path.join(folder, "paper_dates.txt")
    if os.path.isfile(p):
        for ln in open(p, encoding="utf-8", errors="replace"):
            ln = ln.split("#", 1)[0].strip()
            m = re.match(r"(.+?)\s*[=\t]\s*(\d{4})-(\d{2})-(\d{2})$", ln)
            if m and _ymd(*m.groups()[1:]):
                out[os.path.splitext(m.group(1).strip())[0].lower()] = _ymd(*m.groups()[1:])
    return out


def meta(name, text, manual=None):
    stem = os.path.splitext(name)[0]
    date, date_from = paper_date(stem, text, manual)
    hay = stem + " " + text[:3000]
    broker = next((b for b, rx in BROKERS if re.search(rx, hay, re.I)), None)
    kind = next((k for k, rx in KINDS if re.search(rx, stem + " " + text[:600], re.I)), "other")
    tk = re.search(r"\(([A-Z0-9-]{2,8})[ _]?TB\)|_([A-Z0-9-]{2,8})_T SA", stem)
    title = re.sub(r"^\d{6,8}[ _-]*", "", stem)
    title = re.sub(r"\s*\(\d+\)$|_T SA.*$|[-_]\d$", "", title).replace("_", " ").strip(" -")
    view = re.search(r"(BUY|HOLD|SELL|REDUCE)\W*TP\W*THB\W*([\d.]+)", stem, re.I)
    return {"date": date, "date_from": date_from, "mv": META_VERSION, "broker": broker, "kind": kind, "ticker": (tk.group(1) or tk.group(2)) if tk else None, "title": title,
            "broker_view": ("%s TP %s" % (view.group(1).upper(), view.group(2))) if view else None}


def detect_lang(text: str) -> str:
    th = len(re.findall(r"[\u0e01-\u0e2e]", text))
    en = len(re.findall(r"[A-Za-z]", text))
    total = th + en
    if total > 0 and (th / total) >= 0.20:
        return "th"
    return "en"
