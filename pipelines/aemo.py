"""Australia (National Electricity Market): monthly load-weighted wholesale prices.

Source: AEMO aggregated price and demand data, one CSV per region per month.
    https://www.aemo.com.au/energy-systems/electricity/national-electricity-market-nem/data-nem/aggregated-data
RRP is the regional reference (spot) price in AUD/MWh. TOTALDEMAND is in MW.
SETTLEMENTDATE marks the END of each interval, in NEM time (AEST, UTC+10, no daylight saving).

Usage: python -m pipelines.aemo --start 2019-01 --end 2026-11
"""
import argparse
import time
from pathlib import Path

import pandas as pd
import requests

from pipelines import common

REGIONS = ["NSW1", "QLD1", "VIC1", "SA1", "TAS1"]
URL = "https://aemo.com.au/aemo/data/nem/priceanddemand/PRICE_AND_DEMAND_{ym}_{region}.csv"
RAW_DIR = Path(__file__).resolve().parent.parent / "data" / "raw" / "aemo"

# Five-minute settlement started on 1 Oct 2021; before that the NEM settled every 30 minutes.
FIVE_MIN_START = pd.Timestamp("2021-10-01 00:05")
# Market price floor is -1,000 AUD/MWh; the cap is indexed yearly and has stayed below 25,000.
PRICE_MIN, PRICE_MAX = -1000, 25000
# Fail the run if more than this share of a region-month had to be interpolated.
MAX_FILLED_SHARE = 0.01


def download(months: pd.PeriodIndex) -> list[Path]:
    RAW_DIR.mkdir(parents=True, exist_ok=True)
    paths = []
    for m in months:
        for region in REGIONS:
            ym = m.strftime("%Y%m")
            path = RAW_DIR / f"PRICE_AND_DEMAND_{ym}_{region}.csv"
            if not path.exists():  # past months are final, so a cached file never goes stale
                # AEMO returns 403 to clients without a browser-like User-Agent.
                r = requests.get(URL.format(ym=ym, region=region), headers={"User-Agent": "Mozilla/5.0"}, timeout=60)
                r.raise_for_status()
                path.write_bytes(r.content)
                time.sleep(0.5)
            paths.append(path)
    return paths


def load(paths: list[Path]) -> pd.DataFrame:
    df = pd.concat((pd.read_csv(p) for p in paths), ignore_index=True)
    df = df.rename(columns={"REGION": "region", "RRP": "price", "TOTALDEMAND": "demand"})
    df["interval_end"] = pd.to_datetime(df["SETTLEMENTDATE"], format="%Y/%m/%d %H:%M:%S")
    return df[["region", "interval_end", "price", "demand"]]


def run(start: str, end: str) -> None:
    months = pd.period_range(start, end, freq="M")
    df = load(download(months))

    # Interpolate within each settlement era separately so 30-minute data is never put on a 5-minute grid.
    old, new = df[df["interval_end"] < FIVE_MIN_START], df[df["interval_end"] >= FIVE_MIN_START]
    parts = [common.fill_gaps(d, f) for d, f in ((old, "30min"), (new, "5min")) if not d.empty]
    df = pd.concat([p[0] for p in parts], ignore_index=True)
    gaps = pd.concat([p[1] for p in parts], ignore_index=True)

    # Rooftop solar pushes South Australia's operational demand below zero at midday (first seen Nov 2021).
    # No grid demand means no consumption to weight by, so those intervals get zero weight.
    negative = df["demand"] < 0
    clipped = (df[negative].assign(month=common.assign_month(df.loc[negative, "interval_end"]).astype(str))
               .groupby(["region", "month"]).size().rename("zero_weight_intervals").reset_index())
    df["demand"] = df["demand"].clip(lower=0)
    common.validate(df, gaps, PRICE_MIN, PRICE_MAX, MAX_FILLED_SHARE)

    by_region = common.load_weighted_monthly(df, by=["region"])
    national = common.load_weighted_monthly(df, by=[])

    regional_out = by_region.assign(
        Date=by_region["month"].dt.to_timestamp().dt.strftime("%Y-%m-%d"),
        **{"Price (AUD/MWhe)": by_region["price"].round(2)},
    ).rename(columns={"region": "Region"})[["Region", "Date", "Price (AUD/MWhe)"]]

    print(common.write(common.to_ember_format(national, "Australia (NEM)", "AUS", "AUD"), "australia_wholesale_monthly.csv"))
    print(common.write(regional_out, "australia_wholesale_monthly_by_region.csv"))
    print(common.write(gaps.astype({"month": str}), "australia_validation_filled_intervals.csv"))
    print(common.write(clipped, "australia_validation_negative_demand.csv"))


if __name__ == "__main__":
    last_full = (pd.Timestamp.now(tz="Australia/Brisbane").tz_localize(None).to_period("M") - 1).strftime("%Y-%m")
    p = argparse.ArgumentParser()
    p.add_argument("--start", default="2019-01")
    p.add_argument("--end", default=last_full)
    a = p.parse_args()
    run(a.start, a.end)
