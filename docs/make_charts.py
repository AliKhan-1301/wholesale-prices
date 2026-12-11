"""Draw the README charts from data/outputs. Usage: python -m docs.make_charts (needs matplotlib)."""
from pathlib import Path

import matplotlib.pyplot as plt
import pandas as pd

OUT = Path(__file__).resolve().parent
DATA = OUT.parent / "data" / "outputs"
# Fixed categorical order; colour follows the market in both charts.
MARKETS = {
    "Japan": ("japan", "#257de0"),
    "Australia (NEM)": ("australia", "#f47230"),
    "Türkiye": ("turkiye", "#00b894"),
    "India": ("india", "#f2a600"),
    "US (California)": ("usa_caiso", "#ee7fac"),
}
INK, INK2, GRID = "#1a1a1a", "#666666", "#e7e7e7"
plt.rcParams.update({"font.size": 10, "axes.edgecolor": GRID, "axes.labelcolor": INK2, "xtick.color": INK2,
                     "ytick.color": INK2, "axes.spines.top": False, "axes.spines.right": False})


def load(stem: str) -> pd.Series:
    df = pd.read_csv(DATA / f"{stem}_wholesale_monthly.csv", parse_dates=["Date"])
    return df.set_index("Date")["Price (EUR/MWhe)"]


def style(ax):
    ax.grid(axis="y", color=GRID, linewidth=0.8)
    ax.set_axisbelow(True)
    ax.tick_params(length=0)


def annual():
    fig, ax = plt.subplots(figsize=(8, 4.2), dpi=150)
    ends = []
    for name, (stem, colour) in MARKETS.items():
        s = load(stem)
        counts = s.groupby(s.index.year).count()
        y = s.groupby(s.index.year).mean()[counts >= 11]  # full years only (2026 runs to November)
        ax.plot(y.index, y.values, color=colour, linewidth=2, marker="o", markersize=4)
        ends.append([y.values[-1], name, colour, y.index[-1]])
    # Spread the end labels so they never overlap.
    ends.sort()
    for i in range(1, len(ends)):
        if ends[i][3] == ends[i - 1][3]:  # only labels ending in the same year can collide
            ends[i][0] = max(ends[i][0], ends[i - 1][0] + 9)
    for yv, name, colour, x in ends:
        ax.annotate(name, (x, yv), xytext=(8, 0), textcoords="offset points", va="center", color=INK, fontsize=9)
    style(ax)
    ax.set_xlim(2018.7, 2027.3)
    ax.set_xticks(range(2019, 2027), [*map(str, range(2019, 2026)), "2026\n(Jan-Nov)"])
    ax.set_ylim(0, None)
    ax.set_ylabel("EUR/MWh")
    ax.set_title("Annual average wholesale price", loc="left", color=INK, fontsize=12)
    fig.text(0.01, 0.01, "Load- or volume-weighted day-ahead prices. India from 2023 (to Mar 2026), California from 2024.",
             color=INK2, fontsize=8)
    fig.tight_layout(rect=(0, 0.03, 1, 1))
    fig.savefig(OUT / "annual_prices.png")


def monthly():
    fig, axes = plt.subplots(1, len(MARKETS), figsize=(11, 2.8), dpi=150, sharey=True)
    cap = 250
    for ax, (name, (stem, colour)) in zip(axes, MARKETS.items()):
        s = load(stem)
        ax.plot(s.index, s.clip(upper=cap).values, color=colour, linewidth=1.5)
        if s.max() > cap:  # the off-scale peak is named, not hidden
            ax.annotate(f"{s.idxmax():%b %Y}: €{s.max():.0f}", (s.idxmax(), cap), xytext=(4, -2),
                        textcoords="offset points", fontsize=7.5, color=INK, va="top")
        style(ax)
        ax.set_title(name, loc="left", color=INK, fontsize=10)
        ax.set_xlim(pd.Timestamp("2019-01-01"), pd.Timestamp("2026-12-31"))
        ax.set_xticks([pd.Timestamp(f"{y}-01-01") for y in (2020, 2022, 2024, 2026)], ["2020", "2022", "2024", "2026"])
    axes[0].set_ylim(0, cap)
    axes[0].set_ylabel("EUR/MWh")
    fig.suptitle("Monthly wholesale price", x=0.01, ha="left", color=INK, fontsize=12)
    fig.tight_layout()
    fig.savefig(OUT / "monthly_prices.png")


if __name__ == "__main__":
    annual()
    monthly()
