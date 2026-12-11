# Wholesale electricity prices outside Europe

Open monthly wholesale electricity prices for markets that Ember's
[European Wholesale Electricity Price Data](https://ember-energy.org/data/european-wholesale-electricity-price-data/)
does not cover. The method and file layout match Ember's, so the outputs can sit next to the European
file.

| Market | Source | From | Status |
|---|---|---|---|
| Australia (NEM) | AEMO | 2019 | ✅ |
| Japan | JEPX | 2019 | ✅ |
| India | CERC reports on IEX | 2023 | ✅ to March 2026 (see below) |
| Türkiye | EPİAŞ | 2019 | ✅ (needs a free EPİAŞ account) |
| United States (CAISO) | California ISO OASIS | Oct 2023 | ✅ |
| United States (ERCOT) | ERCOT Public API | 2019 (to be confirmed) | 🟡 built and tested offline; first real run is in GitHub Actions (needs a free ERCOT API account) |

## What the data shows

![Annual average wholesale price by market, 2019-2026](docs/annual_prices.png)

- **2022 was the shock year everywhere with a gas link.** Japan, Türkiye and Australia all peaked in 2022, at
  3 to 4 times their 2020 level, as LNG and coal prices rose after Russia invaded Ukraine.
- **Japan has not come back down.** It is the most expensive market here in every year, and prices have risen
  through 2026: the system price climbed from 10.5 JPY/kWh in February to 28.9 in November, JEPX's highest
  monthly average since January 2021.
- **India and California have fallen steadily** since 2023, and California is the cheapest market in the set,
  with solar pushing spring prices close to zero.

![Monthly wholesale price by market, 2019-2026](docs/monthly_prices.png)

Monthly prices show the one-off spikes that annual averages hide: Japan's January 2021 cold snap
(€490/MWh) and Australia's June-July 2022 crisis, when AEMO suspended the market (€264/MWh in July). Each
market's figures are cross-checked against independent published averages in
[METHODOLOGY.md](METHODOLOGY.md#cross-checks-against-independent-figures). Charts: `python -m docs.make_charts`.

**Why India stops in March 2026.** The India series is built from CERC's monthly market monitoring
reports, and CERC publishes each one several months after the month it covers. In December 2026 the latest
report on CERC's site is for March 2026. The series extends automatically as new reports appear.

## Outputs (`data/outputs/`)

- `australia_wholesale_monthly.csv`: national, EUR/MWh, Ember's columns (`Country, ISO3 Code, Date, Price (EUR/MWhe)`)
- `australia_wholesale_monthly_by_region.csv`: per NEM region, AUD/MWh
- `australia_validation_filled_intervals.csv`: intervals that had to be interpolated, per region-month
- `australia_validation_negative_demand.csv`: intervals given zero weight because demand was below zero
- `japan_wholesale_monthly.csv`: JEPX system price, EUR/MWh, Ember's columns
- `japan_wholesale_monthly_by_area.csv`: per JEPX area, JPY/MWh
- `japan_validation_filled_intervals.csv`: intervals that had to be interpolated
- `india_wholesale_monthly.csv`: IEX day-ahead price, EUR/MWh, Ember's columns
- `turkiye_wholesale_monthly.csv`: load-weighted day-ahead price, EUR/MWh, Ember's columns
- `usa_caiso_wholesale_monthly.csv`: load-weighted day-ahead price, EUR/MWh, Ember's columns
- `usa_caiso_wholesale_monthly_by_region.csv`: per load zone (PG&E, SCE, SDG&E, VEA), USD/MWh
- `usa_caiso_validation_*.csv`: interpolated hours, and hours given zero weight because load was below zero
- `usa_ercot_wholesale_monthly.csv`, `usa_ercot_wholesale_monthly_by_region.csv` (Houston, North, South, West, USD/MWh), `usa_ercot_validation_filled_intervals.csv`: the same for Texas

## Run it

```
pip install -r requirements.txt
pytest -q
python -m pipelines.aemo --start 2019-01
python -m pipelines.jepx --start 2019-01
python -m pipelines.cerc
python -m pipelines.epias   # needs EPIAS_USERNAME and EPIAS_PASSWORD set
python -m pipelines.caiso   # about 15 minutes; past months are read from data/archive/caiso
python -m checks.cross_check   # compare with METI, AER and CAISO's market monitor
python -m pipelines.ercot   # needs ERCOT_USERNAME, ERCOT_PASSWORD, ERCOT_SUBSCRIPTION_KEY; US IP addresses only
```

Raw files are cached in `data/raw/` (not committed). A GitHub Action refreshes the outputs each month.

See [METHODOLOGY.md](METHODOLOGY.md) for how prices are built and checked, and
[AI_USAGE.md](AI_USAGE.md) for how AI tools were used and verified.

Licence: code under [MIT](LICENSE). The data comes from AEMO, JEPX, CERC, EPİAŞ, California ISO, ERCOT and the ECB, keeps each source's own terms, and should be credited to the source; see [DATA_LICENSE.md](DATA_LICENSE.md). AEMO's and CERC's terms for republishing derived data are still being confirmed.
