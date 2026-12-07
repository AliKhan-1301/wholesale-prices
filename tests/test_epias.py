import pandas as pd
import pytest

from pipelines import epias

MONTH = pd.Period("2025-02", "M")  # 28 days = 672 hours
HOURS = pd.date_range("2025-02-01", "2025-02-28 23:00", freq="h")


def api_items(values: dict[str, list]) -> list[dict]:
    stamps = [f"{h:%Y-%m-%dT%H:%M:%S}+03:00" for h in HOURS]
    return [{"date": s, **{k: v[i] for k, v in values.items()}} for i, s in enumerate(stamps)]


def test_to_rows_joins_hours_and_marks_interval_ends():
    prices = [1000.0 + i for i in range(len(HOURS))]
    df = epias.to_rows(
        MONTH,
        {"items": api_items({"price": prices}), "statistic": {"priceAvg": sum(prices) / len(prices)}},
        {"items": api_items({"consumption": [30000.0] * len(HOURS)})},
    )
    assert len(df) == 672
    assert df["interval_end"].iloc[0] == pd.Timestamp("2025-02-01 01:00")  # hour 00:00-01:00 ends at 01:00
    assert df["interval_end"].iloc[-1] == pd.Timestamp("2025-03-01 00:00")  # still February
    assert df["price"].iloc[0] == 1000.0 and df["demand"].iloc[0] == 30000.0


def test_to_rows_rejects_a_month_whose_average_disagrees_with_epias():
    prices = [1000.0] * len(HOURS)
    with pytest.raises(AssertionError, match="!= EPİAŞ"):
        epias.to_rows(MONTH, {"items": api_items({"price": prices}), "statistic": {"priceAvg": 1100.0}},
                      {"items": api_items({"consumption": [1.0] * len(HOURS)})})


def test_login_refuses_to_run_without_credentials(monkeypatch):
    monkeypatch.delenv("EPIAS_USERNAME", raising=False)
    monkeypatch.delenv("EPIAS_PASSWORD", raising=False)
    with pytest.raises(SystemExit, match="EPIAS_USERNAME"):
        epias.login()
