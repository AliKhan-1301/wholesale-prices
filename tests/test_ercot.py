import pandas as pd

from pipelines import ercot


def raw(date, hours, flags, **cols):
    return pd.DataFrame({"DELIVERYDATE": date, "HOURENDING": hours, "DSTFLAG": flags, "POSTED": "2025-11-01", **cols})


def test_autumn_day_has_25_distinct_cst_hours():
    hours = [f"{h:02d}:00" for h in range(1, 25)]
    hours.insert(2, "02:00")  # the repeated hour
    flags = ["N"] * 25
    flags[2] = "Y"
    prices = ercot.normalise(raw("11/02/2025", hours, flags, SETTLEMENTPOINT="LZ_NORTH",
                                 SETTLEMENTPOINTPRICE=range(25)))
    load = ercot.normalise(raw("11/02/2025", hours, flags, NORTH=1000.0, SOUTH=1.0, WEST=1.0, HOUSTON=1.0))
    df = ercot.to_rows(prices, load)
    assert df["interval_end"].is_unique and len(df) == 25
    # HE01 is 00:00-01:00 CDT = 23:00-24:00 CST, so it ends at midnight CST
    assert df["interval_end"].min() == pd.Timestamp("2025-11-02 00:00")
    assert df["interval_end"].max() == pd.Timestamp("2025-11-03 00:00")
    assert (df["region"] == "North").all() and (df["demand"] == 1000.0).all()


def test_load_zone_matches_its_forecast_zone_and_repost_wins():
    prices = ercot.normalise(pd.concat([
        raw("07/01/2025", ["01:00", "01:00"], ["N", "N"], SETTLEMENTPOINT=["LZ_HOUSTON", "LZ_WEST"],
            SETTLEMENTPOINTPRICE=[30.0, 20.0]),
        raw("07/01/2025", ["01:00"], ["N"], SETTLEMENTPOINT=["LZ_WEST"], SETTLEMENTPOINTPRICE=[25.0])
        .assign(POSTED="2025-11-02"),  # a corrected repost
    ]))
    load = ercot.normalise(raw("07/01/2025", ["1:00"], ["N"], NORTH=1.0, SOUTH=2.0, WEST=3.0, HOUSTON=4.0)
                           .rename(columns={"DELIVERYDATE": "OPERDAY"}))
    df = ercot.to_rows(prices, load).set_index("region")
    assert df.loc["Houston", "demand"] == 4.0 and df.loc["West", "demand"] == 3.0
    assert df.loc["West", "price"] == 25.0
    assert df.loc["West", "interval_end"] == pd.Timestamp("2025-07-01 00:00")  # 00:00-01:00 CDT ends 00:00 CST
