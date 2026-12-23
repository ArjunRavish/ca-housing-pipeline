"""Which sources get fetched, reused or refused on a run."""

import httpx
import pytest

from housing import cli
from housing.config import Settings
from housing.extract import Baseline, RawVersion


def version(name, v="v1"):
    return RawVersion(name, v, '"e"', "2026-01-01T00:00:00+00:00", 1, 1, 1, f"{name}/{v}.parquet")


@pytest.fixture
def world(monkeypatch, source, tmp_path):
    """Two sources, one required and one optional, with replaceable outcomes."""
    optional = type(source)(**{**source.__dict__, "name": "rents", "required": False})
    state = {"local": {}, "published": {}, "fetch": {}, "calls": []}

    def fake_extract(client, src, raw_dir, baseline=None, use_etag=True):
        state["calls"].append((src.name, use_etag))
        outcome = state["fetch"][src.name]
        if isinstance(outcome, Exception):
            raise outcome
        if outcome == "unchanged":
            return None if use_etag else version(src.name)
        return version(src.name, outcome)

    monkeypatch.setattr(cli, "SOURCES", (source, optional))
    monkeypatch.setattr(cli, "current", lambda _, s: state["local"].get(s.name))
    monkeypatch.setattr(cli, "published_versions", lambda _: state["published"])
    monkeypatch.setattr(cli, "extract", fake_extract)
    state["settings"] = Settings(tmp_path, "postgresql://unused")
    return state


PUBLISHED = {n: Baseline("v1", '"e"', 1) for n in ("prices", "rents")}


def test_nothing_changed_downloads_nothing(world):
    world.update(published=PUBLISHED, fetch={"prices": "unchanged", "rents": "unchanged"})
    _, changed = cli.fetch_all(world["settings"], force=False)
    assert not changed
    assert world["calls"] == [("prices", True), ("rents", True)]


def test_one_change_refetches_the_others_on_a_clean_machine(world):
    world.update(published=PUBLISHED, fetch={"prices": "v2", "rents": "unchanged"})
    versions, changed = cli.fetch_all(world["settings"], force=False)
    assert changed
    assert versions == {"prices": version("prices", "v2"), "rents": version("rents")}


def test_first_run_continues_without_an_optional_source(world):
    world["fetch"] = {"prices": "v1", "rents": httpx.ConnectError("down")}
    versions, _ = cli.fetch_all(world["settings"], force=False)
    assert versions["rents"] is None


def test_optional_source_that_was_published_is_never_blanked(world):
    world.update(published=PUBLISHED, fetch={"prices": "v2", "rents": httpx.ConnectError("down")})
    with pytest.raises(httpx.ConnectError):
        cli.fetch_all(world["settings"], force=False)


def test_required_source_stops_the_run(world):
    world["fetch"] = {"prices": httpx.ConnectError("down"), "rents": "v1"}
    with pytest.raises(httpx.ConnectError):
        cli.fetch_all(world["settings"], force=False)
