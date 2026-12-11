# German electricity data pipeline

This project loads public German electricity and weather data, models it in a
tested star schema, blocks bad runs with a quality gate, and publishes a
one-page dashboard.

It uses electricity data from SMARD (Bundesnetzagentur) and weather data from
Open-Meteo. It runs on a laptop. No cloud account and no API key are needed.

The main point of the project is time zones. SMARD publishes German local
time. Open-Meteo publishes UTC. If you join them carelessly, the daylight
saving changes in March and October quietly corrupt your data. This pipeline
stores everything in UTC and proves, with a test, that every local day has
the right number of hours.

![Dashboard](docs/dashboard.png)

## Run it

With [uv](https://docs.astral.sh/uv/) installed:

```bash
make run
```

That one command downloads the data, builds the warehouse, runs every test,
runs the quality gate, and writes `output/dashboard.html`. Open that file in a
browser. No server is needed.

Other ways to run it:

```bash
# Docker: writes data/ and output/ into this folder
make docker

# pip instead of uv
python -m venv .venv && . .venv/bin/activate
pip install -r requirements.txt && pip install -e . --no-deps
make run
```

Useful commands:

| Command | What it does |
|---|---|
| `make test` | pytest (parsers, clients, gate logic, and the CSV path end to end through dbt) |
| `make lint` | ruff |
| `make dst-demo` | Shows what naive local-time handling does to the real data (see below) |
| `de-power run --start 2026-10-01 --end 2026-10-31` | Another window, in German local days |
| `de-power run --no-smard-api` | Use only SMARD CSV files from `data/raw/smard/` |

The default window is 1 January to 10 December 2026 in German local days. It
contains both 2026 DST changes. The first run downloads about 650 small JSON
files from SMARD. Later runs reuse a local cache for weeks that are complete.

## What it does

```
SMARD chart_data JSON ─┐
SMARD CSV downloads ───┼─> Python ingestion ─> DuckDB raw ─> dbt ─> quality gate ─> dashboard
Open-Meteo API ────────┘                                       │          │
                                                          dbt tests   exits 1 on a breach,
                                                                      and nothing is published
```

1. **Ingest** (`src/de_power/`). Download SMARD and Open-Meteo data, parse any
   SMARD CSV files, and load everything into the `raw` schema of a DuckDB file.
   Raw tables have fixed column types and are replaced on every run.
2. **Transform** (`dbt/`). `dbt seed`, `dbt run`, then `dbt test`.
3. **Gate** (`src/de_power/quality_gate.py`). Read the dbt test results and the
   quality metrics. Write `output/quality_report.json`. Exit 1 if any threshold
   is breached.
4. **Publish** (`src/de_power/dashboard.py`). Write the dashboard. It refuses to
   run if the last gate failed.

Why `dbt run` then `dbt test`, and not `dbt build`? `dbt build` skips models
downstream of a failing test. That would skip the quality model too, and a
failing run could not explain itself. Here every model is built and every
test runs. The gate is the single place that decides whether to publish.

## Architecture and layer boundaries

| Layer | Schema | Rule | Models |
|---|---|---|---|
| Raw | `raw` | Exactly what ingestion produced. Fixed DDL. | 5 tables |
| Staging | `staging` | One model per raw source. Types and names only. No business logic. | `stg_smard__api_intervals`, `stg_smard__csv_intervals`, `stg_open_meteo__hourly`, `stg_pipeline__window`, `stg_pipeline__ingest_log` |
| Intermediate | `intermediate` | Time zone normalisation, resolution alignment, unions, dedup. | `int_smard__csv_localized`, `int_smard__intervals`, `int_smard__hourly`, `int_open_meteo__hourly_aligned`, `int_pipeline__window` |
| Marts | `marts` | Star schema, hourly grain, UTC keys. | `fct_electricity_hourly`, `fct_day_ahead_price_hourly`, `dim_time`, `dim_energy_source`, `dim_region`, `mart_wind_weather_hourly` |
| Quality | `quality` | Metrics for the gate and the dashboard. | `qa_series_metrics` |

### The star schema

- `fct_electricity_hourly`: one row per UTC hour, region and energy source.
  Generation by source and total consumption (grid load), in MWh.
- `fct_day_ahead_price_hourly`: one row per UTC hour and bidding zone, in
  EUR/MWh. Kept apart from the energy fact because the unit and the
  aggregation differ.
- `dim_time`: one row per UTC hour. `hour_utc` is the key. Local time columns
  are for display.
- `dim_energy_source`: SMARD's sources, with category and flags. Grid load is
  a member with category `load`, so consumption fits the same fact table.
- `dim_region`: `DE` (Germany) and `DE-LU` (the day-ahead bidding zone
  Germany shares with Luxembourg).
- `mart_wind_weather_hourly`: wind and solar generation next to weather, for
  looking at wind generation against wind speed.

## The DST problem, and how this pipeline handles it

Germany uses CET (UTC+1) in winter and CEST (UTC+2) in summer.

- On the last Sunday of March, clocks jump from 02:00 to 03:00. That local day
  has 23 hours. The time 02:30 does not exist.
- On the last Sunday of October, clocks go back from 03:00 to 02:00. That
  local day has 25 hours. The time 02:30 happens twice.

SMARD publishes local time. Open-Meteo publishes UTC. If you key data on
local wall-clock time, October's repeated hour collides with itself and
March's missing hour appears as a gap or a phantom row. A year then has
8,759 or 8,761 rows instead of 8,760. That looks fine, so nobody notices.

### What naive handling does to the real data

`make dst-demo` runs three common naive approaches against the real 2026 data
in the warehouse. Output from the run on 11 December 2026, for onshore wind:

```
local_date  correct_rows  correct_mwh  naive_a_rows  naive_a_mwh  naive_b_rows  naive_b_mwh  naive_c_rows  naive_c_empty_rows
2026-03-29            23     319514.0            23     319514.0            23     319514.0            24                   1
2026-10-25            25    1019966.0            24    1019966.0            27    1101775.0            25                   0
```

- **Naive A**, aggregating quarter-hours on local time: October has 24 rows.
  The two 02:00 hours are merged into one hour with double the energy. The
  daily total still looks right.
- **Naive B**, joining generation to weather on the local hour: October has 27
  rows. Two rows at 02:00 meet two rows at 02:00 and make four. The day's wind
  energy is overstated by 81,809 MWh, about 8%.
- **Naive C**, a calendar of 24 local hours per day: March gets a phantom
  02:00 row with no data.

Over the whole window there are 8,256 UTC hours but only 8,255 distinct local
wall-clock hours.

### What the pipeline does instead

1. **Everything is stored and joined in UTC.** Every timestamp column holding
   UTC ends in `_utc`. Local time exists only as presentation columns
   (`hour_local`, `hour_label_local`, `local_date`) in `dim_time`.
2. **The SMARD JSON path has no ambiguity.** Its timestamps are epoch
   milliseconds, which are absolute instants.
3. **The SMARD CSV path is resolved explicitly** in
   `int_smard__csv_localized`. For each local time there are two candidate
   instants: `local - 2h` (CEST) and `local - 1h` (CET). A candidate is valid
   if converting it back gives the same local time. If both are valid (October),
   the first occurrence in the file is CEST and the second is CET. If neither is
   valid (March 02:xx), the instant is NULL and a `not_null` test fails the
   run. Nothing is guessed.
4. **Aggregation to hours truncates UTC, not local time.** German offsets are
   whole hours, so this is safe. Truncating local time would merge the October
   hours.
5. **The window is defined in local days.** A window of UTC days would make the
   first and last local day partial, and the hour-count rule could not hold.
6. **The session time zone is pinned to UTC** in the dbt profile and in Python,
   so the machine's time zone never leaks into a conversion.

### The test

`dbt/tests/generic/test_dst_hour_count.sql` is the most important file in the
repository. It checks that every German local calendar day in the window has
exactly 24 hourly rows, except the last Sunday of March (23) and the last
Sunday of October (25).

- It counts rows per local day and per group, for example per energy source.
  One broken series cannot hide behind the others.
- The expected count comes from the EU calendar rule (Directive 2000/84/EC),
  not from the time zone database the models use. If the conversion and the
  rule disagree, the test fails.
- Days with no rows at all fail. Rows outside the window fail.

It runs on `dim_time`, on the electricity fact (per source, separately for
generation and consumption), on the price fact, on the aligned weather (per
location), and on the wind-weather mart. Each of the naive results above
(24, 27 or 25 rows on 25 October; 24 rows on 29 March) differs from the
expected count, so the test would fail on any of them.

dbt unit tests pin the CSV logic down with hand-written rows: the repeated
October hour maps to 00:00 and 01:00 UTC in file order, and a March 02:00 row
gets a NULL instant. When I swapped the CEST and CET order in the model on
purpose, the October unit test failed.

## Resolution: why hourly, and where

SMARD's generation, consumption and price series are quarter-hourly. Since
1 October 2025 the day-ahead market also clears in quarter-hours. Open-Meteo
is hourly.

The marts are hourly. Going down to 15 minutes would mean inventing weather
values between hourly readings. Going up to hours loses nothing that the
weather side could use, and hourly is the grain most analysis of this data
uses. The aggregation happens in `int_smard__hourly`, after the time zone
step, on UTC timestamps:

- **Energy is summed.** SMARD's values are MWh per interval. I checked this
  once during development: for onshore wind over 24 to 26 October 2026, the
  sums of the quarter-hours matched SMARD's own hourly files to within 0.02 MWh.
  That check is not part of the automated tests.
- **Price is the simple mean** of the four quarter-hour prices. A
  volume-weighted mean would be better, but SMARD does not publish volumes.
- **An hour gets a value only if all its intervals have values.** A partial
  sum would understate energy without any warning.

Weather needs its own alignment (`int_open_meteo__hourly_aligned`). A SMARD
hour is the interval [H, H+1h). According to Open-Meteo's documentation, wind
speed and temperature are instantaneous, while shortwave radiation is the mean
of the preceding hour. So for [H, H+1h), wind and temperature are the mean of
the readings at H and H+1h, and radiation is the reading stamped H+1h. Joining
everything on H would shift solar radiation by one hour.

## Data sources

### SMARD (Bundesnetzagentur)

Electricity data: **Bundesnetzagentur | SMARD.de**, licensed under
[CC BY 4.0](https://creativecommons.org/licenses/by/4.0/).

Series used: generation by source (lignite, hard coal, natural gas, other
conventional, wind onshore, wind offshore, solar, biomass, hydro, other
renewable, pumped storage), grid load (consumption), and the DE-LU day-ahead
price. Nuclear is in the source dimension but not downloaded: Germany's last
reactors closed on 15 April 2023 and SMARD has no files for it after that.

SMARD has no documented public API. This project reads data two ways:

1. **chart_data JSON (default).** The smard.de chart pages load static JSON
   files from `https://www.smard.de/app/chart_data/...`. The client in
   `src/de_power/smard_api.py` reads the same files. These URLs are not a
   published contract and could change.
2. **Manual CSV downloads.** Download CSV files from the SMARD download centre
   and put them in `data/raw/smard/`. Steps are in
   [`data/raw/smard/README.md`](data/raw/smard/README.md). If both paths cover
   an hour, a complete hour wins over an incomplete one, then JSON wins over CSV.

The CSV export is German-formatted, and naive parsing gives wrong numbers with
no error. The parser (`src/de_power/smard_csv.py`) handles:

| Trap | Example | Naive result | Parser result |
|---|---|---|---|
| Thousands separator `.` | `1.234` | 1.234 | 1234.0 |
| Decimal comma | `5,5` | text | 5.5 |
| Missing marker | `-` | text or NaN by accident | NULL |
| Negative number | `-5,23` | confused with missing | -5.23 |
| Day-first dates | `03.04.2026` | possibly 4 March | 3 April |
| Repeated October hour | `26.10.2025 02:00` twice | merged or deduplicated | both kept, in file order |
| UTF-8 byte order mark | first header | broken column name | stripped |

Anything that is not a well-formed German number raises an error instead of
being guessed. Unknown columns are skipped with a warning. The parser only
parses; it does not convert time zones. That happens in dbt.

### Open-Meteo

Weather data: **[Open-Meteo.com](https://open-meteo.com/)**, licensed under
CC BY 4.0. Hourly temperature at 2 m, wind speed at 100 m, and shortwave
radiation, for Husum (North Sea coast), Kassel (central Germany) and Munich
(southern Germany).

The client tries the historical archive API first. If that fails, it falls
back to the forecast API, which only serves about the last three months. The
endpoint used is stored on every row and shown on the dashboard. The run
described here used the archive for the whole window.

## Data quality

There are three layers of checks.

1. **dbt data tests** (72): `not_null`, `unique`, `accepted_values` and
   `relationships` throughout, plus custom tests:
   - `dst_hour_count`: the 24/23/25-hour rule above
   - `assert_no_impossible_negative_generation`: generation below zero for a
     source that cannot consume power
   - `value_in_range`: prices between -500 and 4,000 EUR/MWh, weather within
     physical limits, hourly energy below 200,000 MWh
   - `max_missing_hours`: no series may miss more than one consecutive hour
   - `aligned_to_minutes`, `unique_combination_of_columns`
2. **dbt unit tests** (4) for the CSV time zone logic, hourly aggregation and
   weather alignment.
3. **The quality gate.** Every test carries exactly one feed tag. The gate
   reports per feed: `smard_generation`, `smard_consumption`, `smard_price`,
   `open_meteo`, `smard_all` (structural checks across all SMARD series) and
   `cross` (dimensions and the time spine). An overall pass rate would hide
   which feed is broken. Thresholds are in
   [`config/quality_thresholds.yml`](config/quality_thresholds.yml). A test
   without a feed tag, stale test results, or a failed download also fail the
   gate.

### A real failure the gate caught

On the first full run, SMARD's quarter-hour price file had null values for
every interval of 21 November 2026, a 24-hour gap. The gate failed and named
the feed:

```
QUALITY GATE
feed                   tests  pass % series  min compl. %  status
smard_generation           4   100.0     11       100.000  PASS
smard_consumption          3   100.0      1       100.000  PASS
smard_price                9    88.9      1        99.709  FAIL
    breach: 1 failed test(s): max_missing_hours_smard_price
    breach: day_ahead_price: 24 consecutive missing hours > 1
open_meteo                17   100.0      3       100.000  PASS
smard_all                 21   100.0      0             -  PASS
cross                     18   100.0      0             -  PASS

GATE FAILED
```

I checked the raw JSON: the nulls are in SMARD's file, not caused by parsing.
The gap is now listed in
[`dbt/seeds/known_source_gaps.csv`](dbt/seeds/known_source_gaps.csv), with a
reason and a review date. The gap test treats those hours as accounted for.
The completeness figure does not: the price series still shows 99.709%, and
the hours stay NULL in the fact table. The dashboard lists every accepted
exception. Accepting a gap is a reviewed, versioned change, not a threshold
tweak.

### Result of the run on 11 December 2026

- 12 SMARD series, 8,256 hours each (344 local days, one 23-hour and one
  25-hour day). 11 series complete; the price series 99.709% complete.
- 3 weather locations, 8,256 hours each, complete, from the archive endpoint.
- `fct_electricity_hourly`: 99,072 rows. `fct_day_ahead_price_hourly`: 8,256.
  `mart_wind_weather_hourly`: 8,256. `dim_time`: 8,256.
- dbt: 76 of 76 tests passed. Gate: passed, with one accepted exception.
- pytest: 72 tests passed.

These numbers describe one run on one day. SMARD revises recent data, so a
later run can differ.

## Tests

```bash
make test   # pytest
make lint   # ruff check and format check
```

The pytest suite covers the CSV parser (number formats, dates, missing values,
negative prices, the repeated October hour, both header layouts, BOM), the
window logic, the SMARD and Open-Meteo clients (with fake HTTP sessions, no
network), the gate logic, the dashboard guard, consistency between the Python
catalogue and the dbt seeds, and one end-to-end test of the CSV path. That
test loads a fixture CSV covering 24 to 26 October 2025, runs dbt against a
temporary DuckDB file, and checks that 26 October has 25 hours and that its
two 02:00 hours land on 00:00 and 01:00 UTC.

All files in `tests/fixtures/` are hand-written fixtures, not real data. See
[`tests/fixtures/README.md`](tests/fixtures/README.md).

GitHub Actions (`.github/workflows/ci.yml`) runs ruff, `dbt parse` and pytest
on Python 3.11 and 3.12, installs from `requirements.txt` with pip, and builds
the Docker image. A second workflow (`pipeline.yml`) runs the live pipeline on
demand and weekly, and uploads the dashboard and quality report.

## Limitations

What this project does not do, and what I could not verify:

- **Local DuckDB, not a cloud warehouse.** The dbt models use DuckDB functions
  (`timezone`, `generate_series`, `strptime`). Moving to Snowflake or BigQuery
  would need those rewritten.
- **No orchestrator.** A Makefile and a small CLI run the steps in order. The
  scheduled GitHub workflow is not an orchestrator: there are no retries per
  step, no backfills and no alerting.
- **Full refresh only.** Raw tables are replaced on every run. There is no
  incremental loading and no history of SMARD's revisions.
- **SMARD's chart_data URLs are undocumented.** They work today and could
  change without notice.
- **The CSV path is tested only against fixtures.** I could not download a real
  CSV from SMARD's download centre from the environment this was built in (the
  download endpoint returned HTTP 404 to scripted requests). The header layouts are
  based on SMARD's published format. If a real file differs, the parser fails
  loudly rather than guessing, but it would still need a fix.
- **Open-Meteo rate limits.** During development the archive API returned
  "daily request limit exceeded" once, and the fallback to the forecast
  endpoint was used. A later run got the archive. The fallback covers only
  about three months and is model output, not reanalysis. I did not check how
  the archive fills the most recent days.
- **Weather is three points.** It is not an area-weighted average over
  Germany's wind and solar fleet. The wind-speed view is indicative only. The
  dashboard shows a correlation coefficient computed over the hours in the run;
  it is a description, not a model.
- **Hourly price is a simple mean** of quarter-hour prices, not volume-weighted.
- **The price range bounds** (-500 and 4,000 EUR/MWh) are what I understand the
  SDAC harmonised limits to be. I did not verify them against the current rules.
- **Thresholds are my choice.** 99% completeness per series and at most one
  consecutive missing hour are reasonable for this data, not a standard.
- **Accepted gaps are manual.** Someone has to review a gap and add it to the
  seed file.
- **Quarter-hour to hour consistency** with SMARD's own hourly files was
  checked once, by hand, for one series over three days. It is not automated.
- **CI is GitHub Actions only.** Both workflows have passed on GitHub's
  runners: CI (lint, tests on Python 3.11 and 3.12, pip install, Docker build)
  and one manual run of the live pipeline on 11 December 2026, which got the
  Open-Meteo archive and passed the gate. One successful run does not show
  how often Open-Meteo's shared rate limit will force the fallback there.
- **Docker.** The committed Dockerfile builds in CI. I ran the full pipeline
  inside the image only in my development environment, which sits behind a
  proxy and needed an extra certificate layer that is not in the committed
  Dockerfile. Running the committed image end to end has not been checked.
- **Dashboard.** Light theme only. It is about 5 MB because the charting
  library is inlined so the page works offline.

## Project layout

```
config/quality_thresholds.yml    gate thresholds per feed
data/raw/smard/                  put manual SMARD CSV downloads here
dbt/
  models/staging/                one model per raw source
  models/intermediate/           time zones, alignment, unit tests
  models/marts/                  star schema
  models/quality/                metrics for the gate
  seeds/                         series catalogue, dimensions, accepted gaps
  tests/generic/                 dst_hour_count, max_missing_hours, ...
  tests/singular/                negative generation check
src/de_power/
  smard_api.py, smard_csv.py     SMARD ingestion, two paths
  open_meteo.py                  weather ingestion with fallback
  ingest.py, load.py             raw layer
  quality_gate.py                the gate
  dashboard.py                   the HTML page
  dst_demo.py                    naive vs correct, on real data
tests/                           pytest, fixtures
```

## Licence

Code: MIT, see [LICENSE](LICENSE).

Data is not included in this repository. When you run the pipeline, the data
you download stays under its own licence:

- Electricity data: Bundesnetzagentur | SMARD.de, CC BY 4.0
- Weather data: Open-Meteo.com, CC BY 4.0
