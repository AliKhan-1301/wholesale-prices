"""Japan (JEPX day-ahead market): monthly volume-weighted wholesale prices.

Source: JEPX spot market summary, one CSV per Japanese fiscal year (April to March).
    https://www.jepx.jp/en/electricpower/market-data/spot/
Copyright JEPX; reuse is permitted with the source credited (https://www.jepx.jp/disclaimer/).
Each row is one 30-minute delivery slot. Time code 1 is 00:00-00:30 JST (UTC+9, no daylight saving).
Prices are in JPY/kWh; contracted volume (約定総量) is in kWh.

JEPX does not publish demand, so prices are weighted by contracted volume instead of load.
See METHODOLOGY.md.

Usage: python -m pipelines.jepx --start 2019-01 --end 2026-11
"""
import argparse
import time
from pathlib import Path

import pandas as pd
import requests

from pipelines import common

URL = "https://www.jepx.jp/js/csv_read.php?dir=spot_summary&file=spot_summary_{fy}.csv"
RAW_DIR = Path(__file__).resolve().parent.parent / "data" / "raw" / "jepx"

AREAS = {
    "システムプライス(円/kWh)": "System",
    "エリアプライス北海道(円/kWh)": "Hokkaido",
    "エリアプライス東北(円/kWh)": "Tohoku",
    "エリアプライス東京(円/kWh)": "Tokyo",
    "エリアプライス中部(円/kWh)": "Chubu",
    "エリアプライス北陸(円/kWh)": "Hokuriku",
    "エリアプライス関西(円/kWh)": "Kansai",
    "エリアプライス中国(円/kWh)": "Chugoku",
    "エリアプライス四国(円/kWh)": "Shikoku",
    "エリアプライス九州(円/kWh)": "Kyushu",
}
VOLUME = "約定総量(kWh)"
# JEPX prices cannot go negative (floor 0.01 JPY/kWh). The record is about 250 JPY/kWh (Jan 2021);
# the upper bound is a sanity check, not a market rule.
PRICE_MIN, PRICE_MAX = 0, 1000 * 1000  # JPY/MWh


def fiscal_year(m: pd.Period) -> int:
    return m.year if m.month >= 4 else m.year - 1


def download(months: pd.PeriodIndex) -> list[Path]:
    RAW_DIR.mkdir(parents=True, exist_ok=True)
    current_fy = fiscal_year(pd.Timestamp.now(tz="Asia/Tokyo").tz_localize(None).to_period("M"))
    paths = []
    for fy in sorted({fiscal_year(m) for m in months}):
        path = RAW_DIR / f"spot_summary_{fy}.csv"
        # The current fiscal year's file grows every day, so only closed years are cached.
        if fy == current_fy or not path.exists():
            r = requests.get(URL.format(fy=fy), headers={
                "User-Agent": "Mozilla/5.0",
                "Referer": "https://www.jepx.jp/en/electricpower/market-data/spot/",
            }, timeout=120)
            r.raise_for_status()
            assert r.content.startswith("受渡日".encode()), f"unexpected response for FY{fy}: {r.content[:200]!r}"
            path.write_bytes(r.content)
            time.sleep(1)
        paths.append(path)
    return paths


def load(paths: list[Path]) -> pd.DataFrame:
    """Wide JEPX files -> long rows: region, interval_end, price (JPY/MWh), demand (volume weight)."""
    raw = pd.concat((pd.read_csv(p, encoding="utf-8") for p in paths), ignore_index=True)
    start = pd.to_datetime(raw["受渡日"], format="%Y/%m/%d") + pd.to_timedelta((raw["時刻コード"] - 1) * 30, unit="min")
    long = raw[list(AREAS)].rename(columns=AREAS).assign(
        interval_end=start + pd.Timedelta(minutes=30), demand=raw[VOLUME]
    ).melt(id_vars=["interval_end", "demand"], var_name="region", value_name="price")
    long["price"] = long["price"] * 1000  # JPY/kWh -> JPY/MWh
    return long


def run(start: str, end: str) -> None:
    months = pd.period_range(start, end, freq="M")
    df = load(download(months))
    month = common.assign_month(df["interval_end"])
    df = df[(month >= months[0]) & (month <= months[-1])]

    df, gaps = common.fill_gaps(df, "30min")
    common.validate(df, gaps, PRICE_MIN, PRICE_MAX)

    monthly = common.load_weighted_monthly(df, by=["region"])
    system = monthly[monthly["region"] == "System"].reset_index(drop=True)
    areas = monthly[monthly["region"] != "System"]

    area_out = areas.assign(
        Date=areas["month"].dt.to_timestamp().dt.strftime("%Y-%m-%d"),
        **{"Price (JPY/MWhe)": areas["price"].round(2)},
    ).rename(columns={"region": "Region"})[["Region", "Date", "Price (JPY/MWhe)"]]

    print(common.write(common.to_ember_format(system, "Japan", "JPN", "JPY"), "japan_wholesale_monthly.csv"))
    print(common.write(area_out, "japan_wholesale_monthly_by_area.csv"))
    print(common.write(gaps.astype({"month": str}), "japan_validation_filled_intervals.csv"))


if __name__ == "__main__":
    last_full = (pd.Timestamp.now(tz="Asia/Tokyo").tz_localize(None).to_period("M") - 1).strftime("%Y-%m")
    p = argparse.ArgumentParser()
    p.add_argument("--start", default="2019-01")
    p.add_argument("--end", default=last_full)
    a = p.parse_args()
    run(a.start, a.end)
