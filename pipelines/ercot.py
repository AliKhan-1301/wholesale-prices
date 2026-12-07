"""United States (ERCOT, Texas): monthly load-weighted day-ahead wholesale prices.

Source: ERCOT Public API, https://apiexplorer.ercot.com (free account).
  - Day-ahead settlement point prices, USD/MWh, hourly: NP4-190-CD, at the four main load zones
  - Actual system load by forecast zone, MW, hourly: NP6-346-CD
ERCOT's four forecast zones (North, South, West, Houston) cover the same areas as the four main load zones,
so each load-zone price is weighted by its forecast zone's load. The non-opt-in entity zones (Austin, San
Antonio, LCRA, Rayburn) price separately but their load sits inside these forecast zones; see METHODOLOGY.md.
Hours come as "hour ending" in Texas local time with a DST flag on the repeated autumn hour; they are
converted to Central Standard Time (UTC-6) all year, so there are no repeated or missing hours.

Every daily file is read from the API's document archive, which goes back further than its query endpoints.
Set ERCOT_USERNAME, ERCOT_PASSWORD and ERCOT_SUBSCRIPTION_KEY in the environment.
ercot.com blocks requests from outside the US, so this pipeline runs in GitHub Actions.

Usage: python -m pipelines.ercot --start 2019-01 --end 2026-11
"""
import argparse
import io
import os
import time
import zipfile
from pathlib import Path

import pandas as pd
import requests

from pipelines import common

API = "https://api.ercot.com/api/public-reports"
TOKEN_URL = "https://ercotb2c.b2clogin.com/ercotb2c.onmicrosoft.com/B2C_1_PUBAPI-ROPC-FLOW/oauth2/v2.0/token"
CLIENT_ID = "fec253ea-0d06-4272-a5e6-b478baeecd70"  # ERCOT's public client id, from the API docs
ARCHIVE_DIR = Path(__file__).resolve().parent.parent / "data" / "archive" / "ercot"
FIRST_MONTH = "2019-01"
REPORTS = {"prices": "np4-190-cd", "load": "np6-346-cd"}
# load-zone settlement point -> forecast-zone load column
ZONES = {"LZ_HOUSTON": "HOUSTON", "LZ_NORTH": "NORTH", "LZ_SOUTH": "SOUTH", "LZ_WEST": "WEST"}
CST = pd.Timedelta(hours=6)
# Offer cap is 5,000 USD/MWh since 2022 (9,000 before); sanity bounds, not market rules.
PRICE_MIN, PRICE_MAX = -1000, 9500
KEYS = ["date", "hour", "dst"]


class Session:
    """Bearer token (valid one hour) plus subscription key; both are needed on every call."""

    def __init__(self):
        self.user, self.password, self.key = (os.environ.get(k) for k in
                                              ("ERCOT_USERNAME", "ERCOT_PASSWORD", "ERCOT_SUBSCRIPTION_KEY"))
        if not all([self.user, self.password, self.key]):
            raise SystemExit("Set ERCOT_USERNAME, ERCOT_PASSWORD and ERCOT_SUBSCRIPTION_KEY "
                             "(a free account at https://apiexplorer.ercot.com).")
        self.token, self.expires = None, 0.0

    def headers(self) -> dict:
        if time.time() > self.expires:
            r = requests.post(TOKEN_URL, timeout=60, data={
                "grant_type": "password", "username": self.user, "password": self.password,
                "response_type": "id_token", "scope": f"openid {CLIENT_ID} offline_access", "client_id": CLIENT_ID})
            token = r.json().get("id_token")
            if not token:
                raise SystemExit(f"ERCOT login failed (HTTP {r.status_code}); check ERCOT_USERNAME and ERCOT_PASSWORD.")
            self.token, self.expires = token, time.time() + 50 * 60
        return {"Authorization": f"Bearer {self.token}", "Ocp-Apim-Subscription-Key": self.key}

    def call(self, method: str, url: str, **kwargs) -> requests.Response:
        for attempt in range(6):
            r = requests.request(method, url, headers=self.headers(), timeout=300, **kwargs)
            time.sleep(2.5)  # the API allows 30 requests a minute
            if r.status_code != 429:
                r.raise_for_status()
                return r
            print(f"rate-limited, waiting {30 * (attempt + 1)}s")
            time.sleep(30 * (attempt + 1))
        raise RuntimeError(f"ERCOT kept rate-limiting {url}")


def read_daily_files(session: Session, report: str, start: pd.Timestamp, end: pd.Timestamp) -> pd.DataFrame:
    """All archive files posted between start and end, as one table with upper-case column names."""
    archives, page, pages = [], 1, 1
    while page <= pages:
        meta = session.call("GET", f"{API}/archive/{report}", params={
            "postDatetimeFrom": f"{start:%Y-%m-%dT%H:%M:%S}", "postDatetimeTo": f"{end:%Y-%m-%dT%H:%M:%S}",
            "size": 1000, "page": page}).json()
        archives += meta.get("archives", [])
        pages, page = meta["_meta"]["totalPages"], page + 1
    posted = {a["_links"]["endpoint"]["href"].split("=")[-1]: a["postDatetime"] for a in archives}
    frames = []
    ids = list(posted)
    for i in range(0, len(ids), 500):
        outer = zipfile.ZipFile(io.BytesIO(session.call(
            "POST", f"{API}/archive/{report}/download", json={"docIds": ids[i:i + 500]}).content))
        for name in outer.namelist():
            df = pd.read_csv(io.BytesIO(outer.read(name)), compression="zip")
            frames.append(df.assign(POSTED=posted.get(name.split(".")[0], "")))
    if not frames:
        return pd.DataFrame()
    df = pd.concat(frames, ignore_index=True)
    df.columns = [c.strip().upper() for c in df.columns]
    return df


def normalise(df: pd.DataFrame) -> pd.DataFrame:
    """Common keys for both reports: operating date, hour ending 1-25, and the repeated-hour flag."""
    date_col = next(c for c in ("DELIVERYDATE", "OPERDAY", "OPERATINGDAY") if c in df.columns)
    out = df.assign(
        date=pd.to_datetime(df[date_col]).dt.strftime("%Y-%m-%d"),
        hour=df["HOURENDING"].astype(str).str.split(":").str[0].astype(int),
        dst=df["DSTFLAG"].astype(str).str.upper().isin(["Y", "TRUE"]),
    )
    # A day can be reposted after a correction: keep the latest version of each hour.
    return out.sort_values("POSTED").drop_duplicates(
        KEYS + (["SETTLEMENTPOINT"] if "SETTLEMENTPOINT" in out.columns else []), keep="last")


def fetch_month(session: Session | None, month: pd.Period, kind: str) -> pd.DataFrame:
    """One month of one report, plus a day either side, archived as CSV.

    Prices are posted the day before delivery and load the day after, so the posting window is padded."""
    path = ARCHIVE_DIR / f"{kind}_{month}.csv"
    if not path.exists():
        first, last = month.start_time, month.end_time.normalize()
        df = read_daily_files(session, REPORTS[kind], first - pd.Timedelta(days=3), last + pd.Timedelta(days=3))
        if df.empty:
            return df
        df = normalise(df)
        keep = pd.to_datetime(df["date"]).between(first - pd.Timedelta(days=1), last + pd.Timedelta(days=1))
        if kind == "prices":
            df = df[keep & df["SETTLEMENTPOINT"].isin(ZONES)][KEYS + ["SETTLEMENTPOINT", "SETTLEMENTPOINTPRICE"]]
        else:
            df = df[keep][KEYS + list(ZONES.values())]
        ARCHIVE_DIR.mkdir(parents=True, exist_ok=True)
        df.to_csv(path, index=False)
    return pd.read_csv(path)


def to_rows(prices: pd.DataFrame, load: pd.DataFrame) -> pd.DataFrame:
    """Join load-zone prices with forecast-zone load on the hour; interval_end in CST."""
    lo = load.melt(id_vars=KEYS, value_vars=list(ZONES.values()), var_name="zone", value_name="demand")
    p = prices.assign(zone=prices["SETTLEMENTPOINT"].map(ZONES), region=prices["SETTLEMENTPOINT"].str[3:].str.title())
    df = p.rename(columns={"SETTLEMENTPOINTPRICE": "price"}).merge(
        lo, on=KEYS + ["zone"], how="left", validate="one_to_one")
    start_local = pd.to_datetime(df["date"]) + pd.to_timedelta(df["hour"] - 1, unit="h")
    start_utc = start_local.dt.tz_localize("America/Chicago", ambiguous=~df["dst"].to_numpy(dtype=bool),
                                           nonexistent="raise").dt.tz_convert("UTC").dt.tz_localize(None)
    df["interval_end"] = start_utc - CST + pd.Timedelta(hours=1)
    return df[["region", "interval_end", "price", "demand"]]


def run(start: str, end: str) -> None:
    months = pd.period_range(start, end, freq="M")
    session = None if all((ARCHIVE_DIR / f"{k}_{m}.csv").exists() for m in months for k in REPORTS) else Session()
    rows, missing = [], []
    for m in months:
        prices, load = fetch_month(session, m, "prices"), fetch_month(session, m, "load")
        if prices.empty or load.empty:
            missing.append(str(m))
            continue
        rows.append(to_rows(prices, load))
    if missing:
        # Months before the archive starts are skipped; a hole after that is an error.
        if rows and missing != [str(m) for m in months[:len(missing)]]:
            raise RuntimeError(f"ERCOT archive has no files for {missing}")
        print(f"Skipped months with no archive files: {missing[0]} to {missing[-1]}")
    df = pd.concat(rows, ignore_index=True).drop_duplicates(["region", "interval_end"])
    covered = {str(m) for m in months} - set(missing)
    df = df[common.assign_month(df["interval_end"]).astype(str).isin(covered)]

    df = df.dropna(subset=["price", "demand"])
    df, gaps = common.fill_gaps(df, "1h")
    common.validate(df, gaps, PRICE_MIN, PRICE_MAX)

    by_region = common.load_weighted_monthly(df, by=["region"])
    national = common.load_weighted_monthly(df, by=[])
    regional_out = by_region.assign(
        Date=by_region["month"].dt.to_timestamp().dt.strftime("%Y-%m-%d"),
        **{"Price (USD/MWhe)": by_region["price"].round(2)},
    ).rename(columns={"region": "Region"})[["Region", "Date", "Price (USD/MWhe)"]]

    print(common.write(common.to_ember_format(national, "United States (ERCOT)", "USA", "USD"), "usa_ercot_wholesale_monthly.csv"))
    print(common.write(regional_out, "usa_ercot_wholesale_monthly_by_region.csv"))
    print(common.write(gaps.astype({"month": str}), "usa_ercot_validation_filled_intervals.csv"))


if __name__ == "__main__":
    # ERCOT posts actual load the day after, so last month is complete by the 2nd.
    last_full = (pd.Timestamp.now(tz="America/Chicago").tz_localize(None).to_period("M") - 1).strftime("%Y-%m")
    p = argparse.ArgumentParser()
    p.add_argument("--start", default=FIRST_MONTH)
    p.add_argument("--end", default=last_full)
    a = p.parse_args()
    run(a.start, a.end)
