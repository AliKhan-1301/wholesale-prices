# Methodology

The goal is monthly wholesale (day-ahead or spot) electricity prices for markets outside Europe, built
with the same method and file layout as Ember's
[European Wholesale Electricity Price Data](https://ember-energy.org/data/european-wholesale-electricity-price-data/),
so the two can be read side by side.

## Shared method (all markets)

1. **Interval data.** Download each market's native price and demand series (5- to 60-minute intervals).
2. **Fill gaps.** Put each region on a complete interval grid and interpolate missing values linearly.
   The number of filled intervals per region-month is published in a validation file. The run fails if
   more than 1% of a region-month had to be filled.
3. **Validate.** The run stops on duplicate intervals, prices outside the market's legal floor and cap,
   or non-positive demand.
4. **Load-weight.** Monthly price = Σ(price × demand) / Σ(demand), per region and for the whole market.
   This is the average price paid for the energy actually consumed, not the average across hours.
5. **Convert to EUR.** Monthly prices in local currency are divided by the
   [ECB monthly average reference rate](https://data.ecb.europa.eu/data/datasets/EXR) for that month.
   This approximates hour-by-hour conversion; the error is small because exchange rates move far less
   within a month than power prices do.

## Australia (NEM)

| | |
|---|---|
| Source | AEMO aggregated price and demand data (public, one CSV per region per month) |
| Price | Regional reference price (RRP), AUD/MWh |
| Weight | TOTALDEMAND (MW), the region's operational demand |
| Regions | NSW1, QLD1, VIC1, SA1, TAS1 |
| Time | Interval-ending timestamps in AEST (UTC+10, no daylight saving) |

**Coverage.** The NEM covers the eastern and southern states. Western Australia (WEM) and the Northern
Territory are separate systems and are not included, so the national series is labelled
`Australia (NEM)`.

**Settlement change.** The NEM moved from 30-minute to 5-minute settlement on 1 October 2021. Gaps are
filled within each era separately so 30-minute data is never stretched onto a 5-minute grid. Both
eras give demand-weighted averages, so the series is comparable across the change.

**Negative demand.** Rooftop solar pushes South Australia's operational demand below zero around
midday on sunny days (first seen in November 2021, as low as −311 MW, 1,606 five-minute intervals by
November 2026). With no grid demand there is no consumption to weight by, so these intervals get
zero weight. They are listed per month in `australia_validation_negative_demand.csv`.

**Month boundaries.** Timestamps mark the end of each interval, so the interval ending 00:00 on the 1st
belongs to the previous month.

## Japan (JEPX)

| | |
|---|---|
| Source | JEPX day-ahead spot market summary, one CSV per fiscal year (April to March) |
| Price | System price (national) and 9 area prices, JPY/kWh, converted to JPY/MWh |
| Weight | Contracted volume (約定総量), kWh per 30-minute slot |
| Time | Time code 1 = 00:00–00:30 JST (UTC+9, no daylight saving); converted to interval-ending timestamps |
| Terms | © JEPX. Reuse permitted with the source credited ([disclaimer](https://www.jepx.jp/disclaimer/)) |

**National price.** The system price is JEPX's single-market price, calculated as if there were no
transmission limits between areas. It is the headline Japanese wholesale price and is used for the
national series. Area prices are published separately.

**Weighting differs from Ember's European method.** JEPX does not publish demand, so each slot is
weighted by the volume traded on JEPX instead of by load. Traded volume follows the daily demand shape
but is not the same thing. In practice the weighted average stays within about 1% of the simple average
in most months. Weighting by area demand from the 9 transmission operators is a planned improvement.

**Coverage.** The 9 mainland areas. Okinawa is not connected to JEPX and is not included.

## India (IEX day-ahead market, via CERC)

| | |
|---|---|
| Source | CERC Market Monitoring Cell monthly reports on the short-term electricity market (Excel), [cercind.gov.in](http://www.cercind.gov.in/report_MM-2026.html) |
| Price | IEX day-ahead **daily** weighted average price, INR/kWh, converted to INR/MWh |
| Weight | IEX day-ahead daily volume (MU) |
| Coverage | January 2023 onward (earlier reports are PDF only). CERC publishes with a lag of several months |

**Why not IEX directly.** IEX publishes 15-minute prices on its website, but its terms limit reuse
to personal, non-commercial purposes ("All rights reserved. Only correct quotation with attribution
is permitted"), and the site has no download API. CERC, the national electricity regulator, reports
the same market day by day in its monthly Excel reports, which is the source used here.

**Weighting.** CERC gives one volume-weighted price per day. The monthly price is the average of those
daily prices weighted by daily IEX volume. As with Japan, this is traded volume rather than load, and
the weighting is daily rather than per interval.

**Messy source files, and how they are handled.** Table numbers, titles and column layouts change from
report to report, so the parser finds tables by title pattern and columns by header text, not by
position. Each report is checked before it is used:
- exactly one day-ahead price table, covering one full calendar month
- exactly one volume table whose dates match the price table's dates. The November 2025 report also
  contains a leftover table from April 2023; matching on dates rather than titles keeps it out
- every day of every month present (no interpolation allowed)

**Cross-check.** IEX's monthly press releases quote an average day-ahead price that is 5–7% lower
than this series in the months checked (October 2025: ₹2.67/kWh from IEX vs ₹2.86/kWh here;
November 2025: ₹3.07 vs ₹3.22). The likely reason is that the press figure is a simple average across
time blocks, while CERC's daily prices are weighted by volume, which is higher in expensive peak blocks.
This explanation has not yet been confirmed with IEX or CERC.

**Terms.** No reuse terms were found on CERC's website. The reports are public documents of a statutory
regulator and are credited here; this should be confirmed before the dataset is published.

## Türkiye (EPİAŞ)

| | |
|---|---|
| Source | EPİAŞ Transparency Platform API (free account required) |
| Price | Day-ahead market clearing price (PTF), TRY/MWh, hourly |
| Weight | Real-time consumption, MWh, hourly, so this series is **load-weighted, like Ember's European data** |
| Time | Hour-starting timestamps in Türkiye time (UTC+3 all year since September 2016); converted to interval ends |
| Terms | All content and data may be reproduced and used with the source credited (EPİAŞ web service guide) |

**Built-in cross-check.** For every month, the simple average of the hourly prices must match the monthly
average EPİAŞ returns with the data (to within 0.01 TRY/MWh), or the run stops.

**Currency.** Prices are converted from TRY with the ECB monthly average rate, like every other market.
EPİAŞ also publishes EUR prices, converted hour by hour at the Central Bank of Türkiye rate. Comparing
the two is a useful check, because the lira lost value quickly over this period. Over the 95 months from
January 2019 to November 2026, this series is a median 0.3% below EPİAŞ's own EUR prices (weighted the
same way). The two differ by more than 1% in only five months. The largest gaps, June 2023 (−3.4%)
and November 2021 (−3.1%), are months when the lira fell sharply within the month, so a monthly
average rate cannot keep up with the hourly one.

## United States (California ISO)

| | |
|---|---|
| Source | CAISO OASIS API (public, no account) |
| Price | Day-ahead locational marginal price (LMP) at the four default load aggregation points (DLAPs): PG&E, SCE, SDG&E, VEA. USD/MWh, hourly |
| Weight | Actual hourly load of the matching transmission access charge (TAC) area, so this series is **load-weighted, like Ember's European data** |
| Time | UTC from the API, converted to Pacific Standard Time (UTC-8) all year, so daylight-saving changes create no repeated or missing hours. In summer, month boundaries fall one hour off local clock time |
| Terms | Materials may be used if notices are kept intact and the California ISO is credited (caiso.com terms of use) |

**Why CAISO and not EIA.** EIA's wholesale price file is ICE bilateral trading at eight hubs, for peak
hours only, with days missing when nothing traded. It cannot be load-weighted, and EIA republishes it
under a permission from ICE that does not extend to others. Day-ahead prices from the grid operators
are the like-for-like match with Ember's European data, which uses day-ahead auction prices.

**Coverage.** CAISO serves most of California and a small part of Nevada. The series is labelled
`United States (CAISO)`, as Australia's is `Australia (NEM)`. Texas has its own series (below); other US markets (PJM, MISO, SPP,
NYISO, ISO-NE) each publish their own data and are planned one by one. The Metropolitan Water District's
pumping load (about 0.5% of CAISO load) has no DLAP of its own and is left out of the weights.

**Negative load.** VEA, a small zone in southern Nevada, occasionally reports negative load when local
solar exceeds consumption (8 hours from October 2023 to November 2026). As in South Australia, those hours get zero weight
and are listed in `usa_caiso_validation_negative_demand.csv`.

**History.** OASIS keeps only about 39 months of prices (load goes back further), so the series starts in
October 2023, the first full month still available when it was built. Months drop out of OASIS as time
passes, so a trimmed copy of each month (the four prices and four loads used) is kept in
`data/archive/caiso/` and committed. The dataset can then always be rebuilt, and the series grows each month.

**API quirks.** OASIS rejects requests for 31 days even though its error message says 31 days are allowed,
so each month is downloaded in two parts. Requests less than about 5 seconds apart are refused.

## United States (ERCOT, Texas)

| | |
|---|---|
| Source | ERCOT Public API, document archive (free account: username, password and subscription key) |
| Price | Day-ahead settlement point price (NP4-190-CD) at the four main load zones: LZ_HOUSTON, LZ_NORTH, LZ_SOUTH, LZ_WEST. USD/MWh, hourly |
| Weight | Actual hourly load of the matching forecast zone (NP6-346-CD: Houston, North, South, West), so this series is **load-weighted** |
| Time | "Hour ending" in Texas local time, with a flag on the repeated autumn hour. Converted to Central Standard Time (UTC-6) all year |
| Terms | ERCOT publishes these reports as public market information |

**Why load zones and forecast zones.** ERCOT has one price per load zone and publishes actual load by
forecast zone and by weather zone, not by load zone. The four forecast zones cover the same areas as the
four main load zones. Four smaller load zones (Austin Energy, CPS Energy in San Antonio, LCRA and Rayburn)
have their own prices, but their load is counted inside the forecast zones, so they are weighted at the
price of the main zone around them. Their day-ahead prices are usually within a few dollars of it.

**Coverage.** ERCOT serves about 90% of Texas load. El Paso, the Panhandle and parts of East Texas are in
other markets. The series is labelled `United States (ERCOT)`.

**History and archive.** All files come from the API's document archive, one file per day. Prices are
posted the day before delivery and load the day after, so each month's request covers a few days either
side. If a day is reposted after a correction, the latest version is kept. As with CAISO, a trimmed copy
of each month is committed to `data/archive/ercot/`. Months before the archive's first file are skipped and
reported; a gap after that stops the run.

**Not tested against live data yet.** ercot.com blocks requests from outside the US, so the pipeline was
built from the API documentation and tested on synthetic data, including both daylight-saving days. Its first
real run is in GitHub Actions. Until that run is checked, the ERCOT series is not part of the dataset.

## Cross-checks against independent figures

`python -m checks.cross_check` recomputes these from the cached raw data. The published figures it compares
against are typed into the script, with their sources.

**Japan, against METI.** METI's market surveillance commission publishes the fiscal-year average JEPX system
price (simple average of all half-hours). Our simple average matches it to within 0.04 JPY/kWh in every year:

| Fiscal year (Apr-Mar) | METI | Ours, simple | Ours, volume-weighted |
|---|---|---|---|
| 2019 | 7.9 | 7.93 | 8.03 |
| 2020 | 11.2 | 11.21 | 11.47 |
| 2021 | 13.5 | 13.46 | 13.57 |
| 2022 | 20.4 | 20.41 | 20.73 |
| 2023 | 10.7 | 10.74 | 10.79 |

So the jump from about €60/MWh in mid-2021 to €130-200/MWh through 2022 is in the source data: the
system price rose by half in yen as LNG import prices soared after Russia invaded Ukraine. January 2021
(€490/MWh) is also real: a cold snap and LNG shortage pushed half-hourly prices up to 251 JPY/kWh.

**Australia, against the AER.** The AER publishes volume-weighted average spot prices by region. By financial
year, ours are 0-5% above the AER's, except FY2021-22, where they are 11-22% above. Quarter by quarter,
FY2021-22 agrees to within 1.5% outside South Australia, and weighting the AER's own four quarters by demand
reproduces our annual figures (NSW 159 vs our 160, QLD 201 vs 203). The gap is therefore in the AER's annual
series for that year, most likely in how it treats the market suspension of June 2022. South Australia runs
up to 7% above the AER in some quarters. Likely causes are the zero weight given to negative demand and the
AER using a different demand measure; this is not yet resolved.

**California, against CAISO's market monitor.** The Department of Market Monitoring (DMM) reports the
load-weighted day-ahead price across the four DLAPs, the same measure as ours:

| Period | DMM, USD/MWh | Ours |
|---|---|---|
| Q4 2024 | 44 | 43.6 |
| Q2 2025 | 29 | 28.0 |
| Q4 2025 | 42 | 41.0 |
| April 2026 | 13.80 | 13.68 |
| May 2026 | 14.98 | 15.12 |

Ours runs up to $1 lower in some quarters, possibly because DMM includes load our TAC-area weights leave out
(such as the Metropolitan Water District's pumping load).

Türkiye is checked against EPİAŞ's own monthly averages (see above). India has no independent monthly
series to check against beyond CERC itself. ERCOT has not been checked yet.

## Known limitations

- Spot prices are what generators receive on the spot market. They are not consumer prices, which add
  network charges, taxes and retail margins, and they do not reflect hedging.
- TOTALDEMAND is operational demand and excludes rooftop solar that is used on site, so midday weights
  are lower than total consumption.

## Planned markets

Other US grid operators: PJM, MISO, SPP, NYISO, ISO-NE.
For India, CEA's monthly market monitoring reports (PDF) are published sooner than CERC's and could close the lag.
Each source's terms are checked before its data is republished; if redistribution is not allowed,
only derived monthly averages are published.
