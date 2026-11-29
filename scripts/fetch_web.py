"""fetch_web: open a web page that lists reports (an "insights" / research index), follow each report link and save
the report as  .html  (the rendered page),  .pdf  (browser print)  and  .md  (text + tables)  in a folder you choose.

    python -X utf8 fetch_web.py --url https://abcdfundth.com/insights --dest D:\\data_lake\\HK\\China_school
    python -X utf8 fetch_web.py --url ... --dest ... --list-only          # show the report links, download nothing
    python -X utf8 fetch_web.py --url ... --dest ... --match /reports/    # only links whose URL contains /reports/

Which links are reports: same site as the index page, not a file asset, and (without --match) a path at least three
folders deep, like /reports/2026/11/<name>/ (menu pages such as /about.html are one folder deep and are left out).

Index + no duplicates: every saved report is one row in  <dest>/_fetch_web_index.csv  and in the global
data/fetch_web/index.jsonl  (url, date, title, files, sha256 of the page text). A report URL already indexed for that
folder (with its files still there) is skipped; a page whose text is byte-identical to one already saved is skipped too.
File names come from naming.make_name:  YYYY-MM-DD_WEB_<slug>.html|.pdf|.md  (date = article:published_time, <time>,
or /YYYY/MM/ in the URL). Copy-only: never overwrites; the destination must be inside the data lake.
Polite: honest User-Agent, a delay between pages, one page at a time.
"""
import argparse, csv, hashlib, json, re, sys, time
import urllib.parse
from datetime import date, datetime
from pathlib import Path

import requests
from bs4 import BeautifulSoup, Comment, NavigableString, Tag

import naming
from common import DATA_DIR, LAKE
from fetch_ir_web import parse_date
from receipt import Receipt

UA = "mydata_bot/1.0 (personal investment research; polite fetcher)"
WEB_DIR = DATA_DIR / "fetch_web"
GLOBAL_INDEX = WEB_DIR / "index.jsonl"
SITES = WEB_DIR / "sites.json"
INDEX_NAME = "_fetch_web_index.csv"
INDEX_COLS = ["fetched_at", "date", "title", "url", "html", "pdf", "md", "sha256", "status"]
DELAY = 1.5
ASSET = re.compile(r"(?i)\.(css|js|png|jpe?g|gif|svg|webp|ico|woff2?|ttf|xml|json|zip|mp4|mp3)$")


# ---------- links ----------
def norm_url(u):
    """Same page -> same key: drop fragment, query order kept, trailing index.html and slash removed, host lowercased."""
    p = urllib.parse.urlsplit(u.strip())
    path = re.sub(r"/index\.html?$", "/", p.path)
    path = path.rstrip("/") or "/"
    return urllib.parse.urlunsplit((p.scheme.lower(), p.netloc.lower(), path, p.query, ""))


def page_url(u):
    """URL to open: index.html dropped, directory pages end with '/'."""
    p = urllib.parse.urlsplit(u.strip())
    path = re.sub(r"/index\.html?$", "/", p.path)
    return urllib.parse.urlunsplit((p.scheme, p.netloc, path, p.query, ""))


def find_links(html, base_url, match=""):
    """Report links on the index page -> list of {url, text} in page order, unique."""
    soup = BeautifulSoup(html, "html.parser")
    host = urllib.parse.urlsplit(base_url).netloc.lower()
    me = norm_url(base_url)
    out, seen = [], set()
    for a in soup.find_all("a", href=True):
        h = a["href"].strip()
        if not h or h.startswith(("#", "mailto:", "tel:", "javascript:")):
            continue
        full = urllib.parse.urljoin(base_url, h)
        p = urllib.parse.urlsplit(full)
        if p.scheme not in ("http", "https") or p.netloc.lower() != host or ASSET.search(p.path):
            continue
        key = norm_url(full)
        text = re.sub(r"\s+", " ", a.get_text(" ")).strip()
        if key in seen:                         # card layouts link a report twice: keep the longer link text
            hit = next(o for o in out if norm_url(o["url"]) == key)
            if len(text) > len(hit["text"]):
                hit["text"] = text
            continue
        if key == me:
            continue
        if match:
            if match.lower() not in full.lower():
                continue
        else:
            segs = [s for s in re.sub(r"/index\.html?$", "", p.path).split("/") if s]
            if len(segs) < 3:
                continue
        seen.add(key)
        out.append({"url": page_url(full), "text": text})
    return out


# ---------- article -> date, slug, markdown ----------
def article_date(soup, url):
    for sel, attr in (('meta[property="article:published_time"]', "content"), ('meta[name="date"]', "content"),
                      ('meta[itemprop="datePublished"]', "content"), ("main time[datetime]", "datetime"),
                      ("article time[datetime]", "datetime")):
        el = soup.select_one(sel)
        if el and parse_date(el.get(attr, "")):
            return parse_date(el.get(attr, "")), "page"
    m = re.search(r"/((?:19|20)\d{2})/(\d{1,2})(?:/(\d{1,2}))?/", urllib.parse.urlsplit(url).path)
    if m:
        try:
            return date(int(m[1]), int(m[2]), int(m[3] or 1)).isoformat(), "url"
        except ValueError:
            pass
    main = soup.find("main") or soup.find("article") or soup.body
    d = parse_date(main.get_text(" ")[:3000]) if main else None
    return (d, "text") if d else (date.today().isoformat(), "today")


def slug_of(url):
    segs = [s for s in re.sub(r"/index\.html?$", "", urllib.parse.urlsplit(url).path).split("/") if s]
    stem = Path(urllib.parse.unquote(segs[-1] if segs else "page")).stem
    stem = re.sub(r"[^A-Za-z0-9._-]+", "-", stem).strip("-.")
    return stem[:80] or "page"


def _inline(el, base):
    if isinstance(el, Comment):
        return ""
    if isinstance(el, NavigableString):
        return re.sub(r"\s+", " ", str(el))
    if not isinstance(el, Tag) or el.name in ("script", "style", "noscript", "svg", "button"):
        return ""
    inner = "".join(_inline(c, base) for c in el.children)
    if el.name in ("strong", "b") and inner.strip():
        return f"**{inner.strip()}** "
    if el.name in ("em", "i") and inner.strip():
        return f"*{inner.strip()}* "
    if el.name == "code":
        return f"`{inner.strip()}`"
    if el.name == "br":
        return "\n"
    if el.name == "a" and el.get("href") and inner.strip() and not el["href"].startswith("#"):
        return f"[{inner.strip()}]({urllib.parse.urljoin(base, el['href'])})"
    if el.name == "img":
        src, alt = el.get("src", ""), el.get("alt", "").strip()
        if not src or src.startswith("data:"):        # inline images: keep the alt text only, not the bytes
            return f"[image: {alt}]" if alt else ""
        return f"![{alt}]({urllib.parse.urljoin(base, src)})"
    return inner


def _cell(c, base):
    return re.sub(r"\s+", " ", _inline(c, base)).replace("|", "\\|").strip()


def _table(t, base):
    rows = [[_cell(c, base) for c in tr.find_all(["th", "td"])] for tr in t.find_all("tr")]
    rows = [r for r in rows if any(r)]
    if not rows:
        return ""
    n = max(len(r) for r in rows)
    rows = [r + [""] * (n - len(r)) for r in rows]
    lines = ["| " + " | ".join(rows[0]) + " |", "|" + " --- |" * n]
    lines += ["| " + " | ".join(r) + " |" for r in rows[1:]]
    cap = t.find("caption")
    return ((f"*{_cell(cap, base)}*\n\n") if cap else "") + "\n".join(lines)


BLOCK = {"p", "div", "section", "article", "main", "header", "footer", "aside", "figure", "figcaption", "ul", "ol",
         "li", "table", "blockquote", "pre", "h1", "h2", "h3", "h4", "h5", "h6", "hr", "dl", "dt", "dd", "details",
         "summary"}


def _blocks(el, base, out, depth=0):
    for c in el.children:
        if isinstance(c, Comment):
            continue
        if isinstance(c, NavigableString):
            s = re.sub(r"\s+", " ", str(c)).strip()
            if s:
                out.append(s)
            continue
        if not isinstance(c, Tag) or c.name in ("script", "style", "noscript", "svg", "nav", "form", "button",
                                                "template", "iframe"):
            continue
        n = c.name
        if n in ("h1", "h2", "h3", "h4", "h5", "h6"):
            t = _cell(c, base).replace("\\|", "|")
            if t:
                out.append("#" * int(n[1]) + " " + t)
        elif n == "table":
            md = _table(c, base)
            if md:
                out.append(md)
        elif n in ("ul", "ol"):
            items = []
            for i, li in enumerate(c.find_all("li", recursive=False), 1):
                sub = [x for x in li.children if isinstance(x, Tag) and x.name in ("ul", "ol")]
                for s in sub:
                    s.extract()
                txt = re.sub(r"\s+", " ", _inline(li, base)).strip()
                items.append("  " * depth + (f"{i}. " if n == "ol" else "- ") + txt)
                for s in sub:
                    nested = []
                    _blocks(BeautifulSoup(f"<div>{s}</div>", "html.parser").div, base, nested, depth + 1)
                    items += nested
            if items:
                out.append("\n".join(items))
        elif n == "blockquote":
            inner = []
            _blocks(c, base, inner)
            if inner:
                out.append("\n".join("> " + l for l in "\n\n".join(inner).splitlines()))
        elif n == "pre":
            out.append("```\n" + c.get_text().rstrip() + "\n```")
        elif n == "hr":
            out.append("---")
        elif n == "img":
            s = _inline(c, base)
            if s:
                out.append(s)
        elif n in BLOCK or any(isinstance(x, Tag) and x.name in BLOCK for x in c.children):
            if n == "p":
                t = re.sub(r"[ \t]+", " ", _inline(c, base)).strip()
                if t:
                    out.append(t)
            else:
                _blocks(c, base, out, depth)
        else:
            t = re.sub(r"[ \t]+", " ", _inline(c, base)).strip()
            if t:
                out.append(t)


def html_to_md(html, url, title=""):
    soup = BeautifulSoup(html, "html.parser")
    root = soup.find("main") or soup.find("article") or soup.body or soup
    for junk in root.select("nav, header.site-header, footer.site-footer, [aria-hidden=true]"):
        junk.decompose()
    out = []
    _blocks(root, url, out)
    body = "\n\n".join(x for x in out if x.strip())
    body = re.sub(r"\n{3,}", "\n\n", body)
    head = f"# {title}\n\n" if title and not body.lstrip().startswith("# ") else ""
    return f"{head}Source: {url}\n\n{body}\n"


# ---------- index ----------
def read_index(dest):
    f = Path(dest) / INDEX_NAME
    if not f.is_file():
        return []
    with f.open(encoding="utf-8-sig", newline="") as fh:
        return list(csv.DictReader(fh))


def append_index(dest, row):
    f = Path(dest) / INDEX_NAME
    new = not f.is_file()
    with f.open("a", encoding="utf-8-sig" if new else "utf-8", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=INDEX_COLS, extrasaction="ignore")
        if new:
            w.writeheader()
        w.writerow(row)
    WEB_DIR.mkdir(parents=True, exist_ok=True)
    with GLOBAL_INDEX.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps({**row, "dest": str(dest)}, ensure_ascii=False) + "\n")


def _done_urls(dest, rows):
    """norm url -> row, only rows whose files are still on disk."""
    out = {}
    for r in rows:
        if r.get("status") != "SAVED":
            continue
        if all((Path(dest) / r[k]).is_file() for k in ("html", "pdf", "md") if r.get(k)):
            out[norm_url(r["url"])] = r
    return out


def load_sites():
    try:
        return json.loads(SITES.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []


def remember_site(url, dest, match):
    sites = [s for s in load_sites() if not (s["url"] == url and s["dest"] == str(dest))]
    sites.insert(0, {"url": url, "dest": str(dest), "match": match, "last_run": datetime.now().isoformat(timespec="seconds")})
    WEB_DIR.mkdir(parents=True, exist_ok=True)
    SITES.write_text(json.dumps(sites[:30], ensure_ascii=False, indent=2), encoding="utf-8")


def check_dest(dest):
    """The destination must be inside the data lake (zone rule). -> resolved Path or raises ValueError."""
    d = Path(dest).expanduser().resolve()
    lake = LAKE.resolve()
    if d != lake and lake not in d.parents:
        raise ValueError(f"destination must be inside the data lake {lake}: {d}")
    return d


# ---------- browser ----------
def _get(url):
    time.sleep(DELAY)
    r = requests.get(url, headers={"User-Agent": UA}, timeout=30)
    r.raise_for_status()
    r.encoding = r.encoding if r.encoding and r.encoding.lower() != "iso-8859-1" else "utf-8"
    return r.text


def _render(page, url):
    """Open url, let the scripts finish, scroll once so lazy parts load. -> (final url, html)."""
    time.sleep(DELAY)
    page.goto(url, wait_until="domcontentloaded", timeout=60000)
    try:
        page.wait_for_load_state("networkidle", timeout=20000)
    except Exception:
        pass
    page.evaluate("""async () => { for (let y = 0; y < document.body.scrollHeight; y += 1500) {
                       window.scrollTo(0, y); await new Promise(r => setTimeout(r, 80)); } window.scrollTo(0, 0); }""")
    try:
        page.wait_for_load_state("networkidle", timeout=10000)
    except Exception:
        pass
    host = urllib.parse.urlsplit(page.url).netloc.lower()
    frames = {}
    for f in page.frames:            # same-site iframes (some sites put the whole report in one)
        if f is page.main_frame or urllib.parse.urlsplit(f.url).netloc.lower() != host:
            continue
        try:
            frames[norm_url(f.url)] = (f.url, f.content())
        except Exception:
            pass
    return page.url, page.content(), frames


def _with_base(html, url):
    """Saved .html keeps working (styles, images) by pointing relative links at the original site."""
    if re.search(r"(?i)<base\s", html):
        return html
    return re.sub(r"(?i)<head([^>]*)>", lambda m: f'<head{m[1]}>\n<base href="{url}">', html, count=1)


def inline_frames(html, url, frames):
    """-> (html with same-site iframes as srcdoc so the saved file shows the report offline,
           html with each iframe replaced by its body, for the markdown)."""
    if not frames:
        return html, html
    keep, flat = BeautifulSoup(html, "html.parser"), BeautifulSoup(html, "html.parser")
    for soup, mode in ((keep, "srcdoc"), (flat, "body")):
        for ifr in soup.find_all("iframe", src=True):
            hit = frames.get(norm_url(urllib.parse.urljoin(url, ifr["src"])))
            if not hit:
                continue
            furl, fhtml = hit
            if mode == "srcdoc":
                ifr["srcdoc"] = _with_base(fhtml, furl)
                ifr["data-src"] = ifr["src"]
                del ifr["src"]
            else:
                body = BeautifulSoup(fhtml, "html.parser")
                for a in body.find_all(["a", "img"]):
                    for k in ("href", "src"):
                        if a.get(k) and not a[k].startswith("#"):
                            a[k] = urllib.parse.urljoin(furl, a[k])
                div = flat.new_tag("div")
                div["data-frame"] = furl
                for c in list((body.body or body).children):
                    div.append(c)
                ifr.replace_with(div)
    return str(keep), str(flat)


def run(index_url, dest, match="", list_only=False, limit=0, headful=False, actor="CLI_MANUAL"):
    dest = check_dest(dest)
    from playwright.sync_api import sync_playwright
    with Receipt("fetch_web", target=urllib.parse.urlsplit(index_url).netloc, actor=actor) as rc, sync_playwright() as p:
        browser = p.chromium.launch(headless=not headful)
        ctx = browser.new_context(user_agent=UA, viewport={"width": 1280, "height": 1600})
        page = ctx.new_page()
        try:
            try:
                _, idx_html, _ = _render(page, index_url)
            except Exception as e:
                print(f"[index] browser failed ({e}); trying plain HTTP")
                idx_html = _get(index_url)
            links = find_links(idx_html, index_url, match)
            print(f"[index] {index_url} -> {len(links)} report links" + (f" (match '{match}')" if match else ""))
            rows = read_index(dest) if dest.is_dir() else []
            done = _done_urls(dest, rows)
            shas = {r["sha256"]: r for r in rows if r.get("sha256") and r.get("status") == "SAVED"}
            todo = []
            for l in links:
                state = "already saved" if norm_url(l["url"]) in done else "new"
                print(f"  [{state}] {l['url']}  {l['text'][:80]}")
                if state == "new":
                    todo.append(l)
                else:
                    rc.duplicate()
            if list_only:
                print(f"[list] {len(todo)} new · {len(links) - len(todo)} already saved · nothing downloaded")
                rc.verify_true(True, "")
                return 0
            if limit:
                todo = todo[:limit]
            if not todo:
                print("[done] nothing new")
                rc.verify_true(True, "")
            dest.mkdir(parents=True, exist_ok=True)
            existing = {f.name for f in dest.iterdir()}
            for n, l in enumerate(todo, 1):
                rc.fetched()
                url = l["url"]
                print(f"[{n}/{len(todo)}] {url}")
                try:
                    final, html, frames = _render(page, url)
                    html, flat = inline_frames(html, url, frames)
                    soup = BeautifulSoup(flat, "html.parser")
                    title = re.sub(r"\s+", " ", (soup.find("meta", property="og:title") or {}).get("content", "")
                                   or (soup.title.get_text() if soup.title else "") or l["text"]).strip()
                    md = html_to_md(flat, url, title)
                    sha = hashlib.sha256(re.sub(r"\s+", " ", md.split("\n", 3)[-1]).encode()).hexdigest()
                    if sha in shas:
                        print(f"   [dup] same text as {shas[sha]['md']}")
                        rc.duplicate()
                        continue
                    d, src = article_date(soup, url)
                    slug, v = slug_of(url), None
                    while True:
                        names = {e: naming.make_name(d, "WEB", slug=slug, version=v, ext=e) for e in (".html", ".pdf", ".md")}
                        if not any(x in existing for x in names.values()):
                            break
                        v = (v or 1) + 1
                    (dest / names[".html"]).write_text(_with_base(html, url), encoding="utf-8")
                    page.emulate_media(media="print")
                    page.pdf(path=str(dest / names[".pdf"]), format="A4", print_background=True,
                             margin={"top": "12mm", "bottom": "12mm", "left": "10mm", "right": "10mm"})
                    page.emulate_media(media="screen")
                    (dest / names[".md"]).write_text(md, encoding="utf-8")
                    ok = all(rc.verify_file(dest / x) for x in names.values())
                    existing |= set(names.values())
                    row = {"fetched_at": datetime.now().isoformat(timespec="seconds"), "date": d, "title": title,
                           "url": url, "html": names[".html"], "pdf": names[".pdf"], "md": names[".md"], "sha256": sha,
                           "status": "SAVED" if ok else "PARTIAL"}
                    append_index(dest, row)
                    shas[sha] = row
                    rc.new()
                    print(f"   [saved] {names['.md'][:-3]}.html/.pdf/.md  (date from {src})")
                except Exception as e:
                    rc.fail(f"{url}: {type(e).__name__}: {e}"[:300])
                    print(f"   [FAILED] {type(e).__name__}: {e}")
        finally:
            browser.close()
    remember_site(index_url, dest, match)
    print(f"[index] {dest / INDEX_NAME}")
    return 0


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--url", required=True, help="the page that lists the reports")
    ap.add_argument("--dest", required=True, help="folder to save into (inside the data lake)")
    ap.add_argument("--match", default="", help="only report links whose URL contains this text")
    ap.add_argument("--list-only", action="store_true", help="show the report links; download nothing")
    ap.add_argument("--limit", type=int, default=0, help="at most N new reports this run (0 = all)")
    ap.add_argument("--headful", action="store_true", help="show the browser window")
    ap.add_argument("--actor", default="CLI_MANUAL")
    a = ap.parse_args()
    print(f"### fetch_web {a.url} -> {a.dest} {datetime.now():%Y-%m-%d %H:%M:%S}")
    try:
        rc = run(a.url, a.dest, a.match, a.list_only, a.limit, a.headful, a.actor)
    except ValueError as e:
        print(f"[stop] {e}")
        return 2
    print("### DONE")
    return rc


if __name__ == "__main__":
    sys.exit(main())
