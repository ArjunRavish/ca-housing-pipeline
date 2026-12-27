"""Notice when the listings stop updating.

A source that goes quiet raises no error: every request still succeeds, with "not changed".
So every run also checks how old the newest month is, including runs with nothing to do.
"""

from datetime import date

import duckdb
import psycopg

from .config import Settings

# November is published in early December and stays the newest month until early January. So
# an age of two months is normal for a few days each month, and three means something is wrong.
MAX_AGE_MONTHS = 2


class StaleDataError(Exception):
    """The listings are older than they should be."""


def newest_month(settings: Settings) -> date | None:
    """The latest listings month being served."""
    query = "select max(month) from {}.fct_listings_monthly"
    if settings.database_url:
        with psycopg.connect(settings.database_url) as con:
            return con.execute(query.format("marts")).fetchone()[0]
    with duckdb.connect(str(settings.warehouse), read_only=True) as con:
        return con.execute(query.format("main")).fetchone()[0]


def check_fresh(newest: date | None, today: date) -> None:
    if newest is None:
        raise StaleDataError("there are no listings")
    age = (today.year - newest.year) * 12 + today.month - newest.month
    if age > MAX_AGE_MONTHS:
        raise StaleDataError(
            f"the newest listings are from {newest:%B %Y}, {age} months ago. "
            "Check whether Realtor.com has moved or stopped updating the files."
        )
