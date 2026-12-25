"""Read the marts from Postgres, or from the local DuckDB file when no database is set."""

import os
from pathlib import Path

import duckdb
import pandas as pd
import psycopg
import streamlit as st


def local_file() -> Path:
    return Path(os.environ.get("HOUSING_DATA_DIR", "data")) / "warehouse.duckdb"


def database_url() -> str | None:
    if url := os.environ.get("DATABASE_URL"):
        return url
    try:
        return st.secrets.get("DATABASE_URL")
    except FileNotFoundError:
        return None


@st.cache_data(ttl="1h", show_spinner="Loading")
def read(query: str, params: tuple = ()) -> pd.DataFrame:
    """Run `query`, written with %s placeholders and {marts} for the schema."""
    if url := database_url():
        with psycopg.connect(url) as con:
            cursor = con.execute(query.format(marts="marts"), params)
            return pd.DataFrame(cursor.fetchall(), columns=[c.name for c in cursor.description])
    with duckdb.connect(str(local_file()), read_only=True) as con:
        return con.execute(query.format(marts="main").replace("%s", "?"), params).df()
