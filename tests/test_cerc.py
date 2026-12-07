from datetime import datetime

import pandas as pd
import pytest

from pipelines import cerc

DAYS = [datetime(2025, 11, d) for d in range(1, 31)]


def price_sheet(title_row: int, wap_label: str) -> pd.DataFrame:
    rows = [[None] * 7 for _ in range(title_row)] + [
        ["Table-40(a) : PRICE OF DAY AHEAD TRANSACTIONS OF ELECTRICITY  (DAY-WISE)(₹/kWh), NOVEMBER 2025"] + [None] * 6,
        ["Market Segment →", "Day ahead market of IEX", None, None, "Day ahead market of PXIL", None, None],
        ["Date", "Minimum ACP", "Maximum ACP", wap_label, "Minimum ACP", "Maximum ACP", wap_label],
    ] + [[d, 1.0, 10.0, 3.0 + i / 100, 1.0, 9.0, 99.0] for i, d in enumerate(DAYS)] + [["Average", None, None, 3.2, None, None, None]]
    return pd.DataFrame(rows)


def volume_sheet(month_days: list[datetime], with_bilateral: bool) -> pd.DataFrame:
    lead = ["Bilateral"] if with_bilateral else []
    rows = [
        ["Table-39: VOLUME OF SHORT-TERM TRANSACTIONS OF ELECTRICITY IN INDIA (DAY-WISE) (MU)"] + [None] * (len(lead) + 3),
        ["Date", *lead, "Day Ahead Market#", None, None],
        [None, *([None] * len(lead)), "IEX", "PXIL", "HPX"],
    ] + [[d, *([500.0] * len(lead)), 200.0 + i, 1.0, 0.0] for i, d in enumerate(month_days)]
    return pd.DataFrame(rows)


def write_report(path, sheets: dict[str, pd.DataFrame]) -> None:
    with pd.ExcelWriter(path) as w:
        for name, df in sheets.items():
            df.to_excel(w, sheet_name=name, header=False, index=False)


@pytest.mark.parametrize("title_row, wap_label, with_bilateral", [
    (0, "Weighted Average Price* ", True),
    (1, "WA Price*", False),  # Sep 2023 style header, 2024 style volume table
])
def test_parse_handles_layout_variants_and_ignores_leftover_tables(tmp_path, title_row, wap_label, with_bilateral):
    stale = [datetime(2023, 4, d) for d in range(1, 31)]  # the Nov 2025 report carries an April 2023 table
    path = tmp_path / "report.xlsx"
    write_report(path, {
        "stale": volume_sheet(stale, with_bilateral),
        "price": price_sheet(title_row, wap_label),
        "volume": volume_sheet(DAYS, with_bilateral),
    })

    df = cerc.parse(path)

    assert len(df) == 30
    assert df["interval_end"].iloc[0] == pd.Timestamp("2025-11-02")  # day 1 ends at midnight
    assert df["price"].iloc[0] == pytest.approx(3000.0)  # IEX column, INR/MWh, not PXIL's 99
    assert df["demand"].iloc[0] == 200.0  # IEX day-ahead volume, not bilateral


def test_parse_fails_when_no_volume_table_matches_the_price_dates(tmp_path):
    path = tmp_path / "report.xlsx"
    write_report(path, {"price": price_sheet(0, "WA Price*"),
                        "volume": volume_sheet([datetime(2023, 4, d) for d in range(1, 31)], True)})
    with pytest.raises(AssertionError, match="matching the price dates"):
        cerc.parse(path)
