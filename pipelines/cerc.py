"""India (IEX day-ahead market, via CERC): monthly volume-weighted wholesale prices.

Source: CERC Market Monitoring Cell monthly reports on the short-term electricity market (Excel).
    http://www.cercind.gov.in/report_MM-2026.html
From each report we read two day-wise tables:
  - "PRICE OF DAY AHEAD TRANSACTIONS OF ELECTRICITY (DAY-WISE)": IEX weighted average price, INR/kWh
  - "VOLUME OF SHORT-TERM TRANSACTIONS OF ELECTRICITY IN INDIA (DAY-WISE)": IEX day-ahead volume, MU
IEX's own interval data is not used: its terms limit reuse to personal, non-commercial purposes.
Excel reports start in January 2023; earlier months are PDF only.

Tables are found by their titles, not by sheet name, because table numbers change between reports.

Usage: python -m pipelines.cerc --start 2023-01
"""
import argparse
import re
from datetime import datetime
import time
from pathlib import Path
from urllib.parse import quote

import pandas as pd
import requests
from urllib3.util import Retry

from pipelines import common

BASE = "http://www.cercind.gov.in/"
RAW_DIR = Path(__file__).resolve().parent.parent / "data" / "raw" / "cerc"
FIRST_XLSX_YEAR = 2023
# Titles vary between reports; these match every variant from 2023 on. "PRICE OF DAY AHEAD" does not
# match the green or high-price day-ahead tables ("PRICE OF GREEN DAY AHEAD", "PRICE OF HIGH PRICE ...").
PRICE_TITLE = re.compile(r"PRICE OF DAY AHEAD TRANSACTIONS.*\(DAY-WISE\)")
VOLUME_TITLE = re.compile(r"VOLUME OF (SHORT-TERM )?TRANSACTIONS.*\(DAY-WISE\)")
# The IEX day-ahead price cap has been 10 INR/kWh since April 2022.
PRICE_MIN, PRICE_MAX = 0, 10 * 1000  # INR/MWh
HEADERS = {"User-Agent": "Mozilla/5.0"}

# CERC's server drops connections now and then; retry with backoff instead of failing the run.
SESSION = requests.Session()
SESSION.mount("http://", requests.adapters.HTTPAdapter(max_retries=Retry(total=5, backoff_factor=2)))


def report_links(year: int) -> list[str]:
    r = SESSION.get(f"{BASE}report_MM-{year}.html", headers=HEADERS, timeout=60)
    r.raise_for_status()
    return re.findall(r"href=['\"]([^'\"]+\.xlsx)['\"]", r.text, flags=re.I)


def download(start_year: int) -> list[Path]:
    RAW_DIR.mkdir(parents=True, exist_ok=True)
    paths = []
    for year in range(start_year, pd.Timestamp.now().year + 1):
        for link in report_links(year):
            path = RAW_DIR / Path(link).name
            if not path.exists():  # published reports are final
                r = SESSION.get(BASE + quote(link), headers=HEADERS, timeout=120)
                r.raise_for_status()
                path.write_bytes(r.content)
                time.sleep(1)
            paths.append(path)
    return paths


def find_tables(sheets: dict[str, pd.DataFrame], title: re.Pattern) -> list[tuple[pd.DataFrame, int]]:
    """Every (sheet, title row) whose title matches. Titles sit in the first cell of row 0 or 1."""
    found = []
    for df in sheets.values():
        for row in range(min(2, len(df))):
            if title.search(" ".join(str(df.iat[row, 0]).upper().split())):
                found.append((df, row))
    return found


def header_col(df: pd.DataFrame, row: int, test) -> int:
    cols = [c for c in range(df.shape[1]) if test(" ".join(str(df.iat[row, c]).upper().split()))]
    assert cols, f"header not found in row {row}"
    return cols[0]


def daily_rows(df: pd.DataFrame, title_row: int, col: int) -> pd.DataFrame:
    """Rows below the title whose first cell is a date, with the value in column `col`."""
    body = df.iloc[title_row + 1:]
    # Only real Excel dates count; text dates would be dropped and then caught by the full-month check.
    body = body[body.iloc[:, 0].map(lambda x: isinstance(x, datetime))]
    return pd.DataFrame({"date": pd.to_datetime(body.iloc[:, 0]).values, "value": pd.to_numeric(body.iloc[:, col]).values})


def price_table(df: pd.DataFrame, t: int) -> pd.DataFrame:
    # Row t+1 names the exchange ("Day ahead market of IEX"), row t+2 the measure.
    iex = header_col(df, t + 1, lambda s: "IEX" in s)
    # "Weighted Average Price*" in most reports, "WA Price*" in Sep 2023.
    wap = header_col(df.iloc[:, iex:], t + 2, lambda s: s.startswith(("WEIGHTED", "WA PRICE"))) + iex
    return daily_rows(df, t, wap)


def volume_table(df: pd.DataFrame, t: int) -> pd.DataFrame:
    # Row t+1 names the market, row t+2 the exchange; the bilateral column is missing in some years.
    dam = header_col(df, t + 1, lambda s: s.startswith("DAY AHEAD MARKET"))
    iex = header_col(df.iloc[:, dam:], t + 2, lambda s: s == "IEX") + dam
    return daily_rows(df, t, iex)


def parse(path: Path) -> pd.DataFrame:
    """One report -> daily IEX day-ahead price (INR/MWh) and volume (MU).

    Some reports carry leftover sheets from older months (the Nov 2025 file has April 2023 tables),
    so the volume table is the one whose dates match the price table's, not the first title match.
    """
    sheets = pd.read_excel(path, sheet_name=None, header=None)
    prices = [price_table(*m) for m in find_tables(sheets, PRICE_TITLE)]
    assert len(prices) == 1, f"{path.name}: expected one day-ahead price table, found {len(prices)}"
    p = prices[0]
    assert len(p) >= 28 and p["date"].dt.to_period("M").nunique() == 1, f"{path.name}: price table is not one full month"

    volumes = [v for v in (volume_table(*m) for m in find_tables(sheets, VOLUME_TITLE))
               if set(v["date"]) == set(p["date"])]
    assert len(volumes) == 1, f"{path.name}: expected one volume table matching the price dates, found {len(volumes)}"
    df = p.merge(volumes[0], on="date", suffixes=("_price", "_volume"), validate="one_to_one")
    return pd.DataFrame({
        "region": "India",
        "interval_end": df["date"] + pd.Timedelta(days=1),  # a delivery day ends at midnight
        "price": df["value_price"] * 1000,  # INR/kWh -> INR/MWh
        "demand": df["value_volume"],
    })


def run(start: str, end: str | None) -> None:
    start_m = pd.Period(start, "M")
    assert start_m.year >= FIRST_XLSX_YEAR, f"Excel reports start in {FIRST_XLSX_YEAR}"
    df = pd.concat((parse(p) for p in download(start_m.year)), ignore_index=True)
    month = common.assign_month(df["interval_end"])
    df = df[(month >= start_m) & (month <= (pd.Period(end, "M") if end else month.max()))]

    df, gaps = common.fill_gaps(df, "1D")
    common.validate(df, gaps, PRICE_MIN, PRICE_MAX, max_filled_share=0)  # every day must be reported

    monthly = common.load_weighted_monthly(df, by=[])
    print(common.write(common.to_ember_format(monthly, "India", "IND", "INR"), "india_wholesale_monthly.csv"))


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--start", default=f"{FIRST_XLSX_YEAR}-01")
    p.add_argument("--end", default=None, help="last month to include; default: latest CERC report")
    a = p.parse_args()
    run(a.start, a.end)
