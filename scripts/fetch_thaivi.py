r"""fetch_thaivi.py - ThaiVI "ห้องร้อยคนร้อยหุ้น" (board.thaivi.org) threads -> data cache + SQLite + data lake.
Ported 2026-11-16 from D:\AI\script\fetch_thaivi\fetch_thaivi.py (scraping core unchanged). Manual: doc\fetch_thaivi_MANUAL.md

    python -X utf8 scripts\fetch_thaivi.py BH                 # auto pages (see below)
    python -X utf8 scripts\fetch_thaivi.py BH,CPALL,VIH       # several stocks (commas or spaces)
    python -X utf8 scripts\fetch_thaivi.py --holdlist         # also --watchlist, --alllist, --queue, --list-file
    python -X utf8 scripts\fetch_thaivi.py BH --all           # the whole thread
    python -X utf8 scripts\fetch_thaivi.py --holdlist --dry-run
    python -X utf8 scripts\fetch_thaivi.py --stop             # ask a running fetch to stop after its current stock
    python -X utf8 scripts\fetch_thaivi.py BH --digest-only   # rebuild DIGEST files from the cache, no browser

Pages (auto): a stock's first fetch checks the latest 50 pages; later runs carry on from the last cached page.
Cached pages are never downloaded again, except the thread's last page (it may have new posts).

Where things go
  data\thaivi\<TICKER>\     working cache: <T>_Page_NNN.txt, <T>_posts_data.json, combined_thaivi_100P.txt,
                              MANIFEST_thaivi.md (Top 5 / Top 10 per author level), DIGEST_thaivi_*.md (incl. _levels)
  data\thaivi.db             every post once (thaivi_db.py: levels, search, backfill, run progress)
  <lake>\TH\<T>\references\  YYYY-MM-DD_THAIVI_new-posts.md  only the run's new posts, by level
                              YYYY-MM-DD_THAIVI_{posts.json, combined.txt, manifest.md, digest-*.md}  full set, monthly
                              (_v2 for a second file the same day; nothing is ever overwritten)
  Author levels: config\thaivi_authors.txt ([L1] [L3] [SKIP]; everyone else is Level 4).

Login (most threads are members-only): THAIVI_USERNAME / THAIVI_PASSWORD (or THAIVI_COOKIE) in mydata_bot\.env.
Polite: one page every --delay seconds (default 1.5), honest User-Agent, no bot evasion. Refused -> stop.
One run at a time (data\thaivi\run.lock). ThaiVI posts are anonymous retail opinion: leads, never facts or numbers.
"""
import argparse
import asyncio
import json
import os
import re
import shutil
import sys
import urllib.parse
from collections import defaultdict
from datetime import date, datetime
from pathlib import Path

import common
import naming
import thaivi_db as tdb
import thaivi_digest
from receipt import Receipt

ROOT = common.ROOT
CACHE_ROOT = common.DATA_DIR / "thaivi"
SESSION_FILE = CACHE_ROOT / "session.json"
COOKIES_FILE = CACHE_ROOT / "cookies.txt"          # optional Netscape cookies export
URL_CACHE = CACHE_ROOT / "thaivi_urls.txt"
LOCK_FILE = CACHE_ROOT / "run.lock"
STOP_FILE = CACHE_ROOT / "STOP"
ALL_LIST = common.LAKE / "all-list-TH.txt"
FIRST_PAGES = 50                   # pages checked on a stock's first fetch
THSTOCK = Path(common.CFG["thstock_dir"])
OLD_FOLDERS = (("fetch_thaivi",), ("set", "fetch_thaivi"), ("Thaivi_100P",))   # inside Thstock\<T>, read-only
BOT_TAG = "MyData-research-bot/1.0 (personal stock research; polite, rate-limited)"
BOARD_URL = "https://board.thaivi.org"
LOGIN_URL = f"{BOARD_URL}/ucp.php?mode=login"
POSTS_PER_PAGE = 30
COMBINED_FILENAME = "combined_thaivi_100P.txt"
MANIFEST_FILENAME = "MANIFEST_thaivi.md"
LEVELS_FILENAME = "DIGEST_thaivi_levels.md"
MEMBERS_ONLY_MARKER = "เนื้อหาส่วนนี้เฉพาะสมาชิก"
LOADING_MARKER = "กรุณารอสักครู่"   # shown while the board is still loading the posts
POSTS_WAIT_MS = 20000              # how long to wait for posts to appear on a page
LIKES_WAIT_MS = 10000              # like counts load separately, after the posts
EMPTY_PAGE_RETRIES = 3             # attempts before a page with no posts is marked failed
MARKET = "TH"

# Skip heavy assets we do not read (also lighter on the board)
BLOCKED_RESOURCE_TYPES = {"image", "media", "font"}
BLOCKED_DOMAINS = [
    "google-analytics.com",
    "googletagmanager.com",
    "facebook.net",
    "doubleclick.net",
    "adnxs.com",
]

# Snapshot set: (slug in the lake name, file in the cache, extension)
SNAPSHOT = [
    ("posts", "{T}_posts_data.json", ".json"),
    ("combined", COMBINED_FILENAME, ".txt"),
    ("manifest", MANIFEST_FILENAME, ".md"),
    ("digest-entities", "DIGEST_thaivi_entities.md", ".md"),
    ("digest-topics", "DIGEST_thaivi_topics.md", ".md"),
    ("digest-index", "DIGEST_thaivi_index.md", ".md"),
    ("digest-members", "DIGEST_thaivi_members.md", ".md"),
    ("digest-levels", LEVELS_FILENAME, ".md"),
]


def cache_dir(ticker):
    return CACHE_ROOT / ticker.upper()


def posts_file(ticker):
    return cache_dir(ticker) / f"{ticker.upper()}_posts_data.json"


# ---------------------------------------------------------------------------
# Post parsing (works on the innerText of a board page)
# ---------------------------------------------------------------------------
THAI_MONTHS = {"ม.ค.": 1, "ก.พ.": 2, "มี.ค.": 3, "เม.ย.": 4, "พ.ค.": 5, "มิ.ย.": 6,
               "ก.ค.": 7, "ส.ค.": 8, "ก.ย.": 9, "ต.ค.": 10, "พ.ย.": 11, "ธ.ค.": 12}
POST_NUM_RE = re.compile(r"^โพสต์ที่\s*(\d+)$")
STATS_RE = re.compile(r"^โพสต์:\s*[\d,]+$")
META_RE = re.compile(r"^(?P<date>.+?\d{1,2}:\d{2}\s*[ap]m)\s*\|(?P<rest>.*)$", re.I)
DATE_RE = re.compile(r"(\S+)\s+(\d{1,2}),\s*(\d{4})\s+(\d{1,2}):(\d{2})\s*([ap]m)", re.I)
NAV_WORDS = {"", "ข้างบน", "โควท", "คอมเมนต์", "ไลค์", "ติดตาม", "ย้อนกลับ", "ต่อไป"}


def parse_thai_date(raw):
    """'พฤหัสฯ. ก.ค. 03, 2025 12:51 pm' -> '2025-07-03T12:51' (None if unparseable)."""
    m = DATE_RE.search(raw)
    if not m:
        return None
    mon, day, year, hh, mm, ampm = m.groups()
    month = THAI_MONTHS.get(mon)
    if not month:
        try:
            month = datetime.strptime(mon[:3], "%b").month  # English UI fallback
        except ValueError:
            return None
    hour = int(hh) % 12 + (12 if ampm.lower() == "pm" else 0)
    return datetime(int(year), month, int(day), hour, int(mm)).isoformat(timespec="minutes")


def parse_posts(text, page_num):
    """Split a page's text into posts. Each post block looks like:
        <author> / <role> / โพสต์: N / ผู้ติดตาม: N / ติดตาม / <title> / โพสต์ที่ N / รายงาน
        <date> | N คอมเมนต์ | N ไลค์
        <content...>
        แชร์ ...
    """
    lines = [l.strip() for l in text.splitlines()]
    starts = [i for i, l in enumerate(lines) if POST_NUM_RE.match(l)]
    posts = []
    for k, i in enumerate(starts):
        author = role = None
        for j in range(i - 1, max(i - 10, 1), -1):
            if STATS_RE.match(lines[j]):
                role, author = lines[j - 1], lines[j - 2]
                break
        if author is None:  # guest accounts: "<name> / ผู้ติดตาม: 0 / ติดตาม"
            for j in range(i - 1, max(i - 6, 0), -1):
                if lines[j].startswith("ผู้ติดตาม:"):
                    author = lines[j - 1]
                    break
        if author is None and i >= 2 and lines[i - 2] not in NAV_WORDS:
            author = lines[i - 2]  # accounts without a profile stats block

        date_raw, likes, comments, body_start = "", 0, 0, i + 1
        for j in range(i + 1, min(i + 6, len(lines))):
            meta = META_RE.match(lines[j])
            if meta:
                date_raw = meta.group("date").strip()
                like_m = re.search(r"(\d+)\s*ไลค์", meta.group("rest"))
                comment_m = re.search(r"(\d+)\s*คอมเมนต์", meta.group("rest"))
                likes = int(like_m.group(1)) if like_m else 0
                comments = int(comment_m.group(1)) if comment_m else 0
                body_start = j + 1
                break

        end = starts[k + 1] if k + 1 < len(starts) else len(lines)
        body = lines[body_start:end]
        if "แชร์" in body:
            body = body[:body.index("แชร์")]

        posts.append({
            "page": page_num,
            "post_num": int(POST_NUM_RE.match(lines[i]).group(1)),
            "author": author or "",
            "role": role or "",
            "date": date_raw,
            "datetime": parse_thai_date(date_raw),
            "likes": likes,
            "comments": comments,
            "content": "\n".join(body).strip(),
        })
    return posts


def top_authors_by_likes(posts, n=5):
    likes, counts = defaultdict(int), defaultdict(int)
    for p in posts:
        likes[p["author"]] += p["likes"]
        counts[p["author"]] += 1
    ranked = sorted(likes.items(), key=lambda kv: kv[1], reverse=True)[:n]
    return [(author, total, counts[author]) for author, total in ranked]


def top_posts_by_likes(posts, n=10):
    return sorted(posts, key=lambda p: p["likes"], reverse=True)[:n]


# ---------------------------------------------------------------------------
# Browser helpers
# ---------------------------------------------------------------------------
async def block_unnecessary_requests(route):
    req = route.request
    if req.resource_type in BLOCKED_RESOURCE_TYPES or any(d in req.url for d in BLOCKED_DOMAINS):
        await route.abort()
        return
    await route.continue_()


class LoginError(Exception):
    """Raised when the board needs a login and none could be made; stops the batch."""


def thaivi_creds():
    """Secrets come only from mydata_bot\\.env. Values are never printed."""
    env = common.load_env()
    return {"username": env.get("THAIVI_USERNAME") or env.get("THAIVI_USER", ""),
            "password": env.get("THAIVI_PASSWORD", ""),
            "cookie": env.get("THAIVI_COOKIE", "")}


def read_netscape_cookies(path):
    """Parse a Netscape-format cookies.txt into Playwright cookie dicts (thaivi.org only)."""
    cookies = []
    for line in path.read_text(encoding="utf-8", errors="ignore").splitlines():
        if line.startswith("#HttpOnly_"):
            line = line[len("#HttpOnly_"):]
        elif not line.strip() or line.startswith("#"):
            continue
        parts = line.split("\t")
        if len(parts) < 7 or "thaivi.org" not in parts[0]:
            continue
        domain, _, cpath, secure, expires, name, value = parts[:7]
        cookie = {"name": name, "value": value.strip(), "domain": domain,
                  "path": cpath or "/", "secure": secure.upper() == "TRUE"}
        if expires.isdigit() and int(expires) > 0:
            cookie["expires"] = int(expires)
        cookies.append(cookie)
    return cookies


def save_session(cookies, session_path=SESSION_FILE):
    try:
        path = Path(session_path)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(cookies, ensure_ascii=False, indent=2), encoding="utf-8")
    except Exception as e:
        print(f"[!] Could not save session file: {type(e).__name__}", flush=True)


async def apply_cookies(context, cookie_input, session_path=SESSION_FILE):
    # Exported browser cookies go in first; a newer saved session or THAIVI_COOKIE replaces them
    if COOKIES_FILE.exists():
        try:
            file_cookies = read_netscape_cookies(COOKIES_FILE)
            if file_cookies:
                await context.add_cookies(file_cookies)
                print(f"[+] Loaded {len(file_cookies)} cookies from {COOKIES_FILE}", flush=True)
        except Exception as e:
            print(f"[!] Could not load {COOKIES_FILE}: {type(e).__name__}", flush=True)

    if cookie_input:
        cookies = []
        for pair in (p.strip() for p in cookie_input.split(";")):
            if "=" not in pair:
                continue
            name, val = pair.split("=", 1)
            for domain in [".thaivi.org", "board.thaivi.org"]:
                cookies.append({"name": name.strip(), "value": val.strip(), "domain": domain, "path": "/"})
        if cookies:
            await context.add_cookies(cookies)
            print("[+] Installed THAIVI_COOKIE from .env", flush=True)
            save_session(cookies, session_path)
            return True

    if Path(session_path).exists():
        try:
            await context.add_cookies(json.loads(Path(session_path).read_text(encoding="utf-8")))
            print(f"[+] Loaded saved session: {session_path}", flush=True)
            return True
        except Exception as e:
            print(f"[!] Could not load session file: {type(e).__name__}", flush=True)
    return False


def needs_login(content):
    return MEMBERS_ONLY_MARKER in content or ("เข้าสู่ระบบ" in content and "ออกจากระบบ" not in content)


async def auto_login(context, creds, session_path=SESSION_FILE):
    """Log in with THAIVI_USERNAME / THAIVI_PASSWORD from .env. Returns True only if the login worked."""
    username, password = creds.get("username"), creds.get("password")
    if not (username and password):
        print("[!] Session expired and THAIVI_USERNAME / THAIVI_PASSWORD are not in mydata_bot\\.env", flush=True)
        return False
    print("[*] Logging in with the account in .env ...", flush=True)
    # Expired cookies make the board change the session between loading the login form and
    # submitting it, which it rejects as an invalid form ("การส่งค่าผิดพลาด"). Start clean.
    await context.clear_cookies()
    login_page = await context.new_page()
    try:
        for attempt in (1, 2):
            await login_page.goto(LOGIN_URL, wait_until="domcontentloaded", timeout=45000)
            await login_page.wait_for_timeout(3000)  # the form is refused if sent too quickly
            await login_page.fill('input[name="username"]', username)
            await login_page.fill('input[name="password"]', password)
            try:
                await login_page.check('input[name="autologin"]')
            except Exception:
                pass
            await login_page.click('input[name="login"], button[name="login"]')
            await login_page.wait_for_load_state("domcontentloaded", timeout=45000)
            await login_page.wait_for_timeout(2000)
            if "การส่งค่าผิดพลาด" in await login_page.content() and attempt == 1:
                print("    [!] Board rejected the form; retrying once...", flush=True)
                continue
            break
        if "ออกจากระบบ" not in await login_page.content():
            # A CAPTCHA or a refusal means STOP: no workaround (zone rule)
            try:
                board_msg = await login_page.evaluate("""() => {
                    const e = document.querySelector('.error, .alert, .message, #message');
                    return e ? e.innerText.trim() : '';
                }""")
            except Exception:
                board_msg = ""
            print(f"[!] Login failed (check .env; the board may be asking for a CAPTCHA). "
                  f"Board message: {board_msg[:300] or '(none shown)'}", flush=True)
            return False
        print("[+] Logged in.", flush=True)
        save_session(await context.cookies(), session_path)
        return True
    except Exception as e:
        print(f"[!] Auto-login error: {type(e).__name__}", flush=True)
        return False
    finally:
        await login_page.close()


async def safe_navigate(page, url, max_retries=3, base_timeout=45000):
    """Navigate with automatic retry and linear backoff."""
    for attempt in range(1, max_retries + 1):
        try:
            # wait_until="commit" returns as soon as HTTP response headers are received
            await page.goto(url, wait_until="commit", timeout=base_timeout)
            # Wait for content container to appear in the DOM
            await page.wait_for_selector("#page-body, body", timeout=20000)
            await page.wait_for_timeout(1000)
            return True
        except Exception as e:
            wait_time = attempt * 3
            if attempt == max_retries:
                print(f"     [!] Failed loading after {max_retries} attempts: {e}", flush=True)
                return False
            print(f"     [!] Network sluggish (Attempt {attempt}/{max_retries}). Retrying in {wait_time}s...", flush=True)
            await asyncio.sleep(wait_time)
    return False


async def expand_all_read_mores(page):
    try:
        await page.evaluate("""() => {
            document.querySelectorAll('.m-see-more-btn, .read-more, .show-more').forEach(b => {
                try { b.click(); } catch(e) {}
            });
            Array.from(document.querySelectorAll('button, a, div, span')).filter(e => {
                let txt = (e.innerText || '').trim();
                return txt === 'อ่านต่อ' || txt === 'ดูเพิ่มเติม';
            }).forEach(b => {
                try { b.click(); } catch(e) {}
            });
        }""")
        await asyncio.sleep(0.4)
    except Exception:
        pass


async def wait_for_posts(page, timeout=POSTS_WAIT_MS):
    """Wait until the posts are rendered (the board loads them after the page shell).
    Returns False if only the 'please wait' shell is there when the timeout ends."""
    try:
        await page.wait_for_function(
            """() => {
                const main = document.querySelector('#page-body') || document.body;
                return /โพสต์ที่\\s*\\d+/.test(main ? main.innerText : '');
            }""",
            timeout=timeout,
        )
        return True
    except Exception:
        return False


async def wait_for_likes(page, timeout=LIKES_WAIT_MS):
    """Like counts arrive by a separate request a few seconds after the posts (seen 2026-11-16:
    '<span class="like-amount-<postid>">29</span> ไลค์' appears later). Wait for the first one;
    a page where no post has a like simply waits the timeout."""
    try:
        await page.wait_for_selector("[class^='like-amount-'], [class*=' like-amount-']", timeout=timeout)
        await page.wait_for_timeout(800)   # let the rest of the page's counts arrive
        return True
    except Exception:
        return False


async def read_dom_meta(page):
    """({post_num: likes}, {post_num: board_id}) read from the page elements. Posts whose like count has
    not loaded are left out of the likes (never reported as 0), so an earlier good count is kept.
    board_id is the board's permanent post id (<div id="p2038924" class="post">)."""
    try:
        pairs = await page.evaluate("""() => {
            const out = [];
            document.querySelectorAll('.post').forEach(p => {
                const m = (p.innerText || '').match(/โพสต์ที่\\s*(\\d+)/);
                const el = p.querySelector("[class^='like-amount-'], [class*=' like-amount-']");
                const n = el ? parseInt((el.innerText || '').replace(/[^0-9]/g, '')) : NaN;
                const b = (p.id || '').match(/^p(\\d+)$/);
                if (m) out.push([parseInt(m[1]), isNaN(n) ? null : n, b ? parseInt(b[1]) : null]);
            });
            return out;
        }""")
        likes = {int(n): int(c) for n, c, _ in pairs if c is not None}
        ids = {int(n): int(b) for n, _, b in pairs if b}
        return likes, ids
    except Exception:
        return {}, {}


async def fetch_page(page, page_url, page_num, retries=EMPTY_PAGE_RETRIES):
    """Load one board page and return (body_text, likes, board_ids, error).
    A page counts as fetched only when at least one post was parsed from it;
    the 'please wait' shell is retried and never returned as content."""
    error = "network timeout"
    for attempt in range(1, retries + 1):
        if await safe_navigate(page, page_url):
            await wait_for_posts(page)
            await wait_for_likes(page)
            await expand_all_read_mores(page)
            body_text = await page.evaluate("""() => {
                let main = document.querySelector('#page-body');
                return main ? main.innerText : document.body.innerText;
            }""")
            if MEMBERS_ONLY_MARKER in body_text:
                return None, {}, {}, "members-only (session expired mid-run)"
            if parse_posts(body_text, page_num):
                likes, ids = await read_dom_meta(page)
                return body_text, likes, ids, None
            error = ("still loading (please-wait shell)" if LOADING_MARKER in body_text
                     else "no posts found on page")
        if attempt < retries:
            wait_time = attempt * 4
            print(f"     [!] Page {page_num}: {error} (attempt {attempt}/{retries}). Retrying in {wait_time}s...", flush=True)
            await asyncio.sleep(wait_time)
    return None, {}, {}, error


def read_saved_page(path):
    """Return the body text of a previously saved page file (header stripped)."""
    raw = path.read_text(encoding="utf-8", errors="replace")
    sep = "=" * 60 + "\n\n"
    return raw.split(sep, 1)[1] if sep in raw else raw


def read_saved_ids(path):
    """{post_num: board_id} from the 'POST_IDS:' header line of a saved page file (absent in older files)."""
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            for _ in range(6):
                line = f.readline()
                if line.startswith("POST_IDS:"):
                    return {int(a): int(b) for a, b in re.findall(r"(\d+)=(\d+)", line)}
    except OSError:
        pass
    return {}


def cached_page_numbers(ticker):
    return sorted(int(m.group(1)) for f in cache_dir(ticker).glob("*_Page_*.txt")
                  for m in [re.search(r"_Page_(\d+)\.txt$", f.name)] if m)


def pick_start_page(total_pages, cached_pages, pages=None, fetch_all=False):
    """First page of the range to check. Pages already cached in the range are reused, not downloaded.
    Auto (pages=None): the latest FIRST_PAGES pages, and never later than the last cached page,
    so the next run carries on from where the last one stopped even after a long gap."""
    if fetch_all:
        return 1
    if pages:
        return max(1, total_pages - int(pages) + 1)
    start = max(1, total_pages - FIRST_PAGES + 1)
    if cached_pages:
        start = min(start, max(cached_pages))
    return start


# ---------------------------------------------------------------------------
# Cache, manifest, digest, lake
# ---------------------------------------------------------------------------
def seed_from_thstock(ticker, thstock=None):
    """First run for a ticker: copy (read-only source) page files + posts JSON from Thstock\\<T>\\fetch_thaivi
    (or the older set\\fetch_thaivi, Thaivi_100P) so cached pages are not downloaded again. Returns files copied."""
    dest = cache_dir(ticker)
    if dest.is_dir() and any(dest.glob("*_Page_*.txt")):
        return 0
    base = Path(thstock or THSTOCK) / ticker.upper()
    T = ticker.upper()
    for parts in OLD_FOLDERS:
        old = base.joinpath(*parts)
        if not old.is_dir():
            continue
        dest.mkdir(parents=True, exist_ok=True)
        n = 0
        for f in old.iterdir():
            if not f.is_file():
                continue
            m = re.match(r"(?i)^.+?_Page_(\d+)\.txt$", f.name)
            if m:
                target = dest / f"{T}_Page_{int(m.group(1)):03d}.txt"
            elif f.name.lower().endswith("_posts_data.json"):
                target = posts_file(T)
            else:
                continue
            if not target.exists():
                shutil.copy2(f, target)
                n += 1
        if n:
            print(f"[+] Seeded {n} file(s) from {old} (read-only) so they are not downloaded again", flush=True)
            return n
    return 0


def _date(p):
    return (p.get("datetime") or p.get("date") or "")[:10]


def _link(meta, p):
    return tdb.post_link(meta["topic_id"], p["post_num"], p.get("board_id"))


def level_groups(posts, levels):
    """{'L1': [...], 'L3': [...], 'L4': [...], 'ALL': [...], 'SKIP': [...]} (ALL leaves out SKIP)."""
    g = {"L1": [], "L3": [], "L4": [], "ALL": [], "SKIP": []}
    for p in posts:
        lv = tdb.level_of(p["author"], levels)
        g[lv].append(p)
        if lv != "SKIP":
            g["ALL"].append(p)
    return g


def write_outputs(ticker, out_dir, meta, all_pages, posts, levels=None):
    """Rewrite the cache files: posts JSON, combined text, manifest (Top tables per level), levels digest."""
    levels = tdb.load_levels() if levels is None else levels
    pf = out_dir / f"{ticker}_posts_data.json"
    pf.write_text(json.dumps({**meta, "post_count": len(posts), "posts": posts}, ensure_ascii=False, indent=2),
                  encoding="utf-8")

    with open(out_dir / COMBINED_FILENAME, "w", encoding="utf-8") as out_f:
        out_f.write("=" * 80 + f"\nThaiVI 100-People-100-Stocks Archive\nSTOCK: {ticker} | {meta['title']} "
                    f"(ID: {meta['topic_id']})\nPAGES: {len(all_pages)} of {meta['total_pages']}\n" + "=" * 80 + "\n\n")
        for item in all_pages:
            out_f.write(f"\n{'=' * 60}\nFILE: {item['txt_file']}\nURL: {item['url']}\n{'=' * 60}\n\n{item['text']}\n\n")

    g = level_groups(posts, levels)
    base_url = meta["base_url"]
    with open(out_dir / MANIFEST_FILENAME, "w", encoding="utf-8") as mf:
        mf.write(
            f"# สารบัญกระทู้ ThaiVI — {ticker}\n\n"
            f"- **หัวข้อ**: {meta['title']}\n"
            f"- **URL**: [{base_url}]({base_url})\n"
            f"- **หน้าที่มีในคลัง**: {len(all_pages)} จากทั้งหมด {meta['total_pages']} หน้า\n"
            f"- **จำนวนโพสต์**: {len(posts):,} (👑 {len(g['L1'])} · 💎 {len(g['L3'])} · 👥 {len(g['L4'])} · "
            f"🚫 ไม่นับ {len(g['SKIP'])})\n"
            f"- **ดึงเมื่อ**: {meta['fetched_at']}\n"
            f"- **ระดับผู้เขียน**: config\\thaivi_authors.txt\n"
            f"- **ความน่าเชื่อถือ**: ความเห็นนักลงทุนรายย่อย ไม่ผ่านการตรวจ ใช้เป็นเบาะแสเท่านั้น\n"
        )
        if meta["failed_pages"]:
            mf.write(f"- **⚠️ หน้าที่ดึงไม่สำเร็จ**: {', '.join(map(str, meta['failed_pages']))}\n")
        for key in ("L1", "L3", "L4", "ALL"):
            grp = g[key]
            mf.write(f"\n## {tdb.LEVEL_LABEL[key]} — {len(grp):,} โพสต์\n")
            if not grp:
                mf.write("\n_ไม่มีโพสต์_\n")
                continue
            mf.write("\n### Top 5 นักลงทุนที่ได้ Like รวมสูงสุด\n\n| อันดับ | ผู้เขียน | Like รวม | จำนวนโพสต์ |\n|:---:|:---|---:|---:|\n")
            for rank, (author, total, count) in enumerate(top_authors_by_likes(grp), start=1):
                mf.write(f"| {rank} | {author} | {total:,} | {count:,} |\n")
            mf.write("\n### Top 10 โพสต์ที่มีคนกด Like มากที่สุด\n\n| อันดับ | Like | ผู้เขียน | วันที่ | โพสต์ที่ | ตัวอย่างเนื้อหา |\n|:---:|---:|:---|:---|:---:|:---|\n")
            for rank, p in enumerate(top_posts_by_likes(grp), start=1):
                preview = re.sub(r"\s+", " ", p["content"])[:80].replace("|", "\\|")
                mf.write(f"| {rank} | {p['likes']} | {p['author']} | {_date(p)} | [{p['post_num']}]({_link(meta, p)}) | {preview} |\n")

        mf.write("\n## รายการหน้า\n\n| หน้า | ลิงก์ต้นฉบับ | ไฟล์ TXT | โพสต์ | จำนวนตัวอักษร |\n|:---:|:---|:---|---:|---:|\n")
        for it in all_pages:
            mf.write(f"| หน้า {it['page']} | [Link]({it['url']}) | `{it['txt_file']}` | {it['posts']} | {it['chars']:,} |\n")

    # The "read Level 1-2 / Level 3 posts" file: full text, newest first
    with open(out_dir / LEVELS_FILENAME, "w", encoding="utf-8") as lf:
        lf.write(f"# ThaiVI {ticker} — โพสต์ของนักลงทุนตามระดับ (ใหม่สุดก่อน)\n\n"
                 f"{meta['title']} · {base_url} · ดึงเมื่อ {meta['fetched_at']}\n"
                 f"อ้างอิง [TVI #โพสต์, วันที่, ผู้เขียน] · ความเห็นรายย่อย ใช้เป็นเบาะแสเท่านั้น\n")
        for key in ("L1", "L3"):
            grp = sorted(g[key], key=lambda p: (p.get("datetime") or "", p["post_num"]), reverse=True)
            lf.write(f"\n## {tdb.LEVEL_LABEL[key]} — {len(grp)} โพสต์\n")
            for p in grp:
                lf.write(f"\n### #{p['post_num']} · {_date(p)} · {p['author']} · 👍 {p['likes']}\n"
                         f"{_link(meta, p)}\n\n{p['content'].strip()}\n")
    return pf


def new_posts_markdown(ticker, meta, new, levels, day):
    """The run's new posts, grouped by level, newest first (skipped accounts counted, not shown)."""
    g = level_groups(new, levels)
    out = [f"# ThaiVI {ticker} — โพสต์ใหม่ {day}\n",
           f"{meta['title']} · {meta['base_url']}",
           f"ใหม่ {len(new)} โพสต์: 👑 {len(g['L1'])} · 💎 {len(g['L3'])} · 👥 {len(g['L4'])} · 🚫 ไม่แสดง {len(g['SKIP'])}",
           "ความเห็นนักลงทุนรายย่อย ไม่ผ่านการตรวจ ใช้เป็นเบาะแสเท่านั้น · อ้างอิง [TVI #โพสต์, วันที่, ผู้เขียน]\n"]
    for key in ("L1", "L3", "L4"):
        grp = sorted(g[key], key=lambda p: (p.get("datetime") or "", p["post_num"]), reverse=True)
        if not grp:
            continue
        out.append(f"\n## {tdb.LEVEL_LABEL[key]} — {len(grp)}\n")
        for p in grp:
            out.append(f"### #{p['post_num']} · {(p.get('datetime') or p.get('date') or '')[:16].replace('T', ' ')} · "
                       f"{p['author']} · 👍 {p['likes']}\n{_link(meta, p)}\n\n{p['content'].strip()}\n")
    return "\n".join(out) + "\n"


def run_digest(out_dir, quiet=False):
    """Build DIGEST_thaivi_*.md from the posts JSON and add a section to MANIFEST_thaivi.md."""
    summary = thaivi_digest.build(out_dir, quiet=quiet)
    mf = Path(out_dir) / MANIFEST_FILENAME
    if mf.exists():
        text = mf.read_text(encoding="utf-8")
        marker = "\n## สำหรับ LLM"
        if marker in text:
            text = text[:text.index(marker)]
        mf.write_text(text.rstrip("\n") + "\n" + thaivi_digest.manifest_section(summary), encoding="utf-8")
    return summary


def refs_dir(ticker):
    return common.ticker_dir(ticker, MARKET) / naming.folder_for("THAIVI")


def has_snapshot(ticker):
    d = refs_dir(ticker)
    return d.is_dir() and any(d.glob("*_THAIVI_posts*.json"))


def month_has_full_set(ticker, day):
    d, ym = refs_dir(ticker), str(day)[:7]
    return d.is_dir() and any(d.glob(f"{ym}-*_THAIVI_posts*.json"))


def _free_name(refs, day, slug, ext):
    v = 1
    while True:
        name = naming.make_name(day, "THAIVI", slug=slug, version=v if v > 1 else None, ext=ext)
        if not (refs / name).exists():
            return name
        v += 1


def snapshot_names(ticker, day, refs=None):
    """[(cache file, lake name)] for the first version that has no name already taken in references\\."""
    T = ticker.upper()
    refs = refs or refs_dir(T)
    src = cache_dir(T)
    items = [(src / f.format(T=T), slug, ext) for slug, f, ext in SNAPSHOT if (src / f.format(T=T)).is_file()]
    v = 1
    while True:
        names = [(p, naming.make_name(day, "THAIVI", slug=slug, version=v if v > 1 else None, ext=ext)) for p, slug, ext in items]
        if not any((refs / n).exists() for _, n in names):
            return names
        v += 1


def export_snapshot(ticker, day=None):
    """Full set: copy the cache files into <lake>\\TH\\<T>\\references\\ as one dated set. Never overwrites ('xb')."""
    refs = refs_dir(ticker)
    refs.mkdir(parents=True, exist_ok=True)
    written = []
    for src, name in snapshot_names(ticker, day or date.today()):
        dest = refs / name
        with open(src, "rb") as fi, open(dest, "xb") as fo:
            shutil.copyfileobj(fi, fo)
        written.append(dest)
    return written


def export_new_posts(ticker, text, day=None):
    """YYYY-MM-DD_THAIVI_new-posts[_vN].md in references\\ (never overwrites)."""
    refs = refs_dir(ticker)
    refs.mkdir(parents=True, exist_ok=True)
    dest = refs / _free_name(refs, day or date.today(), "new-posts", ".md")
    with open(dest, "x", encoding="utf-8") as fo:
        fo.write(text)
    return dest


def lake_outputs(ticker, res, day=None, force_full=False):
    """Option B: a new-posts file whenever there are new posts (not on a stock's very first load),
    plus the full set on the first run of each month (or when forced). Returns written paths."""
    day = day or date.today()
    written = []
    if res["new"] and not res.get("first_load"):
        written.append(export_new_posts(ticker, new_posts_markdown(ticker, res["meta"], res["new"], res["levels"], day), day))
    if force_full or not month_has_full_set(ticker, day):
        written += export_snapshot(ticker, day)
    return written


# ---------------------------------------------------------------------------
# Scraping
# ---------------------------------------------------------------------------
async def scrape_topic(context, url, ticker, creds, db, pages=None, fetch_all=False, delay=1.5, refetch=False,
                       digest=True):
    """Scrape one topic into data\\thaivi\\<T> and the database. Returns a result dict."""
    T = ticker.upper()
    out_dir = cache_dir(T)
    out_dir.mkdir(parents=True, exist_ok=True)
    res = {"ticker": T, "ok": False, "fetched_pages": 0, "failed_pages": [], "posts": 0, "new": [], "new_posts": 0}

    m = re.search(r"[?&]t=(\d+)", url) or re.search(r"/t/(\d+)", url) or re.search(r"topic[_-](\d+)", url)
    if not m:
        res["error"] = f"topic id not found in URL {url}"
        return res
    topic_id = m.group(1)
    base_url = f"{BOARD_URL}/viewtopic.php?t={topic_id}"
    dom_likes = tdb.known_likes(db, topic_id)          # likes from earlier runs stay on reused pages
    first_load = db.execute("SELECT COUNT(*) FROM posts WHERE topic_id=?", (topic_id,)).fetchone()[0] == 0
    board_ids = {}

    page = await context.new_page()
    all_pages, failed_pages = [], []
    try:
        first_url = f"{base_url}&start=0"
        print(f"\n{'=' * 65}\n[*] Verifying topic access: {first_url}", flush=True)
        if not await safe_navigate(page, first_url):
            res["error"] = "unable to load the first page"
            return res
        if needs_login(await page.content()):
            print("[!] Member authentication required or session expired.", flush=True)
            if await auto_login(context, creds):
                await safe_navigate(page, first_url)
            if needs_login(await page.content()):
                raise LoginError("Still not logged in. Put THAIVI_USERNAME / THAIVI_PASSWORD (or THAIVI_COOKIE) "
                                 "in mydata_bot\\.env, or refresh data\\thaivi\\cookies.txt.")

        topic_title = re.sub(r"\s*-\s*Thai Value Investor.*", "", await page.title()).strip()
        print(f"[+] Target: {T} | Title: {topic_title} (ID: {topic_id})", flush=True)

        pagination_text = " ".join(await page.eval_on_selector_all(".pagination", "els => els.map(e => e.innerText)"))
        total_pages = 1
        m_pages = re.search(r"of\s+(\d+)", pagination_text) or re.search(r"จาก\s+(\d+)", pagination_text)
        if m_pages:
            total_pages = int(m_pages.group(1))
        else:
            page_links = await page.eval_on_selector_all(".pagination a", "els => els.map(e => e.innerText.trim())")
            nums = [int(x) for x in page_links if x.isdigit()]
            if nums:
                total_pages = max(nums)

        cached = cached_page_numbers(T)
        start_page = pick_start_page(total_pages, cached, pages, fetch_all)
        print(f"[+] Thread has {total_pages} pages | {len(cached)} cached | checking pages {start_page}-{total_pages} "
              f"(cached ones are reused; the last page is always re-read)", flush=True)

        for page_num in range(1, total_pages + 1):
            page_url = f"{base_url}&start={(page_num - 1) * POSTS_PER_PAGE}"
            page_txt_name = f"{T}_Page_{page_num:03d}.txt"
            txt_path = out_dir / page_txt_name
            queued = page_num >= start_page

            # Reuse a cached page unless it is the last page (may have new posts) or was saved incomplete
            saved_text = None
            if txt_path.exists() and page_num < total_pages and not (queued and refetch):
                saved_text = read_saved_page(txt_path)
                n_saved = len(parse_posts(saved_text, page_num) or [])
                if not n_saved or (n_saved < POSTS_PER_PAGE and queued):
                    if queued:
                        print(f"  -> [{page_num}/{total_pages}] Cached {page_txt_name} has {n_saved}/{POSTS_PER_PAGE} posts — refetching", flush=True)
                    saved_text = None
            if saved_text is not None:
                board_ids.update(read_saved_ids(txt_path))
                all_pages.append({"page": page_num, "url": page_url, "text": saved_text,
                                  "chars": len(saved_text), "txt_file": page_txt_name})
                continue
            if not queued:
                continue   # outside the range and not cached: left for --all

            print(f"  -> [{page_num}/{total_pages}] Fetching: {page_url}", flush=True)
            body_text, page_likes, page_ids, error = await fetch_page(page, page_url, page_num)
            if body_text is None:
                if error.startswith("members-only"):
                    raise LoginError("The session expired in the middle of the run.")
                print(f"     [!] Warning: Skipping page {page_num}: {error}.", flush=True)
                failed_pages.append(page_num)
                continue
            res["fetched_pages"] += 1
            for num, lk in page_likes.items():   # a reading never lowers a count saved earlier
                dom_likes[num] = max(lk, dom_likes.get(num, 0))
            board_ids.update(page_ids)
            ids_line = " ".join(f"{k}={v}" for k, v in sorted(page_ids.items()))
            txt_path.write_text(
                f"URL: {page_url}\nTOPIC: {topic_title}\nPAGE: {page_num} / {total_pages}\nPOST_IDS: {ids_line}\n"
                f"{'=' * 60}\n\n{body_text}", encoding="utf-8", errors="replace")
            all_pages.append({"page": page_num, "url": page_url, "text": body_text,
                              "chars": len(body_text), "txt_file": page_txt_name})
            await asyncio.sleep(delay)   # polite crawl delay
    finally:
        await page.close()

    posts = []
    for item in all_pages:
        page_posts = parse_posts(item["text"], item["page"])
        for post in page_posts:
            post["likes"] = max(post["likes"], dom_likes.get(post["post_num"], 0))
            if post["post_num"] in board_ids:
                post["board_id"] = board_ids[post["post_num"]]
        item["posts"] = len(page_posts)
        posts.extend(page_posts)
    meta = {"stock": T, "topic_id": topic_id, "title": topic_title, "base_url": base_url,
            "total_pages": total_pages, "cached_pages": [it["page"] for it in all_pages],
            "failed_pages": failed_pages, "fetched_at": datetime.now().isoformat(timespec="seconds")}
    new = tdb.upsert_posts(db, T, meta, posts, seen_at=meta["fetched_at"])
    levels = tdb.load_levels()
    write_outputs(T, out_dir, meta, all_pages, posts, levels)
    if digest:
        try:
            run_digest(out_dir, quiet=True)
        except Exception as e:  # the digest is a convenience; never fail the fetch over it
            print(f"[!] digest failed: {e}", flush=True)

    g = level_groups(new, levels)
    res.update(ok=not failed_pages, failed_pages=failed_pages, posts=len(posts), new=new, new_posts=len(new),
               new_l1=len(g["L1"]), new_l3=len(g["L3"]), meta=meta, levels=levels, first_load=first_load)
    print(f"[{'Done' if res['ok'] else 'Done with failed pages ' + str(failed_pages)}] {T}: "
          f"{len(all_pages)}/{total_pages} pages cached, {len(posts)} posts, {len(new)} new "
          f"(👑 {res['new_l1']} · 💎 {res['new_l3']}), {res['fetched_pages']} downloaded", flush=True)
    return res


# ---------------------------------------------------------------------------
# Targets and thread URLs
# ---------------------------------------------------------------------------
def load_url_cache():
    cache = {}
    if URL_CACHE.is_file():
        for line in URL_CACHE.read_text(encoding="utf-8").splitlines():
            parts = re.split(r"[;\t]", line.strip(), maxsplit=1)
            if len(parts) == 2 and parts[1].startswith("http"):
                cache[parts[0].strip().upper()] = parts[1].strip()
    return cache


async def resolve_stock_url(context, symbol):
    """Look up a stock's 100-People-100-Stocks topic via ThaiVI's stock search (forum 49)."""
    search_url = (f"{BOARD_URL}/app.php/m_stock_search/search?"
                  f"keywords={urllib.parse.quote(symbol.upper())}&fid%5B0%5D=49")
    try:
        resp = await context.request.get(search_url, max_redirects=0, timeout=30000)
        m = re.search(r"[?&]t=(\d+)", resp.headers.get("location", ""))
        if not m and resp.ok:
            m = re.search(r"viewtopic\.php\?[^\"']*?t=(\d+)", await resp.text())
        if m:
            return f"{BOARD_URL}/viewtopic.php?t={m.group(1)}"
    except Exception as e:
        print(f"    [!] Lookup error for {symbol}: {type(e).__name__}", flush=True)
    return None


async def thread_url(context, ticker, cache):
    T = ticker.upper()
    if T in cache:
        return cache[T]
    url = await resolve_stock_url(context, T)
    print(f"  [lookup] {T}: {url or 'NOT FOUND'}", flush=True)
    if url:
        cache[T] = url
        URL_CACHE.parent.mkdir(parents=True, exist_ok=True)
        with URL_CACHE.open("a", encoding="utf-8") as cf:
            cf.write(f"{T};{url}\n")
    await asyncio.sleep(0.5)
    return url


def blacklist():
    return set(common.read_list("blacklist")) | set(common.read_list_lake_blacklist())


def read_all_list():
    if not ALL_LIST.is_file():
        return []
    return [l.split("#")[0].strip().upper() for l in ALL_LIST.read_text(encoding="utf-8").splitlines()
            if l.split("#")[0].strip()]


def pick_targets(args):
    """Tickers in order; blacklist always removed (zone rule PENDING-3). Returns (tickers, mode label)."""
    if getattr(args, "queue", False):
        tickers, mode = common.queue(), "queue"
    elif getattr(args, "holdlist", False):
        tickers, mode = common.read_list("holdlist"), "holdlist"
    elif getattr(args, "watchlist", False):
        tickers, mode = common.read_list("watchlist"), "watchlist"
    elif getattr(args, "alllist", False):
        tickers, mode = read_all_list(), "alllist"
    elif getattr(args, "list_file", None):
        tickers = [l.split("#")[0].split(";")[0].strip() for l in
                   Path(args.list_file).read_text(encoding="utf-8").splitlines() if l.split("#")[0].strip()]
        mode = "list-file"
    else:
        tickers = [t for x in args.tickers for t in tdb.split_tickers(x)]
        mode = "single" if len(tickers) == 1 else "multiple"
    out, bl = [], blacklist()
    for t in (x.upper() for x in tickers):
        if t in bl:
            print(f"[skip] {t} is on the blacklist", flush=True)
        elif t not in out:
            out.append(t)
    return out, mode


def unknown_tickers(tickers):
    known = set(read_all_list())
    return [t for t in tickers if known and t not in known]


def digest_only(tickers):
    """--digest-only: rebuild the digest in the cache from the saved JSON; no browser, no network."""
    if tickers == ["ALL"]:
        tickers = sorted(p.parent.name for p in CACHE_ROOT.glob("*/*_posts_data.json"))
    bad = 0
    for t in tickers:
        try:
            run_digest(cache_dir(t))
        except Exception as e:  # one broken folder must not stop the rest
            print(f"[-] {t}: {e}", flush=True)
            bad += 1
    print(f"digest rebuilt for {len(tickers) - bad}/{len(tickers)} ticker(s)", flush=True)
    common.audit(",".join(tickers) or "-", "THAIVI_DIGEST", len(tickers) - bad, "SUCCESS" if not bad else f"ERROR {bad} failed")
    return 1 if bad else 0


# ---------------------------------------------------------------------------
# One run at a time + stop request (used by the dashboard)
# ---------------------------------------------------------------------------
def pid_alive(pid):
    try:
        pid = int(pid)
    except (TypeError, ValueError):
        return False
    if pid <= 0:
        return False
    if os.name == "nt":   # os.kill(pid, 0) would END the process on Windows; ask the kernel instead
        import ctypes
        k = ctypes.windll.kernel32
        h = k.OpenProcess(0x1000, False, pid)          # PROCESS_QUERY_LIMITED_INFORMATION
        if not h:
            return False
        code = ctypes.c_ulong()
        ok = k.GetExitCodeProcess(h, ctypes.byref(code))
        k.CloseHandle(h)
        return bool(ok) and code.value == 259          # STILL_ACTIVE
    try:
        os.kill(pid, 0)
        return True
    except OSError:
        return False


def running_pid():
    """PID of a fetch that is running now, or None (a lock left by a crashed run is ignored)."""
    try:
        pid = int(LOCK_FILE.read_text(encoding="utf-8").split()[0])
    except (OSError, ValueError, IndexError):
        return None
    return pid if pid_alive(pid) else None


def acquire_lock():
    if running_pid():
        return False
    LOCK_FILE.parent.mkdir(parents=True, exist_ok=True)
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
    """Ask a running fetch to stop after the stock it is on."""
    STOP_FILE.parent.mkdir(parents=True, exist_ok=True)
    STOP_FILE.write_text(datetime.now().isoformat(timespec="seconds"), encoding="utf-8")


async def main_async(args, tickers, mode):
    from playwright.async_api import async_playwright
    creds = thaivi_creds()
    cache = load_url_cache()
    if args.url:
        cache[tickers[0]] = args.url.strip()
    db = tdb.connect()
    run_id = tdb.start_run(db, args.actor, mode, len(tickers))
    stopped, login_failed = False, False
    touched = []            # stocks with new lake files -> index refreshed at the end
    with Receipt("THAIVI_FETCH", target=",".join(tickers) if len(tickers) <= 5 else f"{mode} ({len(tickers)})",
                 actor=args.actor) as r:
        async with async_playwright() as p:
            # One browser for the whole batch; a login made for one stock carries over to the next
            browser = await p.chromium.launch(headless=True)
            probe = await browser.new_page()
            ua = f"{await probe.evaluate('navigator.userAgent')} {BOT_TAG}"   # the real browser UA + who we are
            await probe.close()
            context = await browser.new_context(user_agent=ua, viewport={"width": 1280, "height": 900})
            await context.route("**/*", block_unnecessary_requests)
            await apply_cookies(context, creds["cookie"])
            try:
                for idx, T in enumerate(tickers, start=1):
                    if STOP_FILE.exists():
                        STOP_FILE.unlink(missing_ok=True)
                        stopped = True
                        print(f"\n[stop] Stop requested: {idx - 1}/{len(tickers)} done; the rest is left for the next run.", flush=True)
                        break
                    print(f"\n=== [{idx}/{len(tickers)}] {T} ===", flush=True)
                    tdb.item_start(db, run_id, T)
                    try:
                        seed_from_thstock(T)
                    except Exception as e:
                        print(f"[!] seeding from Thstock failed: {e}", flush=True)
                    url = await thread_url(context, T, cache)
                    if not url:
                        r.fail(f"{T}: no ThaiVI thread found")
                        common.audit(T, "THAIVI_FETCH", 0, "ERROR no thread found", args.actor)
                        tdb.item_done(db, run_id, T, "NO_THREAD", note="no ThaiVI thread found")
                        continue
                    try:
                        res = await scrape_topic(context, url, T, creds, db, pages=args.pages, fetch_all=args.all,
                                                 delay=args.delay, refetch=args.refetch, digest=not args.no_digest)
                    except LoginError as e:   # every later stock would fail the same way: STOP
                        r.fail(f"login: {e}")
                        common.audit(T, "THAIVI_FETCH", 0, "ERROR login", args.actor)
                        tdb.item_done(db, run_id, T, "ERROR", note=f"login: {e}")
                        print(f"[-] {e}\n[-] Stopping the batch.", flush=True)
                        login_failed = True
                        break
                    except Exception as e:   # one bad topic must not kill a long batch
                        r.fail(f"{T}: {type(e).__name__}: {e}")
                        common.audit(T, "THAIVI_FETCH", 0, f"ERROR {type(e).__name__}", args.actor)
                        tdb.item_done(db, run_id, T, "ERROR", note=f"{type(e).__name__}: {e}")
                        continue
                    if res.get("error"):
                        r.fail(f"{T}: {res['error']}")
                        common.audit(T, "THAIVI_FETCH", 0, f"ERROR {res['error']}", args.actor)
                        tdb.item_done(db, run_id, T, "ERROR", note=res["error"])
                        continue
                    r.fetched(res["fetched_pages"])
                    r.new(res["new_posts"])
                    r.duplicate(res["posts"] - res["new_posts"])
                    for pg in res["failed_pages"]:
                        r.fail(f"{T}: page {pg} not fetched")
                    written = []
                    if args.no_lake:
                        print("[i] --no-lake: nothing written to the lake", flush=True)
                    else:
                        written = lake_outputs(T, res, force_full=args.snapshot)
                        for f in written:
                            r.verify_file(f)
                        if written:
                            touched.append(T)
                        print(f"[+] lake: {len(written)} file(s) -> {refs_dir(T)}" if written
                              else "[i] lake: nothing new to write", flush=True)
                    status = "SUCCESS" if res["ok"] else "WARNING"
                    common.audit(T, "THAIVI_FETCH", len(written),
                                 status if res["ok"] else f"WARNING pages failed {res['failed_pages']}", args.actor)
                    tdb.item_done(db, run_id, T, status, res["fetched_pages"], res["posts"], res["new_posts"],
                                  res["new_l1"], res["new_l3"], len(written),
                                  "" if res["ok"] else f"pages failed {res['failed_pages']}")
            finally:
                await browser.close()
        final = "STOPPED" if stopped else "ERROR" if login_failed else r.status
        tdb.finish_run(db, run_id, final, "; ".join(r.errors[:3]))
    if touched:
        import rebuild_index
        rebuild_index.refresh(touched, log=lambda m: print(m, flush=True))
    db.close()
    return 0 if r.status == "SUCCESS" else 1


def main():
    ap = argparse.ArgumentParser(description="ThaiVI 100-People-100-Stocks threads -> cache + SQLite + lake")
    ap.add_argument("tickers", nargs="*", help="BH, or several: BH,CPALL,VIH (commas or spaces); 'all' with --digest-only")
    grp = ap.add_mutually_exclusive_group()
    grp.add_argument("--holdlist", action="store_true", help="config\\holdlist.txt")
    grp.add_argument("--watchlist", action="store_true", help="config\\watchlist.txt")
    grp.add_argument("--alllist", action="store_true", help="<lake>\\all-list-TH.txt")
    grp.add_argument("--queue", action="store_true", help="holdlist then watchlist")
    grp.add_argument("--list-file", "-l", help="text file, one ticker per line ('#' comments; 'TICKER;url' ok)")
    ap.add_argument("--url", help="thread URL for a single ticker (skips the lookup, this run only)")
    ap.add_argument("--pages", "-n", type=int, default=None,
                    help=f"check only the latest N pages (default: auto = latest {FIRST_PAGES}, continuing from the last cached page)")
    ap.add_argument("--all", action="store_true", help="the whole thread")
    ap.add_argument("--refetch", action="store_true", help="download pages in the range again even if cached")
    ap.add_argument("--resume", "-r", action="store_true", help="accepted for compatibility; reusing the cache is the default")
    ap.add_argument("--delay", type=float, default=1.5, help="polite wait seconds between pages (default 1.5, minimum 1.0)")
    ap.add_argument("--no-digest", action="store_true", help="do not build DIGEST_thaivi_*.md")
    ap.add_argument("--no-lake", action="store_true", help="cache + database only, nothing in the lake")
    ap.add_argument("--snapshot", action="store_true", help="also write the full set to the lake (normally only monthly)")
    ap.add_argument("--dry-run", action="store_true", help="print the stocks that would be fetched, then stop")
    ap.add_argument("--digest-only", action="store_true", help="rebuild DIGEST files from the cache; no browser")
    ap.add_argument("--stop", action="store_true", help="ask a running fetch to stop after its current stock")
    ap.add_argument("--actor", default="CLI_MANUAL")
    args = ap.parse_args()
    args.delay = max(1.0, args.delay)

    if args.stop:
        pid = running_pid()
        if pid:
            request_stop()
        print(f"stop requested for PID {pid}" if pid else "no fetch is running")
        common.audit("thaivi", "THAIVI_STOP", 0, "SUCCESS" if pid else "SKIP not running", args.actor)
        sys.exit(0)
    if args.digest_only:
        sys.exit(digest_only([t for x in args.tickers for t in tdb.split_tickers(x)]))
    tickers, mode = pick_targets(args)
    if not tickers:
        ap.error("give tickers (BH or BH,CPALL), --holdlist, --watchlist, --alllist, --queue or --list-file")
    if args.url and len(tickers) != 1:
        ap.error("--url needs exactly one ticker")
    unknown = unknown_tickers(tickers)
    if unknown:
        print(f"[warn] not in all-list-TH.txt (typo?): {', '.join(unknown)}", flush=True)
    if args.dry_run:
        print(f"[dry-run] {mode}: {len(tickers)} stock(s): {' '.join(tickers)}")
        sys.exit(0)
    if not acquire_lock():
        print(f"[-] Another ThaiVI fetch is running (PID {running_pid()}). Stop it first (--stop) or wait.", flush=True)
        common.audit("thaivi", "THAIVI_FETCH", 0, "SKIP another run in progress", args.actor)
        sys.exit(2)
    try:
        code = asyncio.run(main_async(args, tickers, mode))
    finally:
        release_lock()
    sys.exit(code)


if __name__ == "__main__":
    main()
