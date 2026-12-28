"""``@phlo.observe(freshness_hours=...)`` decides when the table it names is late."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest

import phlo
from phlo.capabilities import (
    AssetSpec,
    RunSpec,
    clear_all_capabilities,
    get_capability_registry,
    register_capability,
)
from phlo.orchestrators.grouping import group_asset_specs
from phlo.orchestrators.platform_jobs import freshness_events
from phlo.orchestrators.workflows import warn_unwatched_freshness

NOW = datetime(2026, 12, 25, 12, tzinfo=UTC)


@pytest.fixture(autouse=True)
def project(tmp_path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("PHLO_PROJECT_PATH", str(tmp_path))
    clear_all_capabilities()
    phlo.clear_flow_declarations()
    yield
    clear_all_capabilities()
    phlo.clear_flow_declarations()


def writer(key: str, table: str = "gold.sales", own: tuple[int, int] | None = None, group=None):
    run = RunSpec(fn=lambda _: [], freshness_hours=own, group=group)
    metadata = {"phlo/relation": table}
    spec = AssetSpec(key=key, group="shop", description=None, metadata=metadata, run=run)
    register_capability("asset", spec)


def watch(hours: int, table: str = "gold.sales") -> None:
    @phlo.observe(table=table, freshness_hours=hours)
    def recent() -> None: ...


def late(hours_ago: float) -> list[str]:
    assets = get_capability_registry().list("asset")
    events = freshness_events(assets, NOW, lambda _: NOW - timedelta(hours=hours_ago))
    return [event.message for event in events]


def late_subjects(assets: list[AssetSpec], hours_ago: float) -> list[str]:
    events = freshness_events(assets, NOW, lambda _: NOW - timedelta(hours=hours_ago))
    return [event.subject for event in events]


def windows() -> dict[str, tuple[int, int] | None]:
    return {spec.key: spec.run.freshness_hours for spec in get_capability_registry().list("asset")}


def test_the_table_is_late_after_the_hours_and_not_before() -> None:
    watch(24)
    writer("sales")
    writer("costs", "gold.costs")

    assert late(23) == []
    assert late(25) == [
        "sales should materialize at least every 24 hours; "
        "it last materialized 2026-12-24T11:00+00:00."
    ]


def test_a_limit_named_in_the_projects_files_wins_at_once(tmp_path) -> None:
    writer("sales", own=(1, 12))
    writer("costs", "gold.costs")
    watch(24)
    loaded = get_capability_registry().list("asset")
    folder = tmp_path / "descriptions"
    folder.mkdir()
    (folder / "gold.sales.yml").write_text("table: gold.sales\nfreshness_hours: 30\n")
    # By its table, or by the name of what writes it.
    (folder / "costs.yml").write_text("table: costs\nfreshness_hours: 6\n")

    # What was loaded before the files were there goes by them too.
    assert late_subjects(loaded, 29) == ["costs"]

    # Loaded while the limits were there, it goes by the code again once they are gone.
    loaded = get_capability_registry().list("asset")
    for file in folder.iterdir():
        file.unlink()
    assert late_subjects(loaded, 29) == ["sales"]


@pytest.mark.parametrize(
    ("own", "window"), [((1, 12), (1, 12)), ((26, 48), (24, 24)), ((12, 48), (12, 24))]
)
def test_the_shorter_time_holds(own: tuple[int, int], window: tuple[int, int]) -> None:
    writer("sales", own=own)
    watch(24)
    assert windows() == {"sales": window}


def test_clearing_the_declarations_clears_the_limit() -> None:
    writer("sales")
    watch(24)
    phlo.clear_flow_declarations()
    assert windows() == {"sales": None}


def test_every_asset_that_writes_the_table_gets_the_limit() -> None:
    writer("north")
    writer("south")
    watch(24)
    assert windows() == {"north": (24, 24), "south": (24, 24)}


def test_a_watched_model_still_runs_in_one_step_with_its_group() -> None:
    from phlo.capabilities.specs import RunGroupSpec

    group = RunGroupSpec(name="models", fn=lambda *_: [])
    writer("sales", group=group)
    writer("costs", "gold.costs", group=group)
    watch(24)
    assert len(group_asset_specs(get_capability_registry().list("asset"))) == 1


def test_a_table_that_no_asset_writes_is_named(monkeypatch: pytest.MonkeyPatch) -> None:
    said: list[str] = []
    monkeypatch.setattr(
        "phlo.orchestrators.workflows.logger.warning", lambda _, table: said.append(table)
    )
    writer("sales")
    watch(24)
    watch(24, "gold.nothing")
    warn_unwatched_freshness(get_capability_registry())
    assert said == ["gold.nothing"]


@pytest.mark.parametrize("hours", [0, -1, 1.5, True, "24"])
def test_hours_that_make_no_sense_are_refused(hours) -> None:
    with pytest.raises(ValueError, match="freshness_hours"):
        watch(hours)
