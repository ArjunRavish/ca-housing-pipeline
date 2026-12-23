"""Download sources, check them, and land the California rows as Parquet.

Each version of a file is stored once, under its own version id:

    data/raw/<source>/<version>.parquet
    data/raw/<source>/current.json      <- points at the version in use
"""

import hashlib
import json
import logging
import os
import ssl
import tempfile
import time
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from pathlib import Path

import duckdb
import httpx

from .sources import Source

log = logging.getLogger(__name__)

RETRY_STATUS = {429, 500, 502, 503, 504}
MAX_SHRINK = 0.10


class ContractError(Exception):
    """The file downloaded, but does not look like the file we expect."""


@dataclass(frozen=True)
class RawVersion:
    source: str
    version: str
    etag: str | None
    fetched_at: str
    bytes_read: int
    rows_read: int
    rows_kept: int
    path: str


@dataclass(frozen=True)
class Baseline:
    """The version of a source behind the data we last produced."""

    version: str
    etag: str | None
    rows_kept: int


@dataclass(frozen=True)
class Download:
    etag: str | None
    sha256: str
    size: int


def new_client() -> httpx.Client:
    # No custom User-Agent: FRED drops connections from names it does not know.
    return httpx.Client(
        timeout=httpx.Timeout(60, connect=20),
        follow_redirects=True,
        verify=ssl.create_default_context(),
    )


def download(
    client: httpx.Client, url: str, dest: Path, etag: str | None = None, attempts: int = 4
) -> Download | None:
    """Stream `url` to `dest`. Returns None when the server says it has not changed (304)."""
    headers = {"If-None-Match": etag} if etag else {}
    for attempt in range(1, attempts + 1):
        try:
            with client.stream("GET", url, headers=headers) as resp:
                if resp.status_code == 304:
                    return None
                if resp.status_code in RETRY_STATUS:
                    raise httpx.TransportError(f"HTTP {resp.status_code}")
                resp.raise_for_status()
                digest, size = hashlib.sha256(), 0
                with dest.open("wb") as fh:
                    for chunk in resp.iter_bytes(1 << 20):
                        fh.write(chunk)
                        digest.update(chunk)
                        size += len(chunk)
                return Download(resp.headers.get("etag"), digest.hexdigest(), size)
        except httpx.TransportError as exc:
            if attempt == attempts or isinstance(exc, httpx.ProxyError):
                raise
            wait = 2**attempt
            log.warning("%s: %s, retrying in %ss", url, exc, wait)
            time.sleep(wait)
    raise AssertionError("unreachable")


def current(raw_dir: Path, source: Source) -> RawVersion | None:
    """The version of `source` in use locally, if its Parquet file is still there."""
    pointer = raw_dir / source.name / "current.json"
    if not pointer.exists():
        return None
    version = RawVersion(**json.loads(pointer.read_text()))
    return version if (raw_dir / version.path).exists() else None


def land(
    source: Source, file: Path, dl: Download, raw_dir: Path, previous_rows: int | None = None
) -> RawVersion:
    """Check the downloaded file against its contract, then write the rows we keep."""
    version = dl.sha256[:16]
    folder = raw_dir / source.name
    folder.mkdir(parents=True, exist_ok=True)
    out = folder / f"{version}.parquet"
    tmp = out.with_suffix(".tmp")

    with duckdb.connect() as con:
        con.execute("set preserve_insertion_order = false")
        con.execute(
            "create view src as select * from read_csv("
            f"'{file}', delim = '{source.delimiter}', header = true, all_varchar = true)"
        )
        try:
            con.execute(f"copy ({source.select}) to '{tmp}' (format parquet, compression zstd)")
        except duckdb.BinderException as exc:
            raise ContractError(f"{source.name}: expected columns are missing: {exc}") from exc
        except duckdb.InvalidInputException as exc:
            raise ContractError(f"{source.name}: file could not be parsed: {exc}") from exc
        rows_read = con.execute("select count(*) from src").fetchone()[0]
        kept = con.execute(f"select * from read_parquet('{tmp}')")
        columns = tuple(c[0] for c in kept.description)
        rows_kept = con.execute(f"select count(*) from read_parquet('{tmp}')").fetchone()[0]

    try:
        if columns != source.columns:
            raise ContractError(f"{source.name}: columns are {columns}, expected {source.columns}")
        if rows_kept < source.min_rows:
            raise ContractError(
                f"{source.name}: {rows_kept} rows, expected at least {source.min_rows}"
            )
        if previous_rows and rows_kept < previous_rows * (1 - MAX_SHRINK):
            raise ContractError(f"{source.name}: rows fell from {previous_rows} to {rows_kept}")
    except ContractError:
        tmp.unlink()
        raise

    os.replace(tmp, out)
    result = RawVersion(
        source=source.name,
        version=version,
        etag=dl.etag,
        fetched_at=datetime.now(UTC).isoformat(timespec="seconds"),
        bytes_read=dl.size,
        rows_read=rows_read,
        rows_kept=rows_kept,
        path=str(out.relative_to(raw_dir)),
    )
    pointer = folder / "current.json"
    pointer_tmp = pointer.with_suffix(".tmp")
    pointer_tmp.write_text(json.dumps(asdict(result), indent=2))
    os.replace(pointer_tmp, pointer)
    return result


def extract(
    client: httpx.Client,
    source: Source,
    raw_dir: Path,
    baseline: Baseline | None = None,
    use_etag: bool = True,
) -> RawVersion | None:
    """Fetch one source. Returns None when it has not changed since `baseline`."""
    etag = baseline.etag if baseline and use_etag else None
    with tempfile.TemporaryDirectory() as tmp:
        file = Path(tmp) / "download"
        dl = download(client, source.url, file, etag)
        if dl is None:
            log.info("%s: unchanged", source.name)
            return None
        result = land(source, file, dl, raw_dir, baseline.rows_kept if baseline else None)
    log.info(
        "%s: read %s rows (%.0f MB), kept %s",
        source.name,
        f"{result.rows_read:,}",
        result.bytes_read / 1e6,
        f"{result.rows_kept:,}",
    )
    return result
