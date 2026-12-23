import httpx
import pytest

from housing import extract as ex
from housing.sources import SOURCES, Source

GOOD = "state,zip,price\nCA,90001,100\nCA,90002,200\nTX,73301,300\n"


def client(*responses):
    """A client that plays back `responses` and records the requests it was sent."""
    queue, seen = list(responses), []

    def handler(request):
        seen.append(request)
        reply = queue.pop(0)
        if isinstance(reply, Exception):
            raise reply
        return reply

    c = httpx.Client(transport=httpx.MockTransport(handler))
    c.seen = seen
    return c


@pytest.fixture(autouse=True)
def no_waiting(monkeypatch):
    monkeypatch.setattr(ex.time, "sleep", lambda _: None)


def test_keeps_only_matching_rows(source, tmp_path):
    v = ex.extract(client(httpx.Response(200, text=GOOD)), source, tmp_path)
    assert (v.rows_read, v.rows_kept) == (3, 2)
    assert ex.current(tmp_path, source) == v


def test_unchanged_file_is_not_downloaded(source, tmp_path):
    c = client(httpx.Response(304))
    baseline = ex.Baseline("v1", '"abc"', 2)
    assert ex.extract(c, source, tmp_path, baseline) is None
    assert c.seen[0].headers["If-None-Match"] == '"abc"'


def test_same_content_gets_the_same_version(source, tmp_path):
    first = ex.extract(client(httpx.Response(200, text=GOOD)), source, tmp_path)
    second = ex.extract(client(httpx.Response(200, text=GOOD)), source, tmp_path)
    assert first.version == second.version


def test_retries_server_errors_and_dropped_connections(source, tmp_path):
    c = client(httpx.Response(503), httpx.ReadError("dropped"), httpx.Response(200, text=GOOD))
    assert ex.extract(c, source, tmp_path).rows_kept == 2


def test_does_not_retry_a_missing_file(source, tmp_path):
    c = client(httpx.Response(404))
    with pytest.raises(httpx.HTTPStatusError):
        ex.extract(c, source, tmp_path)
    assert len(c.seen) == 1


@pytest.mark.parametrize(
    ("body", "baseline", "message"),
    [
        ("state,zip,cost\nCA,90001,1\nCA,90002,2\n", None, "columns are missing"),
        ("state,zip,price\nCA,90001,1\n", None, "at least 2"),
        (GOOD, ex.Baseline("v1", None, 50), "rows fell from 50 to 2"),
    ],
    ids=["renamed column", "too few rows", "file shrank"],
)
def test_bad_file_is_refused_and_the_old_one_kept(source, tmp_path, body, baseline, message):
    good = ex.extract(client(httpx.Response(200, text=GOOD)), source, tmp_path)
    with pytest.raises(ex.ContractError, match=message):
        ex.extract(client(httpx.Response(200, text=body)), source, tmp_path, baseline)
    assert ex.current(tmp_path, source) == good
    assert not list(tmp_path.rglob("*.tmp"))


def by_name(name) -> Source:
    source = next(s for s in SOURCES if s.name == name)
    return Source(**{**source.__dict__, "min_rows": 1})


def test_rents_are_unpivoted(tmp_path):
    body = (
        "RegionID,RegionName,State,StateCodeFIPS,MunicipalCodeFIPS,2026-10-31,2026-11-30\n"
        "1,Los Angeles County,CA,06,037,2900.5,\n"
        "2,Cook County,IL,17,031,2100,2110\n"
    )
    source = by_name("rents_county")
    v = ex.extract(client(httpx.Response(200, text=body)), source, tmp_path)
    rows = ex.duckdb.sql(f"select * from read_parquet('{tmp_path / v.path}')").fetchall()
    assert rows == [("06037", "2026-10-31", "2900.5")]


def test_income_keeps_california_areas(tmp_path):
    body = (
        "GEO_ID|B19013_E001|B19013_M001\n"
        "0400000US06|100|1\n0500000US06037|90|1\n860Z200US90001|60|1\n"
        "0500000US48201|70|1\n860Z200US10001|80|1\n0400000US48|75|1\n"
    )
    source = by_name("household_income")
    v = ex.extract(client(httpx.Response(200, text=body)), source, tmp_path)
    assert (v.rows_read, v.rows_kept) == (6, 3)
