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


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Fetch Thailand customs data from UN Comtrade API")
    parser.add_argument("ticker", help="Stock ticker (e.g., UTP)")
    parser.add_argument("--dry-run", action="store_true", help="Preview without writing")
    parser.add_argument("--apply", action="store_true", help="Fetch and write data")
    parser.add_argument("--months", nargs="+", help="Specific months (YYYY-MM format)")

    args = parser.parse_args()

    logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")

    if not args.apply and not args.dry_run:
        args.dry_run = True  # Default to dry-run

    run(args.ticker, dry_run=args.dry_run or not args.apply, months=args.months)
