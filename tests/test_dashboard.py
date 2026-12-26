"""Load the real dashboard, every tab, against a small database."""

import os
from datetime import date
from pathlib import Path

import duckdb
import psycopg
import pytest
import streamlit as st
from conftest import create_marts
from streamlit.testing.v1 import AppTest

from housing.config import Settings
from housing.extract import RawVersion
from housing.publish import publish

APP = Path(__file__).parent.parent / "dashboard" / "app.py"
URL = os.environ.get("TEST_DATABASE_URL")
MONTHS = [date(2026, 10, 1), date(2026, 11, 1)]
MEASURES = [
    "Median listing price",
    "Price change, 1 year",
    "Market heat",
    "Affordability",
    "Buying vs renting",
    "Active listings",
]

# area_type, area_id, name, county_fips, price, active listings, heat, payment to rent
AREAS = [
    ("state", "CA", "California", None, 700_000, 70_000, None, None),
    ("county", "06037", "Los Angeles", "06037", 900_000, 15_000, 60.0, 2.2),
    ("county", "06065", "Riverside", "06065", 600_000, 8_000, 40.0, 1.6),
    ("county", "06075", "San Francisco", "06075", 1_200_000, 900, 90.0, 1.7),
    ("zip", "90001", "Los Angeles", "06037", 550_000, 30, 70.0, 1.9),
    ("zip", "92501", "Riverside", "06065", 500_000, 40, 50.0, 1.2),
    ("zip", "94102", "San Francisco", "06075", 800_000, 25, 80.0, None),
    ("zip", "94104", "San Francisco", "06075", 750_000, 2, None, None),  # low volume
]
CAPPED = {"94102"}  # ZIP codes where the Census caps the income


@pytest.fixture
def settings(tmp_path):
    """A warehouse holding `AREAS` for two months."""
    settings = Settings(tmp_path, URL)
    with duckdb.connect(str(settings.warehouse)) as con:
        create_marts(con)
        for kind, area_id, name, fips, price, active, heat, to_rent in AREAS:
            county = next((a[2] for a in AREAS if a[0] == "county" and a[1] == fips), None)
            con.execute(
                "insert into dim_area values (?, ?, ?, ?, ?, 90000, ?)",
                [kind, area_id, name, fips, county, area_id in CAPPED],
            )
            for month in MONTHS:
                con.execute(
                    """
                    insert into fct_listings_monthly by name select
                        ? area_type, ? area_id, ?::date as month, ? median_listing_price,
                        ? active_listings, 45 median_days_on_market, 0.05 price_yoy,
                        -0.10 active_yoy, ? is_low_volume, ? heat_score
                    """,
                    [kind, area_id, month, price, active, active < 10, heat],
                )
                con.execute(
                    """
                    insert into fct_affordability_monthly by name select
                        ? area_type, ? area_id, ?::date as month, ? median_listing_price,
                        6.5 mortgage_rate_pct, 4000 monthly_payment, 160000 income_needed,
                        90000 median_household_income, ? affordability_ratio,
                        ? payment_to_rent
                    """,
                    [kind, area_id, month, price, None if area_id in CAPPED else 0.56, to_rent],
                )
    return settings


@pytest.fixture(params=["duckdb", "postgres"])
def app(request, settings, monkeypatch):
    """The dashboard, reading the local file in one run and Postgres in the other."""
    monkeypatch.delenv("DATABASE_URL", raising=False)
    monkeypatch.setenv("HOUSING_DATA_DIR", str(settings.data_dir))
    if request.param == "postgres":
        if not URL:
            pytest.skip("TEST_DATABASE_URL is not set")
        with psycopg.connect(URL) as con:
            con.execute("drop schema if exists marts, ops cascade")
        version = RawVersion("listings_zip", "v1", None, "2026-12-01T00:00:00+00:00", 9, 9, 9, "x")
        publish(settings, {"listings_zip": version}, 1.0)
        monkeypatch.setenv("DATABASE_URL", URL)
    st.cache_data.clear()
    app = AppTest.from_file(APP, default_timeout=30).run()
    assert not app.exception
    app.backend = request.param
    return app


def box(app, label):
    return next(b for b in app.selectbox if b.label == label)


def zips_shown(app):
    return list(app.tabs[1].dataframe[0].value["zip"])


def test_headline_numbers(app):
    assert [t.label for t in app.tabs] == ["Counties", "ZIP codes", "Pipeline"]
    assert {m.label: (m.value, m.delta) for m in app.metric} == {
        "Median listing price": ("$700,000", "+5.0%"),
        "Active listings": ("70,000", "-10.0%"),
        "Median days on market": ("45", ""),
        "Income needed": ("$160,000", ""),
    }


def test_every_measure_draws(app):
    assert box(app, "Measure").options == MEASURES
    for measure in MEASURES:
        box(app, "Measure").select(measure).run()
        assert not app.exception
        assert f"{measure}, November 2026" in [s.value for s in app.subheader]


def test_no_counties_chosen(app):
    app.multiselect[0].set_value([]).run()
    assert not app.exception
    assert "Choose a county" in app.tabs[0].info[0].value


def test_zip_codes_are_ranked_and_filtered(app):
    assert zips_shown(app) == ["94102", "90001", "92501"]  # hottest first, no low volume

    box(app, "Show first").select("Cheapest to buy compared with rent").run()
    assert zips_shown(app) == ["92501", "90001"]  # 94102 has no rent data

    app.text_input[0].set_value("riverside").run()
    assert zips_shown(app) == ["92501"]
    app.text_input[0].set_value("(").run()  # plain text, not a pattern
    assert not app.exception
    assert zips_shown(app) == []


def test_capped_incomes_are_explained(app):
    def explained():
        return any("more than $250,000" in c.value for c in app.tabs[1].caption)

    assert explained()
    app.text_input[0].set_value("riverside").run()  # no capped ZIP code in the results
    assert not explained()


def test_pipeline_history(app):
    tab = app.tabs[2]
    if app.backend == "duckdb":
        assert "reading the local file" in tab.info[0].value
    else:
        sources, runs, _ = (d.value for d in tab.dataframe)
        assert list(sources["source"]) == ["listings_zip"]
        assert list(runs["run_id"]) == [1]
