"""Shared steps for every market: aggregation, currency conversion, validation, output."""
from io import StringIO
from pathlib import Path

import pandas as pd
import requests

OUT_DIR = Path(__file__).resolve().parent.parent / "data" / "outputs"

# Same columns as Ember's European monthly file, so the outputs can be appended to it.
EMBER_COLUMNS = ["Country", "ISO3 Code", "Date", "Price (EUR/MWhe)"]


def assign_month(interval_end: pd.Series) -> pd.Series:
    """Month an interval belongs to, given interval-ending timestamps.

    An interval ending at 00:00 on the 1st is the last interval of the previous month,
    so step back one second before taking the month.
    """
    return (interval_end - pd.Timedelta(seconds=1)).dt.to_period("M")


def fill_gaps(df: pd.DataFrame, freq: str) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Reindex each region to a complete interval grid and interpolate missing values.

    Returns the filled data and a per region-month count of filled intervals, which goes
    into the validation report. Matches Ember's European method ("missing values are
    interpolated from nearby values").
    """
    filled, gaps = [], []
    for region, g in df.groupby("region"):
        g = g.set_index("interval_end").sort_index()
        grid = pd.date_range(g.index.min(), g.index.max(), freq=freq)
        missing = grid.difference(g.index)
        g = g.reindex(grid)
        g[["price", "demand"]] = g[["price", "demand"]].interpolate(limit_direction="both")
        g["region"] = region
        filled.append(g.rename_axis("interval_end").reset_index())
        if len(missing):
            m = pd.Series(1, index=missing).groupby(assign_month(missing.to_series())).sum()
            gaps.append(pd.DataFrame({"region": region, "month": m.index, "filled_intervals": m.values}))
    gaps_df = pd.concat(gaps) if gaps else pd.DataFrame(columns=["region", "month", "filled_intervals"])
    return pd.concat(filled, ignore_index=True), gaps_df


def validate(df: pd.DataFrame, gaps: pd.DataFrame, price_min: float, price_max: float,
             max_filled_share: float = 0.01) -> None:
    """Stop the run on anything that would make a published number wrong."""
    dupes = df.duplicated(["region", "interval_end"]).sum()
    assert dupes == 0, f"{dupes} duplicate region/interval rows"
    bad = df[(df["price"] < price_min) | (df["price"] > price_max)]
    assert bad.empty, f"prices outside {price_min}..{price_max}:\n{bad.head()}"
    assert (df["demand"] >= 0).all(), f"negative weights:\n{df[df['demand'] < 0].head()}"
    if not gaps.empty:
        per_month = df.assign(month=assign_month(df["interval_end"])).groupby(["region", "month"]).size()
        share = gaps.set_index(["region", "month"])["filled_intervals"] / per_month
        too_many = share[share > max_filled_share]
        assert too_many.empty, f"too many interpolated intervals:\n{too_many}"


def load_weighted_monthly(df: pd.DataFrame, by: list[str]) -> pd.DataFrame:
    """Demand-weighted average price per month (and per `by` columns)."""
    df = df.assign(month=assign_month(df["interval_end"]), cost=df["price"] * df["demand"])
    out = df.groupby(["month", *by], as_index=False)[["cost", "demand"]].sum()
    out["price"] = out["cost"] / out["demand"]
    return out.drop(columns="cost")


def ecb_monthly_rate(currency: str, start: str) -> pd.Series:
    """ECB monthly average reference rate: units of `currency` per 1 EUR, indexed by month."""
    url = f"https://data-api.ecb.europa.eu/service/data/EXR/M.{currency}.EUR.SP00.A"
    r = requests.get(url, params={"format": "csvdata", "startPeriod": start}, timeout=60)
    r.raise_for_status()
    fx = pd.read_csv(StringIO(r.text), usecols=["TIME_PERIOD", "OBS_VALUE"])
    return pd.Series(fx["OBS_VALUE"].values, index=pd.PeriodIndex(fx["TIME_PERIOD"], freq="M"))


def to_ember_format(monthly: pd.DataFrame, country: str, iso3: str, currency: str) -> pd.DataFrame:
    """National monthly prices in local currency -> Ember's EUR schema."""
    fx = ecb_monthly_rate(currency, str(monthly["month"].min()))
    missing = set(monthly["month"]) - set(fx.index)
    if missing:
        raise ValueError(f"No ECB {currency} rate for {sorted(map(str, missing))}")
    eur = monthly["price"].values / fx.loc[monthly["month"]].values
    return pd.DataFrame({
        "Country": country,
        "ISO3 Code": iso3,
        "Date": monthly["month"].dt.to_timestamp().dt.strftime("%Y-%m-%d").values,
        "Price (EUR/MWhe)": eur.round(2),
    })[EMBER_COLUMNS]


def write(df: pd.DataFrame, name: str) -> Path:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    path = OUT_DIR / name
    df.to_csv(path, index=False)
    return path
