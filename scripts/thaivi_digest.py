r"""thaivi_digest.py - turn <TICKER>_posts_data.json into small, citable files for an LLM (no network, stdlib only).
Ported from D:\AI\script\fetch_thaivi\thaivi_digest.py (2026-11-16).

Called by fetch_thaivi.py after every fetch (skip with --no-digest), or on its own:
  python -X utf8 thaivi_digest.py build <cache_dir>                 # e.g. data\thaivi\BH
  python -X utf8 thaivi_digest.py grep  <cache_dir> "Maersk|ลูกค้า" [--ctx 160] [--max 40]
  python -X utf8 fetch_thaivi.py BH --digest-only                    # rebuild from the cached JSON, no browser

Writes next to the JSON (read in this order; ~5-10% of combined_thaivi_100P.txt):
  DIGEST_thaivi_entities.md  Latin names (customers, partners, competitors) -> post numbers
  DIGEST_thaivi_topics.md    9 topics -> posts + one snippet each, first-hand posts first
  DIGEST_thaivi_index.md     one line per post: #, date, author, likes, kind, chars, preview
  DIGEST_thaivi_members.md   full text of member posts (first-hand, or own analysis > 400 chars)

Post kind: repost (news / broker note), member-firsthand (company visit, IR, Opp Day), member, member-reply.
Cite as [TVI #post_num, YYYY-MM-DD, author].
Topic keywords: edit DEFAULT_TOPICS, or put config\thaivi_topics.json (same shape).
"""
import argparse
import collections
import glob
import json
import os
import re
import sys

DEFAULT_TOPICS = {
    "business_model": ["โมเดลธุรกิจ", "ประกอบธุรกิจ", "ลักษณะธุรกิจ", "business model"],
    "capacity": ["ความจุ", "ความสามารถในการรองรับ", "capacity", "utili[sz]ation", "อัตราการใช้", "TEU", "เตียง", "สาขา", "กำลังการผลิต"],
    "lease_concession": ["สัญญาเช่า", "สัมปทาน", "ใบอนุญาต", "concession", "lease", "license", "ต่ออายุ", "หมดอายุ"],
    "market_share_competitors": ["ส่วนแบ่งตลาด", "คู่แข่ง", "market share", "competitor"],
    "customers": ["ลูกค้า", "customer", "สายเรือ", "สายการเดินเรือ", "คู่ค้า", "รายใหญ่"],
    "revenue_tariff_margin": ["โครงสร้างรายได้", "สัดส่วนรายได้", "ค่าบริการ", "อัตราค่า", "tariff", "GPM", "อัตรากำไรขั้นต้น", "margin", "breakeven", "จุดคุ้มทุน"],
    "risks": ["ความเสี่ยง", "risk", "ปัจจัยเสี่ยง"],
    "historical_financials": ["รายได้รวม", "กำไรสุทธิ", "EBITDA", "D/E", "หนี้สิน", "งบ q", "งบไตรมาส"],
    "guidance_forecast": ["คาดการณ์", "เป้าหมาย", "ประมาณการ", "forecast", "guidance", "capex", "ลงทุน", "ขยาย"],
}
REPOST_HINTS = re.compile(r'(Source\s*[-:]|ที่มา\s*[:：]|https?://|บล\.|บทวิเคราะห์|ราคาเป้าหมาย|แนะนำ\s*["“]?(ซื้อ|ถือ|ขาย)|'
                          r'efinance|kaohoon|ข่าวหุ้น|มิติหุ้น|ทันหุ้น|กรุงเทพธุรกิจ|ประชาชาติ|IQ สำนัก|SEC News|\*คำเตือน)', re.I)
FIRSTHAND = re.compile(r'(สอบถาม\s*IR|ถาม\s*IR|IR\s*(แจ้ง|ให้ข้อมูล|บอก)|company visit|ไป\s*visit|ไปเยี่ยม|ได้มีโอกาส|'
                       r'คุยกับ(บริษัท|IR|ผู้บริหาร)|ฟังจาก\s*opp|ไปประชุม)', re.I)
GENERIC = set((
    'Container Barge Depot Feeder Freight Free Forwarding Zone Th Terminal Port Service Services Line Lines Logistics Company '
    'Group Thailand Thai Bangkok Ltd Co Public Limited Inc Report Market Day Opportunity Total Revenue Net Profit Asia Europe China '
    'Year Quarter Update News Note Page Link File Video Capacity Warehouse Yard Truck Transport Shipping Cargo Ship Vessel Record '
    'Filing Inland Mediterranean IQ Hospital Clinic Medical Health Bank Fund Energy Power Plant Project Projects Phase '
    'January February March April May June July August September October November December '
    'Monday Tuesday Wednesday Thursday Friday Saturday Sunday').split())
STOP = set(('SET MAI IPO EPS GPM NPM ROE ROA YoY QoQ TEU TEUs IR CEO CFO EBITDA THB OK NP PE PBV DCF CAGR GDP FY EGM AGM '
            'BUY HOLD SELL TP OPPDAY Oppday Source http https www com co th Re The and of in to for by is a A I').split())
ENTITY_RE = re.compile(r'\b[A-Z][A-Za-z0-9&\-]{1,20}\b')


def _topics():
    p = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'config', 'thaivi_topics.json')
    t = json.load(open(p, encoding='utf-8')) if os.path.exists(p) else DEFAULT_TOPICS
    return {k: re.compile('|'.join(v), re.I) for k, v in t.items() if not k.startswith('_')}


def _tok(s):
    th = len(re.findall(r'[฀-๿]', s))
    return int(th / 1.3 + (len(s) - th) / 4)


def _table(header, rows):
    out = ['| ' + ' | '.join(header) + ' |', '|' + '|'.join([' --- '] * len(header)) + '|']
    out += ['| ' + ' | '.join(str(c).replace('|', '/').replace('\n', ' ') for c in r) + ' |' for r in rows]
    return '\n'.join(out)


def _flat(s):
    return re.sub(r'\s+', ' ', s or '').strip()


def load(fetch_dir):
    files = sorted(glob.glob(os.path.join(fetch_dir, '*_posts_data.json')))
    if not files:
        raise FileNotFoundError(f'no *_posts_data.json in {fetch_dir}')
    d = json.load(open(files[0], encoding='utf-8'))
    posts = d['posts'] if isinstance(d, dict) else d
    meta = d if isinstance(d, dict) else {}
    for p in posts:
        c = p.get('content', '') or ''
        p['date10'] = (p.get('datetime') or p.get('date') or '')[:10]
        if FIRSTHAND.search(c):
            p['kind'] = 'member-firsthand'
        elif REPOST_HINTS.search(c[:600]):
            p['kind'] = 'repost'
        else:
            p['kind'] = 'member-reply' if 'เขียน:' in c[:400] else 'member'
    by = collections.defaultdict(list)          # authors who mostly repost news = news feeds
    for p in posts:
        by[p.get('author', '')].append(p)
    for ps in by.values():
        if len(ps) >= 5 and sum(x['kind'] == 'repost' for x in ps) / len(ps) >= 0.6:
            for x in ps:
                if x['kind'] == 'member':
                    x['kind'] = 'repost'
    return meta, posts


def build(fetch_dir, per_topic=12, ctx=110, quiet=False):
    """Write the DIGEST_thaivi_*.md files into fetch_dir. Returns a small summary dict."""
    fetch_dir = str(fetch_dir)
    meta, posts = load(fetch_dir)
    url = meta.get('base_url', '')
    stock = meta.get('stock', os.path.basename(os.path.dirname(os.path.abspath(fetch_dir))))
    cite = f'Cite as [TVI #post_num, YYYY-MM-DD, author] — {url}'
    kinds = dict(collections.Counter(p['kind'] for p in posts))
    base = f'\n\n{cite}\nposts {len(posts)} | {kinds} | fetched {meta.get("fetched_at", "")}\n\n'
    class _H:  # head.format(title) without str.format, so braces in the data are safe
        @staticmethod
        def format(title):
            return f'# ThaiVI {stock} — {title}' + base
    head = _H
    files = {}

    ent = collections.defaultdict(list)
    for p in posts:
        for w in set(ENTITY_RE.findall(p.get('content', ''))):
            if w not in STOP and w not in GENERIC and w.upper() != str(stock).upper() and not re.fullmatch(r'[A-Z]?\d+[A-Z]?\d*', w):
                ent[w].append(p['post_num'])
    rows = sorted(([w, len(v), ', '.join(f'#{x}' for x in v[:25]) + (' …' if len(v) > 25 else '')]
                   for w, v in ent.items() if len(v) >= 2), key=lambda r: -r[1])[:200]
    files['DIGEST_thaivi_entities.md'] = (head.format('names → posts (customers, partners, competitors)')
                                          + 'Pick a name, then: python -X utf8 scripts/thaivi_digest.py grep data/thaivi/<TICKER> "<name>"\n\n'
                                          + _table(['name', 'posts', 'post numbers'], rows) + '\n')

    parts = [head.format('posts by topic') + f'Snippet = first keyword hit ±{ctx} chars; first-hand posts listed first.\n']
    order = {'member-firsthand': 0, 'member': 1, 'member-reply': 2, 'repost': 3}
    for name, rx in _topics().items():
        hits = [(p, m) for p in posts for m in [rx.search(p.get('content', ''))] if m]
        hits.sort(key=lambda x: (order.get(x[0]['kind'], 9), x[0]['date10']))
        parts.append(f'\n## {name} — {len(hits)} posts\n')
        for p, m in hits[:per_topic]:
            c = p['content']
            parts.append(f"- **#{p['post_num']}** {p['date10']} {p.get('author', '')} ({p['kind']}): "
                         f"{_flat(c[max(0, m.start() - ctx):m.end() + ctx])}")
        if len(hits) > per_topic:
            parts.append('- more: ' + ', '.join(f"#{p['post_num']}" for p, _ in hits[per_topic:]))
    files['DIGEST_thaivi_topics.md'] = '\n'.join(parts) + '\n'

    rows = [[p['post_num'], p['date10'], p.get('author', ''), p.get('likes', 0), p['kind'], len(p.get('content', '')),
             _flat(p.get('content', ''))[:90]] for p in posts]
    files['DIGEST_thaivi_index.md'] = head.format('one line per post') + _table(
        ['#', 'date', 'author', 'likes', 'kind', 'chars', 'preview'], rows) + '\n'

    mem = [p for p in posts if p['kind'] == 'member-firsthand' or (p['kind'] == 'member' and len(p.get('content', '')) > 400)]
    files['DIGEST_thaivi_members.md'] = head.format(f'member posts, first-hand or own analysis ({len(mem)})') + ''.join(
        f"\n## #{p['post_num']} | {p['date10']} | {p.get('author', '')} | {p['kind']} | likes {p.get('likes', 0)}\n\n"
        f"{p['content'].strip()}\n" for p in mem)

    for name, text in files.items():
        with open(os.path.join(fetch_dir, name), 'w', encoding='utf-8') as f:
            f.write(text)
    raw = sum(_tok(p.get('content', '')) for p in posts)
    summary = {'posts': len(posts), 'kinds': kinds, 'raw_tokens': raw, 'digest_tokens': {k: _tok(v) for k, v in files.items()}}
    if not quiet:
        print(f"[+] digest: {fetch_dir} | raw ≈{raw:,} tok -> entities ≈{summary['digest_tokens']['DIGEST_thaivi_entities.md']:,}, "
              f"topics ≈{summary['digest_tokens']['DIGEST_thaivi_topics.md']:,}", flush=True)
    return summary


def manifest_section(summary):
    """Markdown block fetch_thaivi.py appends to MANIFEST_thaivi.md."""
    t = summary['digest_tokens']
    return ('\n## สำหรับ LLM (อ่านไฟล์นี้แทน combined)\n\n'
            f"posts {summary['posts']} | {summary['kinds']} | combined ≈{summary['raw_tokens']:,} tokens\n\n"
            '| ลำดับ | ไฟล์ | ~tokens |\n|:---:|:---|---:|\n'
            + ''.join(f'| {i} | [`{k}`](./{k}) | {t[k]:,} |\n' for i, k in enumerate(
                ['DIGEST_thaivi_entities.md', 'DIGEST_thaivi_topics.md', 'DIGEST_thaivi_index.md', 'DIGEST_thaivi_members.md'], 1))
            + '\nค้นทั้งกระทู้: `python -X utf8 scripts/thaivi_digest.py grep data/thaivi/<TICKER> "regex"` · อ้างอิง [TVI #post, YYYY-MM-DD, author]\n')


def grep(fetch_dir, pattern, ctx=160, mx=40):
    _, posts = load(fetch_dir)
    rx = re.compile(pattern, re.I)
    n = 0
    for p in posts:
        ms = list(rx.finditer(p.get('content', '')))
        if not ms:
            continue
        n += 1
        if n > mx:
            break
        print(f"\n#{p['post_num']} | {p['date10']} | {p.get('author', '')} | {p['kind']}")
        for m in ms[:3]:
            print('  …' + _flat(p['content'][max(0, m.start() - ctx):m.end() + ctx]) + '…')
    print(f'\n[{min(n, mx)} posts shown]')


if __name__ == '__main__':
    ap = argparse.ArgumentParser(description='ThaiVI digest for LLMs')
    ap.add_argument('mode', choices=['build', 'grep'])
    ap.add_argument('folder', help='folder holding <TICKER>_posts_data.json (data/thaivi/<TICKER>)')
    ap.add_argument('pattern', nargs='?')
    ap.add_argument('--ctx', type=int, default=160)
    ap.add_argument('--max', type=int, default=40)
    a = ap.parse_args()
    if a.mode == 'build':
        print(json.dumps(build(a.folder, quiet=True), ensure_ascii=False, indent=1))
    else:
        grep(a.folder, a.pattern or '.', a.ctx, a.max)
