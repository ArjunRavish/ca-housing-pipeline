"""Command line entry point: `housing run`, `housing build`, `housing status`."""

import argparse
import logging
import sys
import time
from datetime import UTC, datetime

import duckdb
import httpx
import psycopg

from .build import BuildError, dbt_build, load_raw
from .config import Settings
from .extract import Baseline, ContractError, RawVersion, current, extract, new_client
from .freshness import StaleDataError, check_fresh, newest_month
from .publish import publish, published_versions
from .sources import SOURCES

log = logging.getLogger("housing")


def fetch_all(settings: Settings, force: bool) -> tuple[dict[str, RawVersion | None], bool]:
    """Bring every source up to date. Returns the versions to use and whether any changed.

    With a database, "changed" means changed since the last publish. That matters because a
    scheduled run starts on a clean machine and has no local files to compare with.
    """
    local = {s.name: current(settings.raw_dir, s) for s in SOURCES}
    if settings.database_url:
        baseline = published_versions(settings)
    else:
        baseline = {n: Baseline(v.version, v.etag, v.rows_kept) for n, v in local.items() if v}

    versions: dict[str, RawVersion | None] = {}
    to_refetch = []
    changed = False
    with new_client() as client:
        for source in SOURCES:
            base, have = baseline.get(source.name), local[source.name]
            try:
                fetched = extract(client, source, settings.raw_dir, base, use_etag=not force)
            except (httpx.HTTPError, ContractError) as exc:
                # Publishing without a source we had before would blank out good data.
                if source.required or (base and not have):
                    raise
                log.warning(
                    "%s: %s. %s",
                    source.name,
                    exc,
                    "Using the last good copy" if have else "Continuing without it",
                )
                versions[source.name] = have
                continue
            if fetched:
                changed = changed or base is None or base.version != fetched.version
                versions[source.name] = fetched
            elif have and have.version == base.version:
                versions[source.name] = have
            else:
                to_refetch.append(source)

        if changed:
            for source in to_refetch:
                versions[source.name] = extract(
                    client, source, settings.raw_dir, baseline[source.name], use_etag=False
                )
    return versions, changed


def run(settings: Settings, force: bool) -> None:
    refresh(settings, force)
    # Last, so that fresh rates and rents are still published when the listings are stale.
    check_fresh(newest_month(settings), datetime.now(UTC).date())


def refresh(settings: Settings, force: bool) -> None:
    start = time.monotonic()
    versions, changed = fetch_all(settings, force)
    if not changed and not force and (settings.database_url or settings.warehouse.exists()):
        log.info("no source has changed; nothing to do")
        return
    load_raw(settings, SOURCES, versions)
    dbt_build(settings)
    if settings.database_url:
        result = publish(settings, versions, time.monotonic() - start)
        log.info(
            "published run %s: %s inserted, %s updated, %s deleted, %s values revised",
            result.run_id,
            result.inserted,
            result.updated,
            result.deleted,
            result.revisions,
        )
    else:
        log.info("DATABASE_URL is not set, so the marts stay in %s", settings.warehouse)
    log.info("finished in %.0fs", time.monotonic() - start)


def build(settings: Settings) -> None:
    """Rebuild from local raw files, without the network."""
    versions = {s.name: current(settings.raw_dir, s) for s in SOURCES}
    missing = [s.name for s in SOURCES if s.required and not versions[s.name]]
    if missing:
        raise BuildError(f"no local copy of {', '.join(missing)}; run `housing run` first")
    load_raw(settings, SOURCES, versions)
    dbt_build(settings)


def status(settings: Settings) -> None:
    for source in SOURCES:
        v = current(settings.raw_dir, source)
        detail = f"{v.rows_kept:>9,} rows  fetched {v.fetched_at}" if v else "  not downloaded"
        print(f"{source.name:<18}{detail}")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="housing", description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    run_cmd = commands.add_parser("run", help="fetch, build, test and publish")
    run_cmd.add_argument("--force", action="store_true", help="run even if no source changed")
    commands.add_parser("build", help="rebuild from local raw files")
    commands.add_parser("status", help="show the local raw files")
    args = parser.parse_args(argv)

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)
    settings = Settings.from_env()
    try:
        if args.command == "run":
            run(settings, args.force)
        elif args.command == "build":
            build(settings)
        else:
            status(settings)
    except (
        BuildError,
        ContractError,
        StaleDataError,
        httpx.HTTPError,
        psycopg.Error,
        duckdb.Error,
    ) as exc:
        log.error("%s: %s", type(exc).__name__, exc)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
