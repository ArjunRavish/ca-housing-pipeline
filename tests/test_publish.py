"""Publishing against a real Postgres. Set TEST_DATABASE_URL to an empty database to run."""

import os
from datetime import date

import duckdb
import psycopg
import pytest
from conftest import create_marts

from housing.config import Settings
from housing.extract import RawVersion
from housing.publish import publish, published_versions

URL = os.environ.get("TEST_DATABASE_URL")
pytestmark = pytest.mark.skipif(not URL, reason="TEST_DATABASE_URL is not set")

VERSIONS = {
    "listings": RawVersion("listings", "v1", '"e1"', "2026-01-01T00:00:00+00:00", 9, 9, 9, "x"),
    "rents": None,
}
JAN, FEB = date(2026, 1, 1), date(2026, 2, 1)


@pytest.fixture
def settings(tmp_path):
    with psycopg.connect(URL) as con:
        con.execute("drop schema if exists marts, ops cascade")
    return Settings(tmp_path, URL)


def warehouse(settings, prices):
    """Write a small DuckDB warehouse holding one county with these {month: price}."""
    settings.warehouse.unlink(missing_ok=True)
    with duckdb.connect(str(settings.warehouse)) as con:
        create_marts(con)
        con.execute("""
            insert into dim_area values
                ('county', '06037', 'Los Angeles', '06037', 'Los Angeles', 90000, false)
        """)
        for month, price in prices.items():
            con.execute(
                "insert into fct_listings_monthly by name select 'county' area_type, "
                "'06037' area_id, ?::date as month, ?::int median_listing_price, "
                "false is_low_volume",
                [month, price],
            )


def counts(result):
    return result.inserted, result.updated, result.deleted, result.revisions


def query(statement):
    with psycopg.connect(URL) as con:
        return con.execute(statement).fetchall()


def test_publishing_twice_changes_nothing(settings):
    warehouse(settings, {JAN: 100, FEB: 110})
    assert counts(publish(settings, VERSIONS, 1.0)) == (3, 0, 0, 0)
    assert counts(publish(settings, VERSIONS, 1.0)) == (0, 0, 0, 0)
    assert query("select degraded from ops.pipeline_runs limit 1") == [(["rents"],)]
    assert published_versions(settings)["listings"].etag == '"e1"'


def test_database_from_before_a_column_was_added_is_upgraded(settings):
    warehouse(settings, {JAN: 100})
    publish(settings, VERSIONS, 1.0)
    with psycopg.connect(URL) as con:
        con.execute("alter table marts.dim_area drop column income_is_capped")
    publish(settings, VERSIONS, 1.0)
    assert query("select income_is_capped from marts.dim_area") == [(False,)]


def test_restated_month_is_updated_and_recorded(settings):
    warehouse(settings, {JAN: 100, FEB: 110})
    publish(settings, VERSIONS, 1.0)
    warehouse(settings, {JAN: 105, FEB: 110})
    assert counts(publish(settings, VERSIONS, 1.0)) == (0, 1, 0, 1)
    assert query("select month, metric, old_value, new_value from ops.listing_revisions") == [
        (JAN, "median_listing_price", 100.0, 105.0)
    ]


def test_final_permits_replace_the_part_year(settings):
    def permits(through_month, is_final, units):
        warehouse(settings, {})
        with duckdb.connect(str(settings.warehouse)) as con:
            con.execute(
                "insert into fct_building_permits_yearly "
                "values ('county', '06037', 2026, $1, $2, $3, 0, $3)",
                [through_month, is_final, units],
            )
        return counts(publish(settings, VERSIONS, 1.0))

    assert permits(11, False, 90) == (2, 0, 0, 0)
    assert permits(12, True, 100) == (0, 1, 0, 0)
    assert query(
        "select year, through_month, is_final, total_units from marts.fct_building_permits_yearly"
    ) == [(2026, 12, True, 100)]


def test_dropped_month_is_deleted(settings):
    warehouse(settings, {JAN: 100, FEB: 110})
    publish(settings, VERSIONS, 1.0)
    warehouse(settings, {FEB: 110})
    assert counts(publish(settings, VERSIONS, 1.0)) == (0, 0, 1, 0)


def test_failed_publish_leaves_the_old_data(settings):
    warehouse(settings, {JAN: 100})
    publish(settings, VERSIONS, 1.0)
    warehouse(settings, {JAN: 999})
    with duckdb.connect(str(settings.warehouse)) as con:
        con.execute("update dim_area set area_type = 'planet'")  # breaks a check constraint
    with pytest.raises(psycopg.errors.CheckViolation):
        publish(settings, VERSIONS, 1.0)
    assert query("select median_listing_price from marts.fct_listings_monthly") == [(100,)]
    assert query("select count(*) from ops.pipeline_runs") == [(1,)]
