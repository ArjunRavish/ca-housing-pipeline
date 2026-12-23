"""Load raw Parquet into DuckDB and run dbt (models and tests) on top of it."""

import logging
import os
import subprocess
import sys
from collections.abc import Mapping, Sequence

import duckdb

from .config import REPO_ROOT, Settings
from .extract import RawVersion
from .sources import Source

log = logging.getLogger(__name__)


class BuildError(Exception):
    """A dbt model or test failed."""


def load_raw(
    settings: Settings, sources: Sequence[Source], versions: Mapping[str, RawVersion | None]
) -> None:
    """One `raw` table per source. A missing optional source becomes an empty table, so the
    models still build and the metrics that need it come out null."""
    settings.warehouse.parent.mkdir(parents=True, exist_ok=True)
    with duckdb.connect(str(settings.warehouse)) as con:
        con.execute("create schema if not exists raw")
        for source in sources:
            version = versions.get(source.name)
            if version:
                body = f"select * from read_parquet('{settings.raw_dir / version.path}')"
            else:
                cols = ", ".join(f'null::varchar as "{c}"' for c in source.columns)
                body = f"select {cols} where false"
            con.execute(f"create or replace table raw.{source.name} as {body}")


def dbt_build(settings: Settings) -> None:
    project = REPO_ROOT / "dbt"
    env = {**os.environ, "HOUSING_WAREHOUSE": str(settings.warehouse)}
    # sys.executable keeps dbt in the same virtual environment as this process.
    cmd = [
        sys.executable,
        "-c",
        "from dbt.cli.main import cli; cli()",
        "build",
        "--project-dir",
        str(project),
        "--profiles-dir",
        str(project),
    ]
    if subprocess.run(cmd, env=env, cwd=project).returncode:
        raise BuildError("dbt build failed; nothing was published")
