"""Compare the dataset's inputs and method with figures published independently of this project.

Reads the raw files cached by the pipelines (run them first) and prints one table per market.
Published figures are typed in below with their sources, so the comparison can be rerun.

Usage: python -m checks.cross_check
"""
import pandas as pd

from pipelines import aemo, caiso, common, jepx

# Japan: fiscal-year (April-March) average JEPX system price, JPY/kWh, simple average of all half-hours.
# Source: METI Electricity and Gas Market Surveillance Commission, 96th system design meeting, material 10.
METI_FY = {2019: 7.9, 2020: 11.2, 2021: 13.5, 2022: 20.4, 2023: 10.7}

# Australia: financial-year (July-June) volume-weighted average spot price, AUD/MWh, rounded.
# Source: AER, "Annual volume weighted average 30-minute prices - regions", data as at 30 Sep 2026.
AER_FY = {
    "2019-20": {"QLD1": 56, "NSW1": 79, "VIC1": 84, "SA1": 73, "TAS1": 56},
    "2020-21": {"QLD1": 66, "NSW1": 72, "VIC1": 51, "SA1": 53, "TAS1": 45},
    "2021-22": {"QLD1": 178, "NSW1": 144, "VIC1": 104, "SA1": 125, "TAS1": 90},
    "2022-23": {"QLD1": 157, "NSW1": 157, "VIC1": 114, "SA1": 150, "TAS1": 117},
    "2023-24": {"QLD1": 101, "NSW1": 114, "VIC1": 77, "SA1": 103, "TAS1": 72},
    "2024-25": {"QLD1": 125, "NSW1": 149, "VIC1": 109, "SA1": 140, "TAS1": 115},
    "2025-26": {"QLD1": 70, "NSW1": 87, "VIC1": 61, "SA1": 106, "TAS1": 80},
}

# AER quarterly volume-weighted averages for FY2021-22, the year where the annual figures disagree.
# Source: AER, "Quarterly volume weighted average spot prices - regions", data as at 30 Sep 2026.
AER_Q_2021_22 = {
    "2021Q3": {"QLD1": 90, "NSW1": 88, "VIC1": 64, "SA1": 63, "TAS1": 27},
    "2021Q4": {"QLD1": 111, "NSW1": 65, "VIC1": 33, "SA1": 60, "TAS1": 30},
    "2022Q1": {"QLD1": 171, "NSW1": 89, "VIC1": 64, "SA1": 86, "TAS1": 71},
    "2022Q2": {"QLD1": 344, "NSW1": 321, "VIC1": 241, "SA1": 280, "TAS1": 228},
}

# CAISO: load-weighted average day-ahead price across the four DLAPs, USD/MWh, as stated in the text of
# CAISO Department of Market Monitoring reports (Q2 2025 and Q4 2025 quarterly reports; EDAM report for May 2026).
DMM = {"2024Q4": 44, "2025Q2": 29, "2025Q4": 42, "2026-04": 13.80, "2026-05": 14.98}


def weighted(df: pd.DataFrame) -> float:
    return (df["price"] * df["demand"]).sum() / df["demand"].sum()


def japan() -> pd.DataFrame:
    df = jepx.load(sorted(jepx.RAW_DIR.glob("spot_summary_*.csv")))
    df = df[df["region"] == "System"]
    fy = common.assign_month(df["interval_end"]).map(jepx.fiscal_year)
    rows = [{"FY": y, "METI simple avg": METI_FY[y],
             "ours simple avg": g["price"].mean() / 1000, "ours volume-weighted": weighted(g) / 1000}
            for y, g in df.groupby(fy) if y in METI_FY]
    out = pd.DataFrame(rows).set_index("FY")
    out["diff (simple)"] = out["ours simple avg"] - out["METI simple avg"]
    return out.round(2)


def australia() -> pd.DataFrame:
    df = aemo.load(sorted(aemo.RAW_DIR.glob("PRICE_AND_DEMAND_*.csv")))
    df["demand"] = df["demand"].clip(lower=0)  # as in the pipeline
    m = common.assign_month(df["interval_end"])
    df["fy"] = [f"{p.year}-{(p.year + 1) % 100:02d}" if p.month >= 7 else f"{p.year - 1}-{p.year % 100:02d}" for p in m]
    rows = []
    for (fy, region), g in df.groupby(["fy", "region"]):
        if fy in AER_FY and region in AER_FY[fy]:
            rows.append({"FY": fy, "region": region, "AER": AER_FY[fy][region], "ours": round(weighted(g), 1)})
    out = pd.DataFrame(rows)
    out["diff %"] = ((out["ours"] / out["AER"] - 1) * 100).round(1)
    q = common.assign_month(df["interval_end"]).dt.qyear.astype(str) + "Q" + common.assign_month(df["interval_end"]).dt.quarter.astype(str)
    qrows = [{"quarter": k, "region": r, "AER": AER_Q_2021_22[k][r], "ours": round(weighted(g), 1)}
             for (k, r), g in df.groupby([q, "region"]) if k in AER_Q_2021_22 and r in AER_Q_2021_22[k]]
    quarterly = pd.DataFrame(qrows)
    quarterly["diff %"] = ((quarterly["ours"] / quarterly["AER"] - 1) * 100).round(1)
    return out, quarterly


def california() -> pd.DataFrame:
    months = pd.period_range(caiso.FIRST_MONTH, max(f.stem.split("_")[1] for f in caiso.ARCHIVE_DIR.glob("load_*.csv")), freq="M")
    df = pd.concat(caiso.to_rows(caiso.fetch_month(m, "prices"), caiso.fetch_month(m, "load")) for m in months).dropna()
    df["demand"] = df["demand"].clip(lower=0)  # as in the pipeline
    m = common.assign_month(df["interval_end"])
    key = {k: (m.dt.qyear.astype(str) + "Q" + m.dt.quarter.astype(str) == k) if "Q" in k else (m.astype(str) == k) for k in DMM}
    out = pd.DataFrame([{"period": k, "DMM": v, "ours": round(weighted(df[key[k]]), 2)} for k, v in DMM.items()])
    out["diff"] = (out["ours"] - out["DMM"]).round(2)
    return out


if __name__ == "__main__":
    pd.set_option("display.width", 120)
    print("Japan, JPY/kWh by fiscal year\n", japan(), "\n")
    annual, quarterly = australia()
    print("Australia, AUD/MWh by financial year\n", annual.to_string(index=False), "\n")
    print("Australia, AUD/MWh by quarter in FY2021-22\n", quarterly.to_string(index=False), "\n")
    print("California (CAISO), USD/MWh\n", california().to_string(index=False))
