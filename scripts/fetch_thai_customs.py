#!/usr/bin/env python3
"""fetch_thai_customs.py - Thailand import/export customs data from UN Comtrade API into the data lake.

Thailand reporter code (MKT code): 764
HS codes tracked: 4707.10 (waste paper), 4804.11, 4805.19, 4805.24, 4805.25 (various paper grades), 4819 (paper packaging)
Destination: D:/data_lake/TH/<TICKER>/references/leading-indices/thai_customs/

    python -X utf8 fetch_thai_customs.py UTP --dry-run          # Check which months would be fetched
    python -X utf8 fetch_thai_customs.py UTP --apply            # Fetch and save (create new CSVs only)
    python -X utf8 fetch_thai_customs.py UTP --months 2026-10 2026-11 --apply

Output files (per month):
    <YYYY-MM>_CUSTOMS_thailand.csv  - import/export by HS code, country, flow
    _manifest.json                  - metadata of all fetches
"""

import argparse
import csv
import json
import logging
import sys
from datetime import datetime, timedelta
from pathlib import Path

import requests

sys.path.insert(0, str(Path(__file__).resolve().parent))

import common
import naming
from common import LAKE, ticker_dir, audit

UA = "mydata_bot/1.0 (personal investment research; polite, rate-limited)"
COMTRADE_API = "https://comtradeapi.un.org/public/v1/preview/C/M/HS"
REPORTER = "764"  # Thailand
HS_CODES = ["470710", "480411", "480519", "480524", "480525", "481910", "481920"]  # Paper-related
COMTRADE_PARTNERS = {
    "0": "WORLD", "36": "Australia", "156": "China", "158": "Taiwan", "360": "Indonesia",
    "392": "Japan", "410": "South Korea", "417": "Kyrgyzstan", "446": "Macao", "458": "Malaysia",
    "504": "Morocco", "608": "Philippines", "704": "Vietnam", "702": "Singapore", "764": "Thailand",
    "840": "United States", "862": "Venezuela",
}

logger = logging.getLogger(__name__)


def get_headers() -> dict:
    """Return honest User-Agent headers."""
    return {"User-Agent": UA, "Accept": "application/json"}


def fetch_comtrade_month(year_month: str) -> list[dict]:
    """
    Fetch Thailand (reporter=764) import/export data for one month via UN Comtrade API.
    year_month: 'YYYY-MM' format
    Returns list of dicts with columns: year_month, hs_code, description, country, flow, volume_tons, value_usd, source_status, fetch_time
    """
    period_str = year_month.replace("-", "")
    cmd_codes = ",".join(HS_CODES)

    params = {
        "reporterCode": REPORTER,
        "period": period_str,
        "cmdCode": cmd_codes,
        "flowCode": "M,X",  # Import and Export
    }

    rows = []
    fetch_time = datetime.now().isoformat(timespec="seconds")

    try:
        resp = requests.get(COMTRADE_API, params=params, headers=get_headers(), timeout=20)
        resp.raise_for_status()

        payload = resp.json()
        records = payload.get("data", [])

        if not records:
            logger.warning(f"UN Comtrade returned 0 records for Thailand {year_month}")
            return rows

        for rec in records:
            hs_code = str(rec.get("cmdCode", ""))
            partner_code = str(rec.get("partnerCode", ""))

            # Skip if world aggregate or no partner code
            if partner_code == "0" or not partner_code:
                continue

            flow_code = str(rec.get("flowCode", "M"))
            flow_type = "IMPORT" if flow_code in ("M", "1") else "EXPORT"

            # Get volume and value
            net_wgt_kg = rec.get("netWgt") or rec.get("qty")
            primary_val_usd = rec.get("primaryValue") or rec.get("cifvalue")

            if net_wgt_kg is None or primary_val_usd is None:
                continue

            net_wgt_kg = float(net_wgt_kg)
            primary_val_usd = float(primary_val_usd)

            if net_wgt_kg <= 0 or primary_val_usd <= 0:
                continue

            tons = round(net_wgt_kg / 1000.0, 3)

            # Map HS code to description
            hs_desc_map = {
                "470710": "Waste & scrap of paper (Recovered paper)",
                "480411": "Kraft paper, unbleached, in rolls",
                "480519": "Other paper, unbleached, 150-250 g/m2",
                "480524": "Other paper, unbleached, > 250 g/m2",
                "480525": "Other paper, unbleached, kraft-type",
                "481910": "Paper sacks",
                "481920": "Other paper bags",
            }
            hs_desc = hs_desc_map.get(hs_code, f"HS {hs_code}")
            country = COMTRADE_PARTNERS.get(partner_code, f"Country {partner_code}")

            rows.append({
                "year_month": year_month,
                "hs_code": hs_code,
                "hs_description": hs_desc,
                "country": country,
                "flow": flow_type,
                "volume_tons": tons,
                "value_usd": round(primary_val_usd, 2),
                "source_status": "OK",
                "source_url": resp.url,
                "fetch_time": fetch_time,
            })

        logger.info(f"Fetched {len(rows)} records for Thailand {year_month} from Comtrade")

    except Exception as e:
        logger.error(f"Failed to fetch Comtrade data for {year_month}: {e}")
        # Return empty row marked as FAILED
        rows.append({
            "year_month": year_month,
            "hs_code": None,
            "hs_description": None,
            "country": None,
            "flow": None,
            "volume_tons": None,
            "value_usd": None,
            "source_status": "FAILED",
            "source_url": COMTRADE_API,
            "fetch_time": fetch_time,
        })

    return rows


def save_customs_csv(ticker: str, year_month: str, rows: list[dict], dry_run: bool = False) -> str:
    """Save customs data to CSV. Returns output path."""
    base_path = ticker_dir(ticker) / "references" / "leading-indices" / "thai_customs"
    base_path.mkdir(parents=True, exist_ok=True)

    file_path = base_path / f"{year_month}_CUSTOMS_thailand.csv"

    if not dry_run:
        with open(file_path, "w", newline="", encoding="utf-8") as f:
            writer = csv.DictWriter(
                f,
                fieldnames=["year_month", "hs_code", "hs_description", "country", "flow", "volume_tons", "value_usd", "source_status", "source_url", "fetch_time"],
            )
            writer.writeheader()
            writer.writerows(rows)

        logger.info(f"Wrote {len(rows)} rows to {file_path}")
        audit(ticker, f"fetch_thai_customs --apply", f"Downloaded {year_month}: {len(rows)} records", str(file_path))
    else:
        logger.info(f"[DRY RUN] Would write {len(rows)} rows to {file_path}")

    return str(file_path)


def get_target_months(lookback_months: int = 24) -> list[str]:
    """Generate list of months to fetch (most recent N months)."""
    months = []
    now = datetime.now()

    for i in range(lookback_months):
        # Go back i months
        m = now - timedelta(days=30 * i)
        months.append(m.strftime("%Y-%m"))

    return sorted(list(set(months)))


def run(ticker: str, dry_run: bool = False, months: list[str] = None):
    """Main fetch routine."""
    if not months:
        months = get_target_months(lookback_months=24)

    for ym in months:
        logger.info(f"Fetching {ticker} customs data for {ym}...")
        rows = fetch_comtrade_month(ym)

        if rows:
            path = save_customs_csv(ticker, ym, rows, dry_run=dry_run)
            print(f"✓ {ym}: {len(rows)} records → {path}" if not dry_run else f"[DRY] {ym}: {len(rows)} records")
        else:
            print(f"✗ {ym}: no data")


# ---------------------------------------------------------------------------
# HTECH leading series (owner 2026-12-01): HDD + HS 8207 exports, lake-first.
# Only HTECH uses these -> <TICKER>/references/leading/ (TYPE LEADING, Tier 3).
# MOC TRADEREPORT 8-digit (World + 5 partners) = primary; UN Comtrade 6-digit = fallback only.
# One CSV per HS code: <last month end>_LEADING_customs-hs<code>.csv. Existing file = skip (never overwrite).
# ---------------------------------------------------------------------------
import calendar
import re
import time

MOC_EXPORT_PAGE = "https://tradereport.moc.go.th/th/stat/reporthscodeexport01"
MOC_EXPORT_API = "https://tradereport.moc.go.th/stat/reporthscodeexport01/result"
MOC_YEARS_API = "https://tradereport.moc.go.th/lookup/years?lang=th"
TH_MONTHS = ["ม.ค.", "ก.พ.", "มี.ค.", "เม.ย.", "พ.ค.", "มิ.ย.", "ก.ค.", "ส.ค.", "ก.ย.", "ต.ค.", "พ.ย.", "ธ.ค."]
HTECH_HS8 = ["84717020", "82075000", "82077000", "82078000", "82079000"]
HTECH_HS6 = ["847170", "820750", "820770", "820780", "820790"]
HTECH_PARTNERS = {"0": "World", "842": "USA", "608": "Philippines", "704": "Vietnam", "702": "Singapore", "458": "Malaysia"}
TH_COUNTRY_TO_PARTNER = {"สหรัฐอเมริกา": "842", "ฟิลิปปินส์": "608", "เวียดนาม": "704", "สิงคโปร์": "702", "มาเลเซีย": "458"}
# TOG (owner 2026-12-01): spectacle lens exports. MOC 8-digit 90015000 (plastic) + 90014000 (glass); partners = TOG's
# own sales regions (USA/Canada, Europe incl. Poland, Australia/NZ, Asia/ME). Thai names as MOC returns them.
TOG_PARTNERS = {"0": "World", "842": "USA", "124": "Canada", "616": "Poland", "276": "Germany", "826": "United Kingdom",
                "251": "France", "380": "Italy", "528": "Netherlands", "36": "Australia", "554": "New Zealand",
                "458": "Malaysia", "702": "Singapore", "392": "Japan", "156": "China", "784": "UAE"}
TOG_TH_COUNTRY = {"สหรัฐอเมริกา": "842", "แคนาดา": "124", "โปแลนด์": "616", "เยอรมนี": "276", "สหราชอาณาจักร": "826",
                  "ฝรั่งเศส": "251", "อิตาลี": "380", "เนเธอร์แลนด์": "528", "ออสเตรเลีย": "36", "นิวซีแลนด์": "554",
                  "มาเลเซีย": "458", "สิงคโปร์": "702", "ญี่ปุ่น": "392", "จีน": "156", "สหรัฐอาหรับเอมิเรตส์": "784"}
SERIES = {
    "htech": {"hs8": HTECH_HS8, "hs6": HTECH_HS6, "partners": HTECH_PARTNERS, "th_country": TH_COUNTRY_TO_PARTNER},
    "tog": {"hs8": ["90015000", "90014000"], "hs6": ["900150", "900140"], "partners": TOG_PARTNERS, "th_country": TOG_TH_COUNTRY},
}
LEADING_COLS = ["month", "hs_code", "hs_level", "flow", "partner_code", "value_usd", "value_thb",
                "quantity", "qty_unit", "source", "source_url", "fetched_at"]
MOC_DELAY, COMTRADE_DELAY = 0.8, 1.5


def fetch_moc_hs8(codes=HTECH_HS8, now=None, th_country=None):
    """MOC 8-digit exports in baht. MOC has no USD option, so value_usd stays empty (never guessed)."""
    now = now or datetime.now().isoformat(timespec="seconds")
    th_country = th_country or TH_COUNTRY_TO_PARTNER
    sess = requests.Session()
    sess.headers["User-Agent"] = UA
    page = sess.get(MOC_EXPORT_PAGE, timeout=25)
    page.raise_for_status()
    tok = re.search(r'name="csrf-token" content="([^"]+)"', page.text)
    lm = re.search(r'latestmonth="(\d+)"', page.text)
    ly = re.search(r'latestyear="(\d+)"', page.text)
    if not (tok and lm and ly):
        raise ValueError("MOC page: csrf-token / latestmonth / latestyear not found")
    hdr = {"X-CSRF-TOKEN": tok.group(1), "X-Requested-With": "XMLHttpRequest", "Referer": MOC_EXPORT_PAGE}
    years = {str(y["id"]): str(y["name"]) for y in sess.get(MOC_YEARS_API, headers=hdr, timeout=25).json()}
    latest_m, latest_y = int(lm.group(1)), int(ly.group(1))
    rows, failed = [], []
    for code in codes:
        for m in range(1, 13):
            y = latest_y if m <= latest_m else latest_y - 1
            if str(y) not in years:
                continue
            body = {"year": {"id": str(y), "text": years[str(y)]}, "month": {"id": str(m), "text": TH_MONTHS[m - 1]},
                    "currency": {"id": "baht", "text": "บาท"}, "country": None, "hscodedigits": len(code),
                    "hscode": None, "sort": {"id": "value_desc", "text": "มูลค่า (จากมากไปน้อย)"},
                    "hscodes": [{"id": code, "name": code}], "Previousyear": {"id": "1", "text": "1 ปี"},
                    "hscodeversion": None, "lang": "th"}
            d = None
            for attempt in range(3):
                try:
                    r = sess.post(MOC_EXPORT_API, json=body, headers=hdr, timeout=30)
                    r.raise_for_status()
                    d = r.json()
                    break
                except Exception as e:
                    logger.warning(f"MOC {code} {y}-{m:02d} attempt {attempt + 1}: {e}")
                    time.sleep(3 * (2 ** attempt))
            time.sleep(MOC_DELAY)
            if d is None:
                failed.append(f"MOC {code} {y}-{m:02d}")
                continue
            um = re.search(r"\((\w+)\)", d.get("reportCondition", "").split("พิกัดกรมศุลกากร")[-1])
            unit = um.group(1) if um else ""
            for rec in d.get("records", []):
                if rec.get("RowType") == "S":
                    partner = "0"
                else:
                    partner = th_country.get(str(rec.get("CountryName") or "").strip())
                    if not partner:
                        continue
                for k in (0, 1):
                    yk = y - k
                    if (yk, m) > (latest_y, latest_m) or rec.get(f"ValueMonth{k}") is None:
                        continue
                    q = rec.get(f"QuantityMonth{k}")
                    rows.append({"month": f"{yk:04d}-{m:02d}", "hs_code": code, "hs_level": 8, "flow": "EXPORT",
                                 "partner_code": partner, "value_usd": None,
                                 "value_thb": float(rec[f"ValueMonth{k}"]),
                                 "quantity": float(q) if q is not None else None, "qty_unit": unit,
                                 "source": "MOC", "source_url": MOC_EXPORT_PAGE, "fetched_at": now})
    return _dedupe(rows), failed


def fetch_comtrade_hs6(months, codes=HTECH_HS6, now=None, partners=None):
    """UN Comtrade preview, 6-digit, one month per call. 429 / 5xx / timeout -> retry with backoff."""
    now = now or datetime.now().isoformat(timespec="seconds")
    partners = partners or HTECH_PARTNERS
    rows, failed = [], []
    for ym in months:
        params = {"reporterCode": REPORTER, "period": ym.replace("-", ""), "cmdCode": ",".join(codes),
                  "flowCode": "X", "partnerCode": ",".join(partners)}
        data, url, err = None, COMTRADE_API, None
        for attempt in range(4):
            try:
                r = requests.get(COMTRADE_API, params=params, headers=get_headers(), timeout=40)
                url = r.url
                if r.status_code == 429 or r.status_code >= 500:
                    err = f"HTTP {r.status_code}"
                    ra = r.headers.get("Retry-After", "")
                    wait = int(ra) if ra.isdigit() else 5 * (2 ** attempt)
                    logger.warning(f"Comtrade {ym}: {err}, retry in {wait}s")
                    time.sleep(wait)
                    continue
                r.raise_for_status()
                data = r.json().get("data") or []
                break
            except Exception as e:
                err = str(e)[:120]
                logger.warning(f"Comtrade {ym} attempt {attempt + 1}: {err}")
                time.sleep(5 * (2 ** attempt))
        time.sleep(COMTRADE_DELAY)
        if data is None:
            failed.append(f"Comtrade {ym}: {err}")
            continue
        for rec in data:
            if rec.get("motCode") not in (0, None) or rec.get("customsCode") not in ("C00", None):
                continue
            if rec.get("partner2Code") not in (0, None):
                continue
            partner, hs = str(rec.get("partnerCode") or ""), str(rec.get("cmdCode") or "")
            if partner not in partners or hs not in codes or rec.get("primaryValue") is None:
                continue
            rows.append({"month": ym, "hs_code": hs, "hs_level": 6, "flow": "EXPORT", "partner_code": partner,
                         "value_usd": float(rec["primaryValue"]), "value_thb": None,
                         "quantity": rec.get("qty"), "qty_unit": str(rec.get("qtyUnitAbbr") or ""),
                         "source": "COMTRADE", "source_url": url, "fetched_at": now})
    return _dedupe(rows), failed


def _dedupe(rows):
    seen = {}
    for r in rows:
        seen[(r["month"], r["hs_code"], r["flow"], r["partner_code"])] = r
    return sorted(seen.values(), key=lambda r: (r["hs_code"], r["month"], r["partner_code"]))


def write_leading_csvs(ticker, rows, dry_run=False):
    """One CSV per HS code, name from make_name (TYPE LEADING, date = last month end). Never overwrites."""
    out_dir = ticker_dir(ticker) / naming.folder_for("LEADING")
    written, skipped, by_hs = [], [], {}
    for r in rows:
        by_hs.setdefault(r["hs_code"], []).append(r)
    for hs, rs in sorted(by_hs.items()):
        last = max(r["month"] for r in rs)
        y, m = int(last[:4]), int(last[5:7])
        d = f"{last}-{calendar.monthrange(y, m)[1]:02d}"
        path = out_dir / naming.make_name(d, "LEADING", slug=f"customs-hs{hs}", ext="csv")
        if path.exists():
            skipped.append(path)
            continue
        if not dry_run:
            out_dir.mkdir(parents=True, exist_ok=True)
            with open(path, "x", newline="", encoding="utf-8") as f:   # 'x' = never overwrite
                w = csv.DictWriter(f, fieldnames=LEADING_COLS)
                w.writeheader()
                w.writerows(rs)
        written.append(path)
    return written, skipped


def comtrade_months(n=24):
    """Last n complete months before the current one, oldest first."""
    now = datetime.now()
    y, m, out = now.year, now.month, []
    for _ in range(n):
        m -= 1
        if m == 0:
            y, m = y - 1, 12
        out.append(f"{y:04d}-{m:02d}")
    return sorted(out)


def run_htech(ticker="HTECH", dry_run=False, comtrade=True, months=None, series="htech"):
    cfg = SERIES[series]
    now = datetime.now().isoformat(timespec="seconds")
    failed = []
    try:
        moc_rows, f1 = fetch_moc_hs8(cfg["hs8"], now=now, th_country=cfg["th_country"])
        failed += f1
    except Exception as e:
        moc_rows = []
        failed.append(f"MOC session: {e}")
    ct_rows = []
    if comtrade:
        ct_rows, f2 = fetch_comtrade_hs6(months or comtrade_months(), cfg["hs6"], now=now, partners=cfg["partners"])
        failed += f2
    rows = moc_rows + ct_rows
    written, skipped = write_leading_csvs(ticker, rows, dry_run=dry_run)
    status = "SUCCESS" if rows and not failed else ("PARTIAL" if rows else "FAILED")
    if not dry_run:
        audit(ticker, f"fetch_thai_customs --series {series}: MOC {len(moc_rows)} rows, Comtrade {len(ct_rows)} rows; "
                      f"wrote {[p.name for p in written]}; skipped(existing) {[p.name for p in skipped]}; "
                      f"failed {failed}", files=len(written), status=status)
    pref = "[DRY] " if dry_run else ""
    print(f"{pref}MOC 8-digit rows: {len(moc_rows)} | Comtrade 6-digit rows: {len(ct_rows)}")
    for p in written:
        print(f"{pref}write {p}")
    for p in skipped:
        print(f"skip (exists) {p}")
    for f in failed:
        print(f"FAILED {f}")
    return rows, written, skipped, failed


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Fetch Thailand customs data from UN Comtrade API")
    parser.add_argument("ticker", help="Stock ticker (e.g., UTP)")
    parser.add_argument("--dry-run", action="store_true", help="Preview without writing")
    parser.add_argument("--apply", action="store_true", help="Fetch and write data")
    parser.add_argument("--months", nargs="+", help="Specific months (YYYY-MM format)")
    parser.add_argument("--series", choices=["paper", "htech", "tog"], default="paper",
                        help="htech = HDD + HS 8207; tog = spectacle lenses 9001.50/9001.40 -> <TICKER>/references/leading/")
    parser.add_argument("--no-comtrade", action="store_true", help="htech: MOC only (skip Comtrade fallback)")

    args = parser.parse_args()

    logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")

    if not args.apply and not args.dry_run:
        args.dry_run = True  # Default to dry-run

    if args.series in SERIES:
        run_htech(args.ticker, dry_run=args.dry_run or not args.apply, comtrade=not args.no_comtrade,
                  months=args.months, series=args.series)
    else:
        run(args.ticker, dry_run=args.dry_run or not args.apply, months=args.months)
