import pytest

from housing.sources import Source


@pytest.fixture
def source():
    return Source(
        name="prices",
        url="https://example.test/prices.csv",
        select="select zip, price from src where state = 'CA'",
        columns=("zip", "price"),
        min_rows=2,
    )


def create_marts(con):
    """Create the marts, empty, with the columns the dbt models produce."""
    con.execute("""
        create table dim_area (
            area_type text, area_id text, area_name text, county_fips text, county_name text,
            median_household_income int, income_is_capped boolean);
        create table fct_listings_monthly (
            area_type text, area_id text, month date, median_listing_price int,
            active_listings int, new_listings int, pending_listings int,
            price_reduced_listings int, median_days_on_market int,
            price_reduced_share double, pending_ratio double, price_per_sqft int,
            median_sqft int, price_mom double, price_yoy double, active_yoy double,
            is_low_volume boolean, heat_score double);
        create table fct_affordability_monthly (
            area_type text, area_id text, month date, median_listing_price int,
            mortgage_rate_pct double, monthly_payment int, income_needed int,
            median_household_income int, affordability_ratio double, monthly_rent int,
            payment_to_rent double);
        create table fct_building_permits_yearly (
            area_type text, area_id text, year int, through_month int, is_final boolean,
            single_family_units int, multifamily_units int, total_units int);
    """)
