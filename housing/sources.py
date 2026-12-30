"""Every upstream file, described as data.

Adding a source means adding an entry here and a staging model in dbt. `select` runs in
DuckDB against the downloaded file (exposed as `src`, every column text) and keeps only the
California rows, so an 850 MB national file becomes a few MB of Parquet.
"""

from collections.abc import Callable
from dataclasses import dataclass
from datetime import date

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

    # For data split over many files, instead of `url`: given today's date, one entry per file
    # wanted. Each entry lists the names it may have, best first, and the first found is used.
    files: Callable[[date], list[list[str]]] | None = None
    # For files whose own header can't name the columns: what the header must start with, how
    # many lines it takes, and the names to use.
    header: str = ""
    header_lines: int = 0
    file_columns: tuple[str, ...] = ()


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


FIRST_YEAR = 2016  # the listings start in July 2016


def _permit_files(today: date) -> list[list[str]]:
    """One file per year: the final annual one, or the newest year-to-date one until it is out.

    The older monthly files cover only 18 of the 58 counties, which is why they are not used
    for past years.
    """
    base = f"{CENSUS}/econ/bps/County"

    def to_date(year: int, last_month: int) -> list[str]:
        return [f"{base}/co{year % 100:02}{month:02}y.txt" for month in range(last_month, 0, -1)]

    last = today.year - 1
    files = [[f"{base}/co{year}a.txt"] for year in range(FIRST_YEAR, last)]
    files.append([f"{base}/co{last}a.txt", *to_date(last, 12)])
    if today.month > 1:
        files.append(to_date(today.year, today.month - 1))
    return files


# Buildings, units and value for each size of building, then again for reported permits only.
_PERMIT_COLUMNS = ("survey_date", "state", "county", "region", "division", "name") + tuple(
    f"{measure}_{size}{suffix}"
    for suffix in ("", "_reported")
    for size in ("1", "2", "3_4", "5_plus")
    for measure in ("buildings", "units", "value")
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
    Source(
        name="building_permits",
        url="",
        files=_permit_files,
        header="Survey,FIPS,FIPS,Region,Division,County,,1-unit,,,2-units,,,3-4 units,,,5+ units",
        header_lines=3,  # the third is blank
        file_columns=_PERMIT_COLUMNS,
        # survey_date is a year (2025) for final figures, or a year and month (202611) for the
        # total from January through that month.
        select="""
            select survey_date, state || county as county_fips,
                   units_1, units_2, units_3_4, units_5_plus
            from src where state = '06'
        """,
        columns=("survey_date", "county_fips", "units_1", "units_2", "units_3_4", "units_5_plus"),
        min_rows=580,  # 58 counties for 10 years
        required=False,
    ),
)
