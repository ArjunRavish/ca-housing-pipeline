"""Every upstream file, described as data.

Adding a source means adding an entry here and a staging model in dbt. `select` runs in
DuckDB against the downloaded file (exposed as `src`, every column text) and keeps only the
California rows, so an 850 MB national file becomes a few MB of Parquet.
"""

from dataclasses import dataclass

LISTING_METRICS = (
    "median_listing_price",
    "active_listing_count",
    "median_days_on_market",
    "new_listing_count",
    "price_reduced_count",
    "price_reduced_share",
    "pending_listing_count",
    "pending_ratio",
    "median_listing_price_per_square_foot",
    "median_square_feet",
    "total_listing_count",
    # Kept only to reconcile our own year-over-year calculation against the publisher's.
    "median_listing_price_yy",
)

REALTOR = "https://econdata.s3-us-west-2.amazonaws.com/Reports/Core"
ZILLOW = "https://files.zillowstatic.com/research/public_csvs"
CENSUS = "https://www2.census.gov"


@dataclass(frozen=True)
class Source:
    name: str
    url: str
    select: str
    columns: tuple[str, ...]  # columns `select` must return, in order
    min_rows: int  # fewer California rows than this means the file is broken
    delimiter: str = ","
    required: bool = True  # optional sources may fail without stopping the run


def _listings(level: str, key: str, name: str, where: str, min_rows: int) -> Source:
    columns = ("month_date_yyyymm", key, name, *LISTING_METRICS)
    return Source(
        name=f"listings_{level.lower()}",
        url=f"{REALTOR}/RDC_Inventory_Core_Metrics_{level}_History.csv",
        select=f"select {', '.join(columns)} from src where {where}",
        columns=columns,
        min_rows=min_rows,
    )


def _rents(level: str, key_sql: str, min_rows: int) -> Source:
    # Zillow publishes one column per month; unpivot to one row per area and month.
    return Source(
        name=f"rents_{level.lower()}",
        url=f"{ZILLOW}/zori/{level}_zori_uc_sfrcondomfr_sm_month.csv",
        select=f"""
            select {key_sql} as area_id, month_end, rent
            from (unpivot (select * from src where "State" = 'CA')
                  on columns('^[0-9]{{4}}-[0-9]{{2}}-[0-9]{{2}}$')
                  into name month_end value rent)
        """,
        columns=("area_id", "month_end", "rent"),
        min_rows=min_rows,
        required=False,
    )


SOURCES: tuple[Source, ...] = (
    _listings("State", "state_id", "state", "state_id = 'CA'", 100),
    _listings("County", "county_fips", "county_name", "county_name ilike '%, ca'", 5_000),
    _listings("Zip", "postal_code", "zip_name", "zip_name ilike '%, ca'", 150_000),
    Source(
        name="mortgage_rates",
        url="https://fred.stlouisfed.org/graph/fredgraph.csv?id=MORTGAGE30US",
        select="select observation_date, MORTGAGE30US as rate_pct from src",
        columns=("observation_date", "rate_pct"),
        min_rows=2_000,
        required=False,
    ),
    Source(
        name="household_income",
        url=f"{CENSUS}/programs-surveys/acs/summary_file/2024/table-based-SF/data/5YRData/"
        "acsdt5y2024-b19013.dat",
        select="""
            select GEO_ID as geo_id, B19013_E001 as median_income from src
            where GEO_ID = '0400000US06' or GEO_ID like '0500000US06%'
               or regexp_matches(GEO_ID, '^860Z200US9[0-6]')
        """,
        columns=("geo_id", "median_income"),
        min_rows=1_500,
        delimiter="|",
        required=False,
    ),
    Source(
        name="zip_county",
        url=f"{CENSUS}/geo/docs/maps-data/data/rel2020/zcta520/tab20_zcta520_county20_natl.txt",
        select="""
            select GEOID_ZCTA5_20 as zip, GEOID_COUNTY_20 as county_fips,
                   AREALAND_PART as land_area
            from src where GEOID_COUNTY_20 like '06%' and GEOID_ZCTA5_20 is not null
        """,
        columns=("zip", "county_fips", "land_area"),
        min_rows=1_700,
        delimiter="|",
        required=False,
    ),
    _rents("County", '"StateCodeFIPS" || lpad("MunicipalCodeFIPS", 3, \'0\')', 1_000),
    _rents("Zip", '"RegionName"', 10_000),
)
