"""SET company news -> data/set_news.db  (no AI, no tokens).

python -X utf8 set_news.py                     # INCREMENTAL: from the last fetched news (minus 1 day overlap); first run = 3 days
python -X utf8 set_news.py --days 30           # force a window
python -X utf8 set_news.py --symbol CPALL --from 23/09/2021 --to 17/09/2026   # backfill (dd/MM/yyyy)

Polite: one session, warm-up page first, honest User-Agent. If SET refuses -> STOP, no workaround.
Every run ends with a receipt line (receipt.py); duplicates are skipped by SET news id.
"""
import argparse, json, sqlite3, sys, time
from datetime import datetime, timedelta
import requests
from common import ROOT, queue
from receipt import Receipt
import registry

DB = ROOT / "data" / "set_news.db"
LOGF = ROOT / "logs" / "set_news.log"
UA = "MyData-research-bot/1.0 (personal stock research; polite, rate-limited)"
API = "https://www.set.or.th/api/set/news/search"
HOME = "https://www.set.or.th/th/home"
PAGE = "https://www.set.or.th/th/market/news-and-alert/news"


def log(msg):
    LOGF.parent.mkdir(parents=True, exist_ok=True)
    line = f"{datetime.now():%Y-%m-%d %H:%M:%S} {msg}"
    with LOGF.open("a", encoding="utf-8") as f:
        f.write(line + "\n")
    print(line)


def db():
    DB.parent.mkdir(parents=True, exist_ok=True)
    c = sqlite3.connect(DB)
    c.execute("""CREATE TABLE IF NOT EXISTS news(
        id TEXT PRIMARY KEY, datetime TEXT, source TEXT, headline TEXT, url TEXT,
        lang TEXT, tag TEXT, raw TEXT)""")
    c.execute("""CREATE TABLE IF NOT EXISTS news_symbol(
        news_id TEXT, symbol TEXT, PRIMARY KEY(news_id, symbol))""")
    c.execute("CREATE INDEX IF NOT EXISTS ix_news_dt ON news(datetime)")
    c.execute("CREATE INDEX IF NOT EXISTS ix_sym ON news_symbol(symbol)")
    return c


def session():
    s = requests.Session()
    s.headers.update({"User-Agent": UA, "Accept": "application/json, text/plain, */*",
                      "Accept-Language": "th,en;q=0.8"})
    r = s.get(HOME, timeout=30)           # warm-up once
    log(f"warm-up {HOME} -> HTTP {r.status_code}")
    time.sleep(1.5)
    return s


def fetch(s, frm, to, symbol=""):
    params = {"symbol": symbol, "fromDate": frm, "toDate": to, "keyword": "", "lang": "th"}
    r = s.get(API, params=params, headers={"Referer": PAGE}, timeout=45)
    if r.status_code != 200:
        raise RuntimeError(f"SET refused: HTTP {r.status_code} (stopping, no workaround)")
    try:
        return r.json().get("newsInfoList", []) or []
    except ValueError:
        raise RuntimeError("SET returned non-JSON (blocked?) (stopping, no workaround)")


def store(c, items):
    """Returns (new, duplicate)."""
    new = dup = 0
    for it in items:
        nid = str(it.get("id"))
        syms = [x.strip().upper() for x in str(it.get("symbol", "")).replace(";", ",").split(",") if x.strip()]
        cur = c.execute("INSERT OR IGNORE INTO news VALUES(?,?,?,?,?,?,?,?)",
                        (nid, it.get("datetime"), it.get("source"), it.get("headline"), it.get("url"),
                         it.get("lang"), it.get("tag"), json.dumps(it, ensure_ascii=False)))
        if cur.rowcount:
            new += 1
        else:
            dup += 1
        for sy in syms:
            c.execute("INSERT OR IGNORE INTO news_symbol VALUES(?,?)", (nid, sy))
    c.commit()
    return new, dup


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--days", type=int)
    ap.add_argument("--symbol", default="")
    ap.add_argument("--from", dest="frm")
    ap.add_argument("--to")
    ap.add_argument("--actor", default="CLI_MANUAL")
    a = ap.parse_args()
    now = datetime.now()
    mark = registry.get_mark("set_news", a.symbol.upper() or "*")
    if a.frm:
        f_s, why = a.frm, "explicit --from"
    elif a.days:
        f_s, why = (now - timedelta(days=a.days)).strftime("%d/%m/%Y"), f"--days {a.days}"
    elif mark:
        f_s, why = (datetime.fromisoformat(mark) - timedelta(days=1)).strftime("%d/%m/%Y"), f"incremental from mark {mark[:16]}"
    else:
        f_s, why = (now - timedelta(days=3)).strftime("%d/%m/%Y"), "first run: 3 days"
    t_s = a.to or now.strftime("%d/%m/%Y")
    log(f"window {f_s}..{t_s} ({why})")
    c = db()
    with Receipt("set_news", a.symbol.upper() or "*", actor=a.actor) as r:
        s = session()
        items = fetch(s, f_s, t_s, a.symbol.upper())
        r.fetched(len(items))
        new, dup = store(c, items)
        r.new(new); r.duplicate(dup)
        # verify: every fetched id must now really be in the DB
        ids = [str(i.get("id")) for i in items]
        found = sum(c.execute("SELECT COUNT(*) FROM news WHERE id=?", (i,)).fetchone()[0] for i in ids)
        r.verify_true(found == len(ids), f"only {found}/{len(ids)} fetched news ids found in DB")
        newest = max((i.get("datetime") for i in items if i.get("datetime")), default=None)
        if newest and found == len(ids):
            registry.set_mark("set_news", newest, a.symbol.upper() or "*")
        log(f"fetched {len(items)}, new {new}, duplicate {dup}; mark -> {newest}")
    wl = queue()
    if wl:
        q = ",".join("?" * len(wl))
        since = datetime.strptime(f_s, "%d/%m/%Y").strftime("%Y-%m-%d")
        rows = c.execute(f"""SELECT symbol, COUNT(*) FROM news_symbol WHERE symbol IN ({q})
                             AND news_id IN (SELECT id FROM news WHERE datetime >= ?)
                             GROUP BY symbol""", wl + [since]).fetchall()
        print("watch/hold list hits since", since, ":", dict(rows) or "none")


if __name__ == "__main__":
    main()
