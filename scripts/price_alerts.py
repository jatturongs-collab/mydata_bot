"""Price alerts: TLWORLDBOND-UH-X NAV (Finnomena) and USD/THB (TradingView).

An alert fires when price <= threshold. While it is not acknowledged it asks for a sound every
BEEP_EVERY seconds, for at most RING_FOR seconds after it fired. Price back above threshold clears it,
so the next drop rings again. State lives in data\\price_alerts.json (shared by all dashboard tabs,
so only one tab beeps per interval). When an alert fires, one Telegram message is sent too
(TELEGRAM_BOT_TOKEN / TELEGRAM_CHAT_ID in .env; skipped quietly if missing).

`python -X utf8 price_alerts.py` prints current prices and states (no sound).
"""
import json
import threading
from datetime import datetime

import requests

import common

UA = "MyData-research-bot/1.0 (personal stock research; polite, rate-limited)"
STATE_FILE = common.DATA_DIR / "price_alerts.json"
BEEP_EVERY = 10 * 60          # seconds between sounds
RING_FOR = 6 * 60 * 60        # stop sounding this long after the alert fired
_LOCK = threading.Lock()

MONITORS = {
    "nav": {"label": "TLWORLDBOND-UH-X NAV", "short": "Bond NAV", "default": 10.0543, "step": 0.0001,
            "fmt": "%.4f", "url": "https://www.finnomena.com/fund/TLWORLDBOND-UH-X"},
    "usdthb": {"label": "USD / THB", "short": "USD/THB", "default": 33.73, "step": 0.01,
               "fmt": "%.3f", "url": "https://www.tradingview.com/symbols/USDTHB/?timeframe=1M"},
}


def _get_json(url):
    r = requests.get(url, headers={"User-Agent": UA, "Accept": "application/json"}, timeout=20)
    r.raise_for_status()
    return r.json()


def fetch_nav():
    """(value, 'YYYY-MM-DD') from Finnomena's public fund API (the same data the fund page shows)."""
    d = _get_json("https://www.finnomena.com/fn3/api/fund/v2/public/funds/F00002KIZB/latest")["data"]
    return float(d["value"]), d["date"][:10]


def fetch_usdthb():
    """(close, 'YYYY-MM-DD HH:MM') for FX_IDC:USDTHB, the symbol the TradingView USDTHB page shows."""
    d = _get_json("https://scanner.tradingview.com/symbol?symbol=FX_IDC:USDTHB&fields=close&no_404=true")
    return float(d["close"]), datetime.now().strftime("%Y-%m-%d %H:%M")


FETCHERS = {"nav": fetch_nav, "usdthb": fetch_usdthb}


def fetch(key):
    """{'price', 'asof', 'error'} - never raises."""
    try:
        price, asof = FETCHERS[key]()
        return {"price": price, "asof": asof, "error": None}
    except Exception as e:
        return {"price": None, "asof": None, "error": f"{type(e).__name__}: {e}"[:200]}


def load_state():
    try:
        st = json.loads(STATE_FILE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        st = {}
    for k, m in MONITORS.items():
        s = st.setdefault(k, {})
        s.setdefault("threshold", m["default"])
        for f in ("price", "asof", "checked", "triggered_at", "acked_at", "last_beep"):
            s.setdefault(f, None)
    return st


def save_state(st):
    STATE_FILE.parent.mkdir(parents=True, exist_ok=True)
    tmp = STATE_FILE.with_suffix(".tmp")
    tmp.write_text(json.dumps(st, indent=2, ensure_ascii=False), encoding="utf-8")
    tmp.replace(STATE_FILE)


def _now():
    return datetime.now()


def _age(ts, now):
    return (now - datetime.fromisoformat(ts)).total_seconds() if ts else None


def status(s, now=None):
    """'ok' | 'ringing' | 'acked' | 'expired' | 'unknown'."""
    now = now or _now()
    if s.get("price") is None:
        return "unknown"
    if not s.get("triggered_at"):
        return "ok"
    if s.get("acked_at"):
        return "acked"
    return "ringing" if _age(s["triggered_at"], now) < RING_FOR else "expired"


def update(prices, now=None):
    """Apply fresh prices ({key: fetch() result}) to the saved state.
    Returns (state, keys_that_should_beep_now). Beep times are recorded, so a second tab gets nothing."""
    now = now or _now()
    stamp = now.isoformat(timespec="seconds")
    beep, fired = [], []
    with _LOCK:
        st = load_state()
        for k, p in prices.items():
            s = st[k]
            if p.get("price") is not None:
                s["price"], s["asof"], s["checked"] = p["price"], p["asof"], stamp
            if s["price"] is None:
                continue
            if s["price"] <= s["threshold"]:
                if not s["triggered_at"]:
                    s.update(triggered_at=stamp, acked_at=None, last_beep=None)
                    fired.append((k, s["price"], s["threshold"], s["asof"]))
                    common.audit(k, f"PRICE_ALERT {s['price']} <= {s['threshold']}", actor="MANUAL_DASHBOARD")
            elif s["triggered_at"]:
                s.update(triggered_at=None, acked_at=None, last_beep=None)
                common.audit(k, f"PRICE_ALERT_CLEAR {s['price']} > {s['threshold']}", actor="MANUAL_DASHBOARD")
            if status(s, now) == "ringing" and (s["last_beep"] is None or _age(s["last_beep"], now) >= BEEP_EVERY):
                s["last_beep"] = stamp
                beep.append(k)
        save_state(st)
    if fired:
        threading.Thread(target=notify, args=(fired,), daemon=True).start()
    return st, beep


def notify(fired):
    """One Telegram message per newly fired alert (runs in a thread so the page never waits)."""
    for k, price, thr, asof in fired:
        m = MONITORS[k]
        ok, msg = common.telegram(f"Price alert: {m['label']} = {m['fmt'] % price} (as of {asof}) "
                                  f"is at or below your threshold {m['fmt'] % thr}.\n"
                                  f"Acknowledge on the dashboard Alert page.\n{m['url']}")
        common.audit(k, "PRICE_ALERT_TELEGRAM", status="SUCCESS" if ok else f"FAILED {msg}", actor="MANUAL_DASHBOARD")


def acknowledge(key):
    with _LOCK:
        st = load_state()
        st[key]["acked_at"] = _now().isoformat(timespec="seconds")
        save_state(st)
    common.audit(key, "PRICE_ALERT_ACK", actor="MANUAL_DASHBOARD")


def set_threshold(key, value):
    """New threshold re-arms the alert (the next check decides again)."""
    with _LOCK:
        st = load_state()
        st[key].update(threshold=float(value), triggered_at=None, acked_at=None, last_beep=None)
        save_state(st)
    common.audit(key, f"PRICE_ALERT_THRESHOLD {value}", actor="MANUAL_DASHBOARD")


if __name__ == "__main__":
    for k in MONITORS:
        print(k, fetch(k))
    print(json.dumps(load_state(), indent=2))
