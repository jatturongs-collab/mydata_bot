#!/usr/bin/env python3
"""fetch_mpi.py - Manufacturing Production Index (MPI) data for paper industry into the data lake.

Thailand OIE i-Index portal: https://i.index.oie.go.th/
ISIC codes: 1701 (Pulp & Paper), 1702 (Corrugated & Paper Products)

Destination: D:/data_lake/TH/<TICKER>/references/leading-indices/mpi/

NOTE: The OIE i-Index portal uses JavaScript and interactive sessions. Direct API access is not available.
Options:
1. Manual: Export from https://i.index.oie.go.th/ as CSV/Excel and place in leading-indices/mpi/
2. Dashboard integration: This script can read from the dashboard's cached data at D:/data_lake/etc/sectors/Paper-packaging/moc/
3. Future: Monitor for public API or data feed from Thai statistics bureau

Current behavior: This script attempts to fetch, but if OIE portal is not accessible, it marks data as FAILED
and advises manual upload.

    python -X utf8 fetch_mpi.py UTP --dry-run          # Check status
    python -X utf8 fetch_mpi.py UTP --apply            # Attempt fetch (likely fails without manual data)
    python -X utf8 fetch_mpi.py UTP --manual <csv>     # Import manual export from OIE portal
"""

import argparse
import csv
import json
import logging
import sys
from datetime import datetime
from pathlib import Path

import requests
from bs4 import BeautifulSoup

sys.path.insert(0, str(Path(__file__).resolve().parent))

import common
from common import LAKE, ticker_dir, audit

UA = "mydata_bot/1.0 (personal investment research; polite, rate-limited)"
OIE_URL = "https://i.index.oie.go.th/"
ISIC_CODES = {
    "1701": "Pulp & Paper Manufacturing",
    "1702": "Corrugated & Paper Product Manufacturing",
}

logger = logging.getLogger(__name__)


def get_headers() -> dict:
    """Return honest User-Agent headers."""
    return {"User-Agent": UA, "Accept": "text/html,application/json"}


def attempt_oie_fetch(year_month: str) -> list[dict]:
    """
    Attempt to fetch OIE i-Index data from the portal.
    The portal likely uses JavaScript, so this will usually return FAILED status.
    Returns list of dicts: year_month, isic_code, description, mpi_index, production_tons, etc.
    """
    rows = []
    fetch_time = datetime.now().isoformat(timespec="seconds")

    try:
        resp = requests.get(OIE_URL, headers=get_headers(), timeout=10)
        resp.raise_for_status()

        soup = BeautifulSoup(resp.text, "lxml")
        text = soup.get_text(" ", strip=True)

        # Check if ISIC codes are in the response (indicates static data, not JS-rendered)
        if "1701" not in text and "1702" not in text:
            raise ValueError("OIE i-Index portal requires interactive session or manual export")

        # If we got here, parse the data (placeholder - actual parsing depends on portal HTML structure)
        logger.info(f"OIE portal data detected for {year_month}")

        for isic, desc in ISIC_CODES.items():
            rows.append({
                "year_month": year_month,
                "isic_code": isic,
                "description": desc,
                "mpi_index": None,  # Would be parsed from portal
                "production_tons": None,
                "domestic_sales_tons": None,
                "capacity_utilization_pct": None,
                "source_status": "MANUAL_REQUIRED",
                "source_url": OIE_URL,
                "fetch_time": fetch_time,
            })

    except Exception as e:
        logger.warning(f"OIE portal fetch failed (expected - portal uses JavaScript): {e}")
        logger.info("Please manually export from https://i.index.oie.go.th/ and use --manual option")

        for isic, desc in ISIC_CODES.items():
            rows.append({
                "year_month": year_month,
                "isic_code": isic,
                "description": desc,
                "mpi_index": None,
                "production_tons": None,
                "domestic_sales_tons": None,
                "capacity_utilization_pct": None,
                "source_status": "FAILED_MANUAL_REQUIRED",
                "source_url": OIE_URL,
                "fetch_time": fetch_time,
            })

    return rows


def save_mpi_csv(ticker: str, year_month: str, rows: list[dict], dry_run: bool = False) -> str:
    """Save MPI data to CSV. Returns output path."""
    base_path = ticker_dir(ticker) / "references" / "leading-indices" / "mpi"
    base_path.mkdir(parents=True, exist_ok=True)

    file_path = base_path / f"{year_month}_MPI_ISIC_1701-1702.csv"

    if not dry_run:
        with open(file_path, "w", newline="", encoding="utf-8") as f:
            writer = csv.DictWriter(
                f,
                fieldnames=["year_month", "isic_code", "description", "mpi_index", "production_tons",
                           "domestic_sales_tons", "capacity_utilization_pct", "source_status", "source_url", "fetch_time"],
            )
            writer.writeheader()
            writer.writerows(rows)

        logger.info(f"Wrote {len(rows)} rows to {file_path}")
        audit(ticker, f"fetch_mpi --apply", f"Processed {year_month}: {len(rows)} ISIC records", str(file_path))
    else:
        logger.info(f"[DRY RUN] Would write {len(rows)} rows to {file_path}")

    return str(file_path)


def import_manual_csv(ticker: str, csv_path: str):
    """Import manually exported OIE data from CSV."""
    if not Path(csv_path).exists():
        logger.error(f"File not found: {csv_path}")
        return

    base_path = ticker_dir(ticker) / "references" / "leading-indices" / "mpi"
    base_path.mkdir(parents=True, exist_ok=True)

    # Copy and rename to standard format
    with open(csv_path, "r", encoding="utf-8") as f:
        reader = csv.DictReader(f)
        rows = list(reader)

    # Try to infer year_month from data or use current month
    year_month = datetime.now().strftime("%Y-%m")
    if rows and "year_month" in rows[0]:
        year_month = rows[0]["year_month"]

    output_path = save_mpi_csv(ticker, year_month, rows, dry_run=False)
    print(f"✓ Imported {len(rows)} records from {csv_path} → {output_path}")
    logger.info(f"Manually imported OIE data for {ticker} {year_month}")


def run(ticker: str, dry_run: bool = False, manual_csv: str = None):
    """Main routine."""
    if manual_csv:
        import_manual_csv(ticker, manual_csv)
        return

    year_month = datetime.now().strftime("%Y-%m")
    logger.info(f"Attempting to fetch {ticker} MPI data for {year_month}...")

    rows = attempt_oie_fetch(year_month)

    if rows:
        path = save_mpi_csv(ticker, year_month, rows, dry_run=dry_run)
        status_msg = "MANUAL_REQUIRED" if any(r.get("source_status") == "FAILED_MANUAL_REQUIRED" for r in rows) else "OK"
        print(f"{'[DRY RUN] ' if dry_run else ''}{'⚠ ' if 'FAILED' in status_msg else '✓ '}{year_month}: {len(rows)} records [{status_msg}] → {path}")

        if "FAILED" in status_msg:
            print(f"\n⚠ OIE portal requires manual export. Options:")
            print(f"  1. Visit https://i.index.oie.go.th/ and export ISIC 1701, 1702 data")
            print(f"  2. Run: python -X utf8 fetch_mpi.py {ticker} --manual <path_to_export.csv>")
    else:
        print(f"✗ No data for {year_month}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Fetch/import Manufacturing Production Index (MPI) data")
    parser.add_argument("ticker", help="Stock ticker (e.g., UTP)")
    parser.add_argument("--dry-run", action="store_true", help="Preview without writing")
    parser.add_argument("--apply", action="store_true", help="Fetch and write data")
    parser.add_argument("--manual", metavar="CSV", help="Import manual export from OIE portal")

    args = parser.parse_args()

    logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")

    if not args.apply and not args.dry_run and not args.manual:
        args.dry_run = True  # Default to dry-run

    run(args.ticker, dry_run=args.dry_run or not args.apply, manual_csv=args.manual)
