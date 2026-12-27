from datetime import date

import duckdb
import pytest
from conftest import create_marts

from housing import cli
from housing.config import Settings
from housing.freshness import StaleDataError, check_fresh, newest_month

NOVEMBER = date(2026, 11, 1)


@pytest.mark.parametrize("today", [date(2026, 12, 7), date(2027, 1, 31)])
def test_normal_publishing_delay_is_fine(today):
    check_fresh(NOVEMBER, today)


def test_old_listings_are_stale():
    with pytest.raises(StaleDataError, match="November 2026, 3 months ago"):
        check_fresh(NOVEMBER, date(2027, 2, 1))


def test_no_listings_are_stale():
    with pytest.raises(StaleDataError, match="no listings"):
        check_fresh(None, date(2027, 2, 1))


def test_run_with_nothing_to_do_still_fails_on_stale_listings(tmp_path, monkeypatch):
    settings = Settings(tmp_path, None)
    with duckdb.connect(str(settings.warehouse)) as con:
        create_marts(con)
        con.execute(
            "insert into fct_listings_monthly by name "
            "select 'state' area_type, 'CA' area_id, date '2020-01-01' as month"
        )
    assert newest_month(settings) == date(2020, 1, 1)

    monkeypatch.setenv("HOUSING_DATA_DIR", str(tmp_path))
    monkeypatch.delenv("DATABASE_URL", raising=False)
    monkeypatch.setattr(cli, "fetch_all", lambda *_: ({}, False))
    assert cli.main(["run"]) == 1
