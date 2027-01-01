# California housing pipeline

[![CI](https://github.com/ArjunRavish/ca-housing-pipeline/actions/workflows/ci.yml/badge.svg)](https://github.com/ArjunRavish/ca-housing-pipeline/actions/workflows/ci.yml)

A data pipeline that tracks the California housing market for the state, all 58 counties and
about 1,700 ZIP codes, every month since July 2016. It checks its sources daily, tests the data
before publishing it, and serves a dashboard from Postgres.

![Dashboard](docs/dashboard.png)

**What it shows, November 2026:** buying the median listing in California ($699,950) takes a
household income of about $181,000. The median household earns about $99,000. In none of the 58
counties can the median household afford the median listing.

## How it works

```mermaid
flowchart LR
    A[Realtor.com<br>FRED<br>Census<br>Zillow] -->|download only if changed| B[Raw Parquet<br>one file per version]
    B --> C[DuckDB + dbt<br>models and tests]
    C -->|only if every test passes| D[(Postgres)]
    D --> E[Streamlit dashboard]
    F[GitHub Actions<br>daily] -.-> A
```

| Step | Code | What it does |
|---|---|---|
| Extract | `housing/extract.py` | Streams each file, retries failures, and refuses files with missing columns or too few rows |
| Transform | `dbt/` | Types, cleans and joins the data, then runs 15 data tests and 7 unit tests |
| Publish | `housing/publish.py` | Writes only the rows that changed, in one transaction |
| Serve | `dashboard/` | Map, county comparison, new homes permitted, ZIP code search and pipeline history |

## Numbers

Measured on a 4-core machine with a local Postgres.

| | |
|---|---|
| Rows read on a full run | 4.6 million, from 1 GB of files |
| Rows published | 419,546 |
| Full run on a clean machine | 2 min 16 s, mostly downloading |
| Run when nothing has changed | 7 s |

## Design decisions

- **Skip work when nothing changed.** Each request sends the ETag from the last publish, so an
  unchanged 850 MB file costs one small request. Files without an ETag are compared by hash.
- **Never replace good data with bad.** A failed test stops the publish. If a source goes down
  after it has been published once, the run fails instead of blanking its columns.
- **Notice silence.** A source that stops updating raises no error, so every run fails if the
  newest listings are more than two months old. Fresh data from the other sources still goes out.
- **Keep what the publisher changes.** Realtor.com can restate past months. When a value changes,
  `ops.listing_revisions` keeps the old and the new one.
- **Check against the publisher.** Year-over-year price change is calculated here from price
  levels, and a test compares every value with the one Realtor.com publishes.
- **Reject rows visibly.** Rows that fail a check go to `quarantined_listings` with a reason.
  There are 53 now, all ZIP codes with no price that month.
- **DuckDB to transform, Postgres to serve.** The transform scans whole tables, which suits a
  columnar engine that needs no server. The dashboard makes small indexed reads.

## Limits

- Prices are asking prices, not sale prices.
- Affordability assumes 20% down, a 30-year fixed loan, 1.25% a year for property tax and
  insurance, and 30% of income spent on housing. Change these in `dbt/dbt_project.yml`.
- Income is the Census 2020-2024 estimate, used for every month. The Census gives no exact
  figure above $250,000 or below $2,500, so the 17 ZIP codes affected have no affordability ratio.
- The heat score describes the current market. It does not predict prices: its correlation with
  price change over the next 3, 6 and 12 months is between -0.03 and 0.02.
- A building permit is a plan to build, not a finished home. Some local offices do not report:
  Mendocino County drops from 187 homes in 2021 to fewer than 20 a year in 2022 through 2025,
  which looks like missing reports, not a real collapse.
- ZIP codes that cross county lines are assigned to the county with most of their land.

## Run it

With Docker, one command starts Postgres, fills it, and then opens the dashboard at
<http://localhost:8501>. The first start downloads 1 GB and takes a few minutes.

```bash
docker compose up
```

Without Docker, it needs Python 3.11 or later:

```bash
pip install -e '.[dev,dashboard]'
housing run                          # download, build and test
streamlit run dashboard/app.py
```

Here, without `DATABASE_URL`, everything stays in `data/warehouse.duckdb`. Set it to a Postgres
connection string to publish there:

```bash
export DATABASE_URL=postgresql://user:password@host/database
housing run
```

Tests: `pytest`. The publish tests need an empty database in `TEST_DATABASE_URL`, and delete the
`marts` and `ops` schemas in it.

## Deploy

1. Create a Postgres database, for example on Neon. The published data takes about 100 MB.
2. In the GitHub repository, add its connection string as an Actions secret named `DATABASE_URL`.
3. Run the **Refresh data** workflow once. After that it runs daily. If a run fails, it opens a
   GitHub issue, and closes it when a later run works.
4. On Streamlit Community Cloud, deploy `dashboard/app.py` and add `DATABASE_URL` to its secrets.

If a file really does shrink by more than 10%, the run refuses it. Check the source, then delete
its row from `ops.source_versions` to accept the new size.

## Sources

[Realtor.com residential listings](https://www.realtor.com/research/data/) ·
[Freddie Mac 30-year mortgage rate, via FRED](https://fred.stlouisfed.org/series/MORTGAGE30US) ·
[US Census Bureau ACS 5-year, table B19013](https://www.census.gov/programs-surveys/acs) ·
[US Census Bureau building permits](https://www.census.gov/construction/bps/) ·
[Zillow Observed Rent Index](https://www.zillow.com/research/data/) ·
County shapes from [us-atlas](https://github.com/topojson/us-atlas) (ISC license)
