# How AI tools were used

This project was built with Claude Code. Every number it publishes is checked by code (tests and
validation rules) or by hand against an independent source. Nothing goes out on the model's word.

## Where AI helped

| Task | What the AI did | How it was checked |
|---|---|---|
| Source research | Found which non-European markets publish free interval prices, and confirmed that Ember's wholesale price dataset covers Europe only | Opened each source and checked the file format and licence by hand |
| Pipeline scaffold | Wrote the first version of `pipelines/common.py` and `pipelines/aemo.py` | Unit tests for month boundaries, load weighting and gap filling; read every line before keeping it |
| Edge cases | Pointed out that AEMO timestamps mark the end of each interval, and that the NEM moved from 30- to 5-minute settlement in Oct 2021 | Checked the first and last rows of raw files on both sides of the change |

## Checks that caught problems

- **Negative demand in South Australia.** The validation rule "demand must be positive" stopped the
  full Australia run: rooftop solar pushes South Australia's operational demand below zero at midday
  (1,606 five-minute intervals since Nov 2021). The fix was a method decision, not a code tweak: those
  intervals now get zero weight, and they are listed in a validation file.
- **A mislabelled table in a government report.** CERC's November 2025 report contains a leftover
  volume table from April 2023 under an almost identical title. Picking tables by title alone would
  have mixed two different months. The parser now uses the volume table whose dates match the price
  table, and a test covers it.
- **A failed run that looked successful.** The AI ran the pipeline as `python ... | tail`, which hides
  the exit code, and the run was briefly reported as finished when it had failed. Runs now use
  `set -o pipefail`, and success is judged from the output files, not the exit message.

<!-- Add your own: one concrete example is worth more than a list of rules. -->
- **IEX's terms of use.** The AI flagged that IEX limits reuse to personal, non-commercial purposes
  before any India code was written, so the India series is built from CERC's regulator reports instead.
- **The obvious US source was the wrong one.** The plan said "US (EIA)". Opening EIA's file showed ICE
  bilateral trades at eight hubs, peak hours only, with whole days missing. That can't be load-weighted
  and isn't comparable with Ember's day-ahead data, so the US series uses CAISO's day-ahead prices instead.
- **A data source that forgets.** The first full CAISO run failed on January 2019 with "no data". OASIS
  keeps only about 39 months of prices. Without an archive, the monthly GitHub job would have quietly lost
  each old month as it dropped out, so a trimmed copy of every month is now kept in git.
- **A data source I couldn't reach.** ercot.com blocks requests from outside the US. Instead of trying
  to get around the block, the ERCOT pipeline was written from the API documentation, tested on synthetic
  data (including the 23- and 25-hour daylight-saving days), and left to run first in GitHub Actions,
  which runs on US servers. The series is marked as unverified until that run is checked.

## Rules I follow

- Treat AI-written code as a draft from a new colleague: read it, test it, then keep it.
- Validation rules come from the source's own documentation (price floor and cap, interval length),
  not from the model.
- Every headline figure is compared with an independent published figure before it is used.
