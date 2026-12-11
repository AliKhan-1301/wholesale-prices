"""Türkiye (EPİAŞ day-ahead market): monthly load-weighted wholesale prices.

Source: EPİAŞ Transparency Platform API
    https://seffaflik.epias.com.tr/electricity-service/technical/en/index.html
Terms: "Sunulan tüm içerik ve veriler kaynak gösterilmek suretiyle çoğaltılabilir ve kullanılabilir"
(all content and data may be reproduced and used with the source credited).
  - Market clearing price (PTF), TRY/MWh, hourly: POST /v1/markets/dam/data/mcp
  - Real-time consumption, MWh, hourly:           POST /v1/consumption/data/realtime-consumption
Timestamps mark the START of each hour, in Türkiye time (UTC+3 all year since September 2016).

The API needs a free EPİAŞ account. Set EPIAS_USERNAME and EPIAS_PASSWORD in the environment;
they are only sent to EPİAŞ's own login service to get a session ticket.

Usage: python -m pipelines.epias --start 2019-01 --end 2026-11
"""
import argparse
import json
import os
import time
from pathlib import Path

import pandas as pd
import requests

from pipelines import common

LOGIN_URL = "https://giris.epias.com.tr/cas/v1/tickets"
API = "https://seffaflik.epias.com.tr/electricity-service/v1"
RAW_DIR = Path(__file__).resolve().parent.parent / "data" / "raw" / "epias"
# Prices cannot be negative. The regulated price cap has been raised several times; the upper bound
# is a sanity check well above every cap so far, not a market rule.
PRICE_MIN, PRICE_MAX = 0, 50_000  # TRY/MWh


def login() -> str:
    user, password = os.environ.get("EPIAS_USERNAME"), os.environ.get("EPIAS_PASSWORD")
    if not (user and password):
        raise SystemExit("Set EPIAS_USERNAME and EPIAS_PASSWORD (a free account at https://giris.epias.com.tr).")
    r = requests.post(LOGIN_URL, data={"username": user, "password": password},
                      headers={"Accept": "text/plain"}, timeout=60)
    if r.status_code != 201 or not r.text.startswith("TGT-"):
        raise SystemExit(f"EPİAŞ login failed (HTTP {r.status_code}); check the credentials.")
    return r.text.strip()


def fetch_month(tgt: str, month: pd.Period, endpoint: str) -> dict:
    """One calendar month of one endpoint, cached as raw JSON (past months are final)."""
    path = RAW_DIR / f"{endpoint.split('/')[-1]}_{month}.json"
    if path.exists():
        return json.loads(path.read_text(encoding="utf-8"))
    body = {
        "startDate": f"{month.start_time:%Y-%m-%d}T00:00:00+03:00",
        "endDate": f"{month.end_time:%Y-%m-%d}T23:00:00+03:00",
    }
    for attempt in range(4):  # the API sometimes stalls on long requests from abroad; a retry usually succeeds
        try:
            r = requests.post(f"{API}/{endpoint}", json=body, headers={"TGT": tgt}, timeout=180)
            break
        except (requests.ConnectionError, requests.Timeout) as e:
            if attempt == 3:
                raise
            print(f"{endpoint} {month}: {type(e).__name__}, retrying in {30 * (attempt + 1)}s")
            time.sleep(30 * (attempt + 1))
    r.raise_for_status()
    RAW_DIR.mkdir(parents=True, exist_ok=True)
    path.write_text(r.text, encoding="utf-8")
    time.sleep(0.5)
    return r.json()


def to_rows(month: pd.Period, prices: dict, consumption: dict) -> pd.DataFrame:
    """Join one month's hourly prices and consumption; checks every hour is present exactly once."""
    p = pd.DataFrame(prices["items"])
    c = pd.DataFrame(consumption["items"])
    for df in (p, c):
        # "2026-11-01T00:00:00+03:00" -> local wall-clock time, same convention as the other markets
        df["start"] = pd.to_datetime(df["date"].str[:19])
    hours = pd.date_range(month.start_time, month.end_time.floor("h"), freq="h")
    df = p[["start", "price"]].merge(c[["start", "consumption"]], on="start", how="outer", validate="one_to_one")
    missing = hours.difference(df["start"])
    extra = pd.DatetimeIndex(df["start"]).difference(hours)
    assert extra.empty, f"{month}: hours outside the month: {list(extra[:3])}"
    assert df[["price", "consumption"]].notna().all().all(), f"{month}: price or consumption missing for some hours"

    # Cross-check against the API's own monthly statistic: our simple average must match EPİAŞ's.
    api_avg = prices.get("statistic", {}).get("priceAvg")
    if api_avg is not None and missing.empty:
        assert abs(df["price"].mean() - api_avg) < 0.01, f"{month}: average {df['price'].mean():.2f} != EPİAŞ {api_avg:.2f}"

    return pd.DataFrame({
        "region": "Türkiye",
        "interval_end": df["start"] + pd.Timedelta(hours=1),
        "price": df["price"],
        "demand": df["consumption"],
    })


def run(start: str, end: str) -> None:
    months = pd.period_range(start, end, freq="M")
    tgt = login()
    df = pd.concat((to_rows(m, fetch_month(tgt, m, "markets/dam/data/mcp"),
                           fetch_month(tgt, m, "consumption/data/realtime-consumption")) for m in months),
                   ignore_index=True)

    df, gaps = common.fill_gaps(df, "1h")
    common.validate(df, gaps, PRICE_MIN, PRICE_MAX)

    monthly = common.load_weighted_monthly(df, by=[])
    print(common.write(common.to_ember_format(monthly, "Türkiye", "TUR", "TRY"), "turkiye_wholesale_monthly.csv"))
    print(common.write(gaps.astype({"month": str}), "turkiye_validation_filled_intervals.csv"))


if __name__ == "__main__":
    last_full = (pd.Timestamp.now(tz="Europe/Istanbul").tz_localize(None).to_period("M") - 1).strftime("%Y-%m")
    p = argparse.ArgumentParser()
    p.add_argument("--start", default="2019-01")
    p.add_argument("--end", default=last_full)
    a = p.parse_args()
    run(a.start, a.end)
