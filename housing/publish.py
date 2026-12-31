"""Publish the marts from DuckDB to Postgres in one transaction.

Only rows whose contents changed are written. Readers see the old data or the new data,
never a mix, and a failed publish leaves the database as it was.
"""

import logging
from collections.abc import Iterable, Mapping
from dataclasses import dataclass

import duckdb
import psycopg
from psycopg import sql

from .config import REPO_ROOT, Settings
from .extract import Baseline, RawVersion

log = logging.getLogger(__name__)

LOCK_ID = 7_205_113  # any constant; stops two publishes running at once
# Parents first, so foreign keys hold. Deletes run in reverse.
TABLES: dict[str, tuple[str, ...]] = {
    "dim_area": ("area_type", "area_id"),
    "fct_listings_monthly": ("area_type", "area_id", "month"),
    "fct_affordability_monthly": ("area_type", "area_id", "month"),
    "fct_building_permits_yearly": ("area_type", "area_id", "year"),
}
# Values taken directly from the publisher, so a change means the publisher restated it.
REVISION_METRICS = (
    "median_listing_price",
    "active_listings",
    "new_listings",
    "pending_listings",
    "median_days_on_market",
)


@dataclass
class PublishResult:
    run_id: int = 0
    inserted: int = 0
    updated: int = 0
    deleted: int = 0
    revisions: int = 0


def apply_schema(con: psycopg.Connection) -> None:
    con.execute((REPO_ROOT / "sql" / "schema.sql").read_text())


def published_versions(settings: Settings) -> dict[str, Baseline]:
    """The source versions behind the published data. Empty on a new database."""
    with psycopg.connect(settings.database_url) as con:
        if not con.execute("select to_regclass('ops.source_versions')").fetchone()[0]:
            return {}
        rows = con.execute("select source, version, etag, rows_kept from ops.source_versions")
        return {name: Baseline(*rest) for name, *rest in rows}


def _stage(pg: psycopg.Connection, duck: duckdb.DuckDBPyConnection, table: str) -> list[str]:
    cols = [
        r[0]
        for r in pg.execute(
            "select column_name from information_schema.columns "
            "where table_schema = 'marts' and table_name = %s order by ordinal_position",
            (table,),
        )
    ]
    data_cols = [c for c in cols if c != "row_hash"]
    pg.execute(
        sql.SQL("create temp table {} (like marts.{}) on commit drop").format(
            sql.Identifier(f"stage_{table}"), sql.Identifier(table)
        )
    )
    row = ", ".join(data_cols)
    # to_json keeps nulls and column boundaries, so different rows cannot hash alike.
    cursor = duck.execute(f"select {row}, md5(to_json([{_as_text(data_cols)}])) from main.{table}")
    copy_sql = sql.SQL("copy {} ({}) from stdin").format(
        sql.Identifier(f"stage_{table}"),
        sql.SQL(", ").join(map(sql.Identifier, [*data_cols, "row_hash"])),
    )
    with pg.cursor().copy(copy_sql) as copy:
        while batch := cursor.fetchmany(10_000):
            for record in batch:
                copy.write_row(record)
    pg.execute(sql.SQL("analyze {}").format(sql.Identifier(f"stage_{table}")))
    return [*data_cols, "row_hash"]


def _as_text(cols: Iterable[str]) -> str:
    return ", ".join(f"{c}::varchar" for c in cols)


def _record_revisions(pg: psycopg.Connection, run_id: int) -> int:
    values = sql.SQL(", ").join(
        sql.SQL("({}, old.{}, new.{})").format(sql.Literal(m), sql.Identifier(m), sql.Identifier(m))
        for m in REVISION_METRICS
    )
    return pg.execute(
        sql.SQL("""
            insert into ops.listing_revisions
            select %s, new.area_type, new.area_id, new.month, v.metric, v.old_value, v.new_value
            from stage_fct_listings_monthly new
            join marts.fct_listings_monthly old using (area_type, area_id, month)
            cross join lateral (values {}) as v (metric, old_value, new_value)
            where old.row_hash <> new.row_hash and v.old_value is distinct from v.new_value
        """).format(values),
        (run_id,),
    ).rowcount


def _upsert(
    pg: psycopg.Connection, table: str, key: tuple[str, ...], cols: list[str]
) -> tuple[int, int]:
    ident = sql.Identifier
    updates = sql.SQL(", ").join(
        sql.SQL("{0} = excluded.{0}").format(ident(c)) for c in cols if c not in key
    )
    # xmax is 0 only for a freshly inserted row, which tells inserts from updates.
    row = pg.execute(
        sql.SQL("""
            with changed as (
                insert into marts.{table} as t ({cols}) select {cols} from {stage}
                on conflict ({key}) do update set {updates}
                where t.row_hash <> excluded.row_hash
                returning (xmax = 0) as is_insert
            )
            select count(*) filter (where is_insert), count(*) filter (where not is_insert)
            from changed
        """).format(
            table=ident(table),
            stage=ident(f"stage_{table}"),
            cols=sql.SQL(", ").join(map(ident, cols)),
            key=sql.SQL(", ").join(map(ident, key)),
            updates=updates,
        )
    ).fetchone()
    return row[0], row[1]


def _delete_missing(pg: psycopg.Connection, table: str, key: tuple[str, ...]) -> int:
    match = sql.SQL(" and ").join(sql.SQL("s.{0} = t.{0}").format(sql.Identifier(k)) for k in key)
    return pg.execute(
        sql.SQL("delete from marts.{} t where not exists (select 1 from {} s where {})").format(
            sql.Identifier(table), sql.Identifier(f"stage_{table}"), match
        )
    ).rowcount


def publish(
    settings: Settings,
    versions: Mapping[str, RawVersion | None],
    seconds: float,
) -> PublishResult:
    result = PublishResult()
    degraded = sorted(name for name, version in versions.items() if version is None)
    with (
        duckdb.connect(str(settings.warehouse), read_only=True) as duck,
        psycopg.connect(settings.database_url) as pg,
    ):
        pg.execute("select pg_advisory_xact_lock(%s)", (LOCK_ID,))
        apply_schema(pg)
        columns = {table: _stage(pg, duck, table) for table in TABLES}

        result.run_id = pg.execute(
            "insert into ops.pipeline_runs (seconds, degraded, inserted, updated, deleted) "
            "values (%s, %s, 0, 0, 0) returning run_id",
            (seconds, degraded),
        ).fetchone()[0]
        result.revisions = _record_revisions(pg, result.run_id)

        for table, key in TABLES.items():
            inserted, updated = _upsert(pg, table, key, columns[table])
            result.inserted += inserted
            result.updated += updated
        for table, key in reversed(TABLES.items()):
            result.deleted += _delete_missing(pg, table, key)

        pg.execute(
            "update ops.pipeline_runs set inserted = %s, updated = %s, deleted = %s "
            "where run_id = %s",
            (result.inserted, result.updated, result.deleted, result.run_id),
        )
        for v in filter(None, versions.values()):
            pg.execute(
                """
                insert into ops.source_versions
                    (source, version, etag, fetched_at, bytes_read, rows_read, rows_kept)
                values (%s, %s, %s, %s, %s, %s, %s)
                on conflict (source) do update set
                    version = excluded.version, etag = excluded.etag,
                    fetched_at = excluded.fetched_at, bytes_read = excluded.bytes_read,
                    rows_read = excluded.rows_read, rows_kept = excluded.rows_kept
                """,
                (v.source, v.version, v.etag, v.fetched_at, v.bytes_read, v.rows_read, v.rows_kept),
            )
    return result
