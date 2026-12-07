"""United States (California ISO): monthly load-weighted day-ahead wholesale prices.

Source: CAISO OASIS API, http://oasis.caiso.com (no account needed).
Terms: materials "may be used by you provided that you keep intact all copyright, trademark and other
proprietary notices and that you credit the California ISO" (caiso.com/privacy-terms-of-use).
  - Day-ahead LMP, USD/MWh, hourly, at the four default load aggregation points (DLAPs): PRC_LMP, DAM
  - Actual hourly integrated load, MW, for the matching transmission access charge (TAC) areas: SLD_FCST, ACTUAL
Loads in each DLAP pay that DLAP's price, so weighting each DLAP price by its TAC area's load gives the
average price paid for the energy consumed, as in Ember's method.
Timestamps come in UTC and are converted to Pacific Standard Time (UTC-8) all year, so there are no
repeated or missing hours at daylight-saving changes.

Usage: python -m pipelines.caiso --start 2023-10 --end 2026-11
"""
import argparse
import io
import re
import time
import zipfile
from pathlib import Path

import pandas as pd
import requests

from pipelines import common

API = "https://oasis.caiso.com/oasisapi/SingleZip"
# OASIS keeps only about 39 months of prices, so a trimmed copy of every month is kept in git:
# months that have dropped out of OASIS can still be rebuilt.
ARCHIVE_DIR = Path(__file__).resolve().parent.parent / "data" / "archive" / "caiso"
FIRST_MONTH = "2023-10"  # first full month still on OASIS when this pipeline was built (Dec 2026)
# DLAP price node -> TAC area whose load pays it
REGIONS = {"DLAP_PGAE-APND": "PGE-TAC", "DLAP_SCE-APND": "SCE-TAC", "DLAP_SDGE-APND": "SDGE-TAC", "DLAP_VEA-APND": "VEA-TAC"}
NAMES = {"DLAP_PGAE-APND": "PG&E", "DLAP_SCE-APND": "SCE", "DLAP_SDGE-APND": "SDG&E", "DLAP_VEA-APND": "VEA"}
PST = pd.Timedelta(hours=8)
# Day-ahead bids are capped at 1,000 USD/MWh (2,000 under FERC Order 831) with a -150 bid floor; congestion
# can push LMPs past both, so these are sanity bounds rather than market rules.
PRICE_MIN, PRICE_MAX = -2000, 5000
QUERIES = {
    "prices": {"queryname": "PRC_LMP", "market_run_id": "DAM", "node": ",".join(REGIONS)},
    "load": {"queryname": "SLD_FCST", "market_run_id": "ACTUAL"},
}
KEEP = {"prices": ["NODE", "LMP_TYPE", "INTERVALENDTIME_GMT", "MW"],
        "load": ["TAC_AREA_NAME", "INTERVALENDTIME_GMT", "MW"]}


def fetch_chunk(params: dict, label: str) -> bytes:
    """One OASIS request. Errors, including rate limits, come back as an XML file inside the zip."""
    for attempt in range(5):
        r = requests.get(API, params=params, headers={"User-Agent": "Mozilla/5.0"}, timeout=180)
        r.raise_for_status()
        z = zipfile.ZipFile(io.BytesIO(r.content))
        name = z.namelist()[0]
        time.sleep(6)  # OASIS rejects requests made less than ~5 seconds apart
        if name.endswith(".csv"):
            return z.read(name)
        xml = z.read(name).decode("utf-8", "replace")
        code = re.search(r"<m:ERR_CODE>(\d+)", xml)
        desc = re.search(r"<m:ERR_DESC>([^<]*)", xml)
        message = f"{label}: OASIS error {code and code[1]}: {desc and desc[1]}"
        if not (desc and "exceeded" in desc[1].lower() or code and code[1] == "1015"):
            raise RuntimeError(message)  # a bad request will not fix itself on retry
        print(message + ", retrying")
        time.sleep(30 * (attempt + 1))
    raise RuntimeError(f"{label}: OASIS kept rate-limiting")


def fetch_month(month: pd.Period, kind: str) -> pd.DataFrame:
    """One month of one query, archived as CSV. OASIS refuses 31-day requests, so each month is two halves."""
    path = ARCHIVE_DIR / f"{kind}_{month}.csv"
    if not path.exists():
        start = month.start_time + PST  # midnight PST in UTC
        bounds = [start, start + pd.Timedelta(days=16), start + pd.DateOffset(months=1)]
        parts = []
        for a, b in zip(bounds, bounds[1:]):
            params = {**QUERIES[kind], "version": 1, "resultformat": 6,
                      "startdatetime": f"{a:%Y%m%dT%H:%M}-0000", "enddatetime": f"{b:%Y%m%dT%H:%M}-0000"}
            parts.append(pd.read_csv(io.BytesIO(fetch_chunk(params, f"{kind} {month}"))))
        df = pd.concat(parts, ignore_index=True)[KEEP[kind]]
        df = df[(df["LMP_TYPE"] == "LMP") if kind == "prices" else df["TAC_AREA_NAME"].isin(REGIONS.values())]
        ARCHIVE_DIR.mkdir(parents=True, exist_ok=True)
        df.to_csv(path, index=False)
    return pd.read_csv(path)


def to_rows(prices: pd.DataFrame, load: pd.DataFrame) -> pd.DataFrame:
    """Join DLAP prices with TAC-area load on the hour; interval_end in PST."""
    p = prices[prices["LMP_TYPE"] == "LMP"].rename(columns={"MW": "price"})
    p = p.assign(tac=p["NODE"].map(REGIONS), region=p["NODE"].map(NAMES))
    lo = load[load["TAC_AREA_NAME"].isin(REGIONS.values())].rename(columns={"TAC_AREA_NAME": "tac", "MW": "demand"})
    df = p[["region", "tac", "INTERVALENDTIME_GMT", "price"]].merge(
        lo[["tac", "INTERVALENDTIME_GMT", "demand"]], on=["tac", "INTERVALENDTIME_GMT"], how="left", validate="one_to_one")
    df["interval_end"] = pd.to_datetime(df["INTERVALENDTIME_GMT"], utc=True).dt.tz_localize(None) - PST
    return df[["region", "interval_end", "price", "demand"]]


def run(start: str, end: str) -> None:
    months = pd.period_range(start, end, freq="M")
    df = pd.concat((to_rows(fetch_month(m, "prices"), fetch_month(m, "load")) for m in months), ignore_index=True)

    # Missing load hours become NaN after the join; fill_gaps only fills missing rows, so drop them first.
    df = df.dropna(subset=["price", "demand"])
    df, gaps = common.fill_gaps(df, "1h")
    # VEA (southern Nevada, ~60 MW) reports negative load when local solar exceeds consumption.
    # As with South Australia in the NEM, no grid consumption means zero weight; the hours are logged.
    negative = df["demand"] < 0
    clipped = (df[negative].assign(month=common.assign_month(df.loc[negative, "interval_end"]).astype(str))
               .groupby(["region", "month"]).size().rename("zero_weight_intervals").reset_index())
    df["demand"] = df["demand"].clip(lower=0)
    common.validate(df, gaps, PRICE_MIN, PRICE_MAX)

    by_region = common.load_weighted_monthly(df, by=["region"])
    national = common.load_weighted_monthly(df, by=[])
    regional_out = by_region.assign(
        Date=by_region["month"].dt.to_timestamp().dt.strftime("%Y-%m-%d"),
        **{"Price (USD/MWhe)": by_region["price"].round(2)},
    ).rename(columns={"region": "Region"})[["Region", "Date", "Price (USD/MWhe)"]]

    print(common.write(common.to_ember_format(national, "United States (CAISO)", "USA", "USD"), "usa_caiso_wholesale_monthly.csv"))
    print(common.write(regional_out, "usa_caiso_wholesale_monthly_by_region.csv"))
    print(common.write(gaps.astype({"month": str}), "usa_caiso_validation_filled_intervals.csv"))
    print(common.write(clipped, "usa_caiso_validation_negative_demand.csv"))


if __name__ == "__main__":
    last_full = (pd.Timestamp.now(tz="America/Los_Angeles").tz_localize(None).to_period("M") - 1).strftime("%Y-%m")
    p = argparse.ArgumentParser()
    p.add_argument("--start", default=FIRST_MONTH)
    p.add_argument("--end", default=last_full)
    a = p.parse_args()
    run(a.start, a.end)
