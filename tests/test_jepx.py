import pandas as pd

from pipelines import jepx


def test_fiscal_year_starts_in_april():
    assert jepx.fiscal_year(pd.Period("2026-03", "M")) == 2025
    assert jepx.fiscal_year(pd.Period("2026-04", "M")) == 2026


def test_load_maps_time_codes_to_interval_ends_and_converts_units(tmp_path):
    cols = ["受渡日", "時刻コード", jepx.VOLUME, *jepx.AREAS]
    rows = [
        ["2025/04/30", 48, 1000, *[10.0] * len(jepx.AREAS)],
        ["2025/05/01", 1, 2000, *[12.5] * len(jepx.AREAS)],
    ]
    path = tmp_path / "spot.csv"
    pd.DataFrame(rows, columns=cols).to_csv(path, index=False, encoding="utf-8")

    df = jepx.load([path])
    system = df[df["region"] == "System"].reset_index(drop=True)
    # Slot 48 of 30 April ends at midnight and still belongs to April.
    assert list(system["interval_end"].astype(str)) == ["2025-05-01 00:00:00", "2025-05-01 00:30:00"]
    assert list(system["price"]) == [10_000.0, 12_500.0]  # JPY/MWh
    assert list(system["demand"]) == [1000, 2000]
