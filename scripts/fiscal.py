"""Fiscal year end per stock (owner 2026-11-26, TMW = March).

config/fiscal_year_end.csv: ticker,fy_end_month   (a stock not listed ends its year in December = 12)

Period tokens (Q1-2569, FY-2568) follow the COMPANY's own year number = the B.E. year in which the fiscal
year STARTS (owner choice 2026-11-26). This matches the One Report number and SET's quarter labels:
  TMW (March year end): Apr 2568 - Mar 2569 = FY-2568 · quarter to 30 Jun 2569 = Q1-2569 · to 31 Dec 2569 = Q3-2569
  December year end   : Jan - Dec 2568 = FY-2568 · quarter to 31 Mar 2568 = Q1-2568   (unchanged)
SET names the ANNUAL statements by the year the fiscal year ENDS ("งบการเงิน ประจำปี 2569" = to 31 Mar 2569):
see set_annual_to_token(). SET's QUARTER labels differ per stock (TMW: start year; BTSGIF, TFFIF: end year):
column set_quarter_label in the csv, see set_quarter_to_token() / set_label().
"""
import calendar, csv
from datetime import date, timedelta
from pathlib import Path

_CSV = Path(__file__).resolve().parents[1] / "config" / "fiscal_year_end.csv"
_CACHE = None
_LABEL = {}      # ticker -> "start" | "end": how SET numbers its quarters (set_quarter_label column)


def fy_end_month(ticker=None):
    global _CACHE
    if _CACHE is None:
        _CACHE = {}
        if _CSV.is_file():
            with _CSV.open(encoding="utf-8", newline="") as h:
                for r in csv.DictReader(h):
                    t, m = (r.get("ticker") or "").strip().upper(), (r.get("fy_end_month") or "").strip()
                    if t and m.isdigit() and 1 <= int(m) <= 12:
                        _CACHE[t] = int(m)
                        _LABEL[t] = (r.get("set_quarter_label") or "start").strip().lower()
    return _CACHE.get((ticker or "").upper(), 12)


def period_from_date(mon, y, ticker=None):
    """Period END (month, year CE or BE) -> token 'Qn-YYYY' / 'FY-YYYY' (BE start year), or None if not a quarter end."""
    m0 = fy_end_month(ticker) % 12                       # December -> 0: the fiscal year starts in January
    if (mon - m0) % 3:
        return None
    y_be = y if y > 2400 else y + 543
    start = y_be if mon > m0 else y_be - 1
    n = ((mon - m0 - 1) % 12) // 3 + 1
    return f"FY-{start}" if n == 4 else f"Q{n}-{start}"


def period_end(per, ticker=None):
    """'Q1-2569' / 'FY-2568' -> date of the period end."""
    tag, y_be = per.split("-")
    m0 = fy_end_month(ticker) % 12
    n = 4 if tag == "FY" else int(tag[1])
    mon = (m0 + 3 * n - 1) % 12 + 1
    y = int(y_be) - 543 + (0 if mon > m0 else 1)
    return date(y, mon, calendar.monthrange(y, mon)[1])


def set_annual_to_token(y_label, ticker=None):
    """SET annual label year (year in which the fiscal year ENDS) -> 'FY-<start year>'."""
    return f"FY-{int(y_label) if fy_end_month(ticker) == 12 else int(y_label) - 1}"


def token_to_set_annual(y_start, ticker=None):
    """Start-year FY number -> SET's annual label year (inverse of set_annual_to_token)."""
    return int(y_start) if fy_end_month(ticker) == 12 else int(y_start) + 1


def _quarter_offset(ticker=None):
    """SET quarter label year - start year: 0 (start, default) or 1 (end; non-December stocks only)."""
    fy_end_month(ticker)
    return 1 if fy_end_month(ticker) != 12 and _LABEL.get((ticker or "").upper()) == "end" else 0


def set_quarter_to_token(q, y_label, ticker=None):
    """SET quarter folder label (Q2, 2569) -> 'Q2-<start year>'. BTSGIF/TFFIF label by the FY-end year (owner csv)."""
    return f"Q{int(str(q).lstrip('Qq'))}-{int(y_label) - _quarter_offset(ticker)}"


def token_to_set_quarter(y_start, ticker=None):
    """Start-year number of a quarter token -> SET's quarter label year (inverse of set_quarter_to_token)."""
    return int(y_start) + _quarter_offset(ticker)


def set_label(per, ticker=None):
    """'Q2-2569' / 'FY-2568' -> SET's '2569Q2' / '2569Q4' (for --period and logs)."""
    tag, y = per.split("-")
    if tag == "FY":
        return f"{token_to_set_annual(y, ticker)}Q4"
    return f"{token_to_set_quarter(y, ticker)}{tag}"


def recent_period_ends(today, ticker=None, n=6):
    """The last n period ends on or before today, newest first -> [(token, end date)]."""
    m0 = fy_end_month(ticker) % 12
    out, y, mon = [], today.year, today.month
    while len(out) < n:
        if (mon - m0) % 3 == 0:
            d = date(y, mon, calendar.monthrange(y, mon)[1])
            if d <= today:
                out.append((period_from_date(mon, y, ticker), d))
        mon -= 1
        if mon == 0:
            y, mon = y - 1, 12
    return out


def deadline(per, ticker=None):
    """SET filing deadline: quarter + 45 days, full year + 60 days."""
    return period_end(per, ticker) + timedelta(days=60 if per.startswith("FY") else 45)


if __name__ == "__main__":
    _CACHE = {"TMW": 3}
    assert period_from_date(6, 2569, "TMW") == "Q1-2569" and period_from_date(12, 2025, "TMW") == "Q3-2568"
    assert period_from_date(3, 2026, "TMW") == "FY-2568" and period_from_date(9, 2569, "TMW") == "Q2-2569"
    assert period_from_date(3, 2569, "X") == "Q1-2569" and period_from_date(12, 2568, "X") == "FY-2568"
    assert period_from_date(5, 2569, "X") is None
    assert period_end("FY-2568", "TMW") == date(2026, 3, 31) and period_end("Q3-2568", "TMW") == date(2025, 12, 31)
    assert period_end("FY-2568", "X") == date(2025, 12, 31) and period_end("Q1-2569", "X") == date(2026, 3, 31)
    assert set_annual_to_token(2569, "TMW") == "FY-2568" and set_annual_to_token(2568, "X") == "FY-2568"
    assert recent_period_ends(date(2026, 11, 26), "TMW", 2) == [("Q2-2569", date(2026, 9, 30)), ("Q1-2569", date(2026, 6, 30))]
    assert deadline("Q1-2569", "X") == date(2026, 5, 15) and deadline("FY-2568", "X") == date(2026, 3, 1)
    _LABEL.update({"TMW": "start", "B": "end"}); _CACHE["B"] = 3; _CACHE["F"] = 9; _LABEL["F"] = "end"
    assert set_quarter_to_token("Q1", 2569, "TMW") == "Q1-2569" and set_quarter_to_token("Q2", 2569, "B") == "Q2-2568"
    assert period_end(set_quarter_to_token("Q2", 2569, "B"), "B") == date(2025, 9, 30)      # BTSGIF header 30 Sep 2568
    assert period_end(set_quarter_to_token("Q1", 2569, "F"), "F") == date(2025, 12, 31)     # TFFIF header 31 Dec 2568
    assert set_label("Q2-2569", "B") == "2570Q2" and set_label("Q2-2569", "TMW") == "2569Q2"
    assert set_label("FY-2568", "F") == "2569Q4" and set_label("Q3-2569", "X") == "2569Q3"
    print("fiscal.py self-test OK")
