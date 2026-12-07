import pandas as pd

from pipelines import caiso


def test_to_rows_matches_each_dlap_to_its_load_area_and_uses_pst():
    ends = ["2025-07-01T08:00:00-00:00", "2025-07-01T09:00:00-00:00"]  # 00:00 and 01:00 PST
    prices = pd.DataFrame({
        "NODE": ["DLAP_PGAE-APND", "DLAP_PGAE-APND", "DLAP_SCE-APND", "DLAP_SCE-APND", "DLAP_SCE-APND"],
        "LMP_TYPE": ["LMP", "LMP", "LMP", "LMP", "MCC"],  # MCC is a price component and must be dropped
        "INTERVALENDTIME_GMT": ends + ends + ends[:1],
        "MW": [40.0, 41.0, 50.0, 51.0, 3.0],
    })
    load = pd.DataFrame({
        "TAC_AREA_NAME": ["PGE-TAC", "PGE-TAC", "SCE-TAC", "SCE-TAC", "PGE"],  # PGE is Portland General, not PG&E
        "INTERVALENDTIME_GMT": ends + ends + ends[:1],
        "MW": [10000.0, 11000.0, 12000.0, 13000.0, 2500.0],
    })
    df = caiso.to_rows(prices, load).sort_values(["region", "interval_end"]).reset_index(drop=True)
    assert len(df) == 4
    assert df["interval_end"].iloc[0] == pd.Timestamp("2025-07-01 00:00")
    assert df.set_index(["region", "interval_end"]).loc[("SCE", pd.Timestamp("2025-07-01 01:00")), "demand"] == 13000.0
    assert df.set_index(["region", "interval_end"]).loc[("PG&E", pd.Timestamp("2025-07-01 00:00")), "price"] == 40.0
