import pandas as pd
import pytest

from pipelines import common


def test_interval_ending_at_midnight_belongs_to_previous_month():
    ends = pd.Series(pd.to_datetime(["2025-11-01 00:00", "2025-11-01 00:05"]))
    assert list(common.assign_month(ends).astype(str)) == ["2025-10", "2025-11"]


def test_load_weighting_favours_high_demand_intervals():
    df = pd.DataFrame({
        "region": "A",
        "interval_end": pd.to_datetime(["2025-10-01 00:05", "2025-10-01 00:10"]),
        "price": [100.0, 0.0],
        "demand": [3.0, 1.0],
    })
    out = common.load_weighted_monthly(df, by=[])
    assert out["price"].item() == pytest.approx(75.0)  # simple mean would be 50


def test_fill_gaps_interpolates_and_reports_missing_interval():
    df = pd.DataFrame({
        "region": "A",
        "interval_end": pd.to_datetime(["2025-10-01 00:05", "2025-10-01 00:15"]),
        "price": [10.0, 30.0],
        "demand": [1.0, 3.0],
    })
    filled, gaps = common.fill_gaps(df, "5min")
    assert len(filled) == 3
    assert filled.loc[1, "price"] == pytest.approx(20.0)
    assert gaps["filled_intervals"].sum() == 1
