"""Which loads phlo calls unusual, and what it says about them."""

from __future__ import annotations

import threading
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from typing import TYPE_CHECKING, Any
from zoneinfo import ZoneInfo

import pytest

from phlo import load_sizes
from phlo.capabilities.interfaces import QueryRows
from phlo.capabilities.registry import clear_all_capabilities, register_capability
from phlo.capabilities.specs import AssetSpec, MaterializeResult, QueryEngineSpec
from phlo.load_sizes import LoadSize, load_size_events, note, note_load
from phlo.orchestrators.results import summarise_results

if TYPE_CHECKING:
    from pathlib import Path

# A Monday.
START = datetime(2026, 9, 7, 6, tzinfo=UTC)
DAY = timedelta(days=1)


@pytest.fixture(autouse=True)
def project(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("PHLO_PROJECT_PATH", str(tmp_path))
    (tmp_path / ".phlo").mkdir()
    (tmp_path / "phlo.yaml").write_text("name: shop\n")
    clear_all_capabilities()
    yield tmp_path
    clear_all_capabilities()


def loads(
    root: Path, *rows: int, start: datetime = START, every: timedelta = DAY
) -> list[LoadSize]:
    """Load these sizes one after the other, and return how each was judged."""
    return [
        note(
            root,
            "main",
            "raw.orders",
            LoadSize(run_id=f"{at:%Y%m%d%H%M}", at=at, of=at, rows=count),
            ZoneInfo("UTC"),
        )
        for index, count in enumerate(rows)
        for at in [start + index * every]
    ]


class _AnyRun:
    def __contains__(self, run_id: object) -> bool:
        return True


def sizes(root: Path, environment: str, asset_key: str) -> dict[str, LoadSize]:
    return load_sizes.sizes(root, environment, asset_key, _AnyRun())


def odd(found: list[LoadSize]) -> list[tuple[int, str | None]]:
    return [(index, load.odd) for index, load in enumerate(found) if load.odd]


def told(found: list[LoadSize]) -> list[int]:
    return [index for index, load in enumerate(found) if load.tell]


def test_nothing_is_unusual_during_the_first_two_weeks(project: Path) -> None:
    found = loads(project, *[100] * 6, 0, 5000, *[100] * 6, 0)
    assert odd(found) == [(14, "low")]
    assert found[13].low is None
    assert (found[14].low, found[14].high) == (100, 100)


def test_loads_near_the_usual_range_are_fine(project: Path) -> None:
    usual = [900, 1000, 1100, 950, 1050] * 3
    assert odd(loads(project, *usual, 700, 1500)) == []


def test_quiet_weekends_are_usual_and_a_quiet_monday_is_not(project: Path) -> None:
    week = [1000, 1010, 990, 1005, 995, 100, 90]
    found = loads(project, *week * 8, 95)
    assert odd(found) == [(56, "low")]
    # Mondays are compared with Mondays.
    assert found[56].low == 1000


def test_a_quiet_night_is_usual_and_a_quiet_noon_is_not(project: Path) -> None:
    hours = [0] * 6 + [500] * 18
    hourly = hours * 15
    found = loads(project, *hourly, *hours[:12], 0, start=START.replace(hour=0), every=DAY / 24)
    assert odd(found) == [(len(hourly) + 12, "low")]


def test_one_strange_load_does_not_become_normal(project: Path) -> None:
    found = loads(project, *[100] * 14, 0, 100, 0)
    assert odd(found) == [(14, "low"), (16, "low")]


def test_an_outage_of_some_days_does_not_become_normal(project: Path) -> None:
    found = loads(project, *[100] * 14, 0, 0, 100, 0, 100, 0, 100, 0)
    assert odd(found) == [(14, "low"), (15, "low"), (17, "low"), (19, "low")]
    assert told(found) == [14, 17, 19]
    # What happened three times before is no surprise.
    assert found[21].low == 0


def test_a_peak_at_each_month_end_is_told_three_times_at_most(project: Path) -> None:
    days = [START + index * DAY for index in range(300)]
    found = loads(project, *[5000 if (day + DAY).day == 1 else 1000 for day in days])
    assert [days[index].month for index in told(found)] == [9, 10, 11]


def test_only_the_first_of_several_is_told_and_then_they_are_normal(project: Path) -> None:
    found = loads(project, *[100] * 20, *[1000] * 30)
    assert odd(found)[0] == (20, "high")
    assert told(found) == [20]
    # After the fifth, phlo learns again what is usual.
    assert max(index for index, _ in odd(found)) == 24
    assert (found[-1].low, found[-1].high) == (1000, 1000)


def test_small_numbers_may_vary_by_chance(project: Path) -> None:
    found = loads(project, *[3, 4, 5, 4] * 5, 9, 0, 40)
    assert odd(found) == [(22, "high")]


def test_a_partition_counts_once_and_on_its_own_day(project: Path) -> None:
    runtime = SimpleNamespace(tags={}, resources={})
    today = datetime.now(UTC).replace(hour=0, minute=0, second=0, microsecond=0)

    def load(days_ago: int, rows: int, run: str) -> LoadSize:
        runtime.run_id = run
        runtime.partition_key = f"{today - days_ago * DAY:%Y-%m-%d}"
        note_load(runtime, "orders", rows)
        return sizes(project, "main", "orders")[run]

    # A month loaded at once teaches what is usual, in any order.
    for days_ago in (*range(30, 15, -1), *range(2, 16)):
        assert not load(days_ago, 100, f"old-{days_ago}").tell
    strange = load(1, 3, "yesterday")
    assert (strange.odd, strange.tell, strange.low) == ("low", True, 100)
    assert not load(1, 2, "again").tell
    assert "yesterday" not in sizes(project, "main", "orders")
    assert load(1, 100, "fixed").odd is None


def test_reloading_an_old_day_tells_nothing(project: Path) -> None:
    now = START + timedelta(days=400)
    for index, rows in enumerate([*[100] * 20, 0]):
        of = START + index * DAY
        last = note(
            project,
            "main",
            "a",
            LoadSize(run_id=str(index), at=now, of=of, rows=rows),
            ZoneInfo("UTC"),
        )
    assert (last.odd, last.tell) == ("low", False)


def test_a_source_that_broke_during_a_gap_is_told_once(project: Path) -> None:
    """The first days are old news when phlo is back; the first recent one is not."""
    normal, gap = 30, 7
    back = START + (normal + gap) * DAY
    found = [
        note(
            project,
            "main",
            "a",
            LoadSize(
                run_id=str(index),
                at=max(of + DAY, back) if index >= normal else of + DAY,
                of=of,
                rows=1000 if index < normal else 5,
            ),
            ZoneInfo("UTC"),
        )
        for index in range(normal + 4)
        for of in [START + index * DAY]
    ]
    assert [load.odd for load in found[normal:]] == ["low"] * 4
    assert len(told(found)) == 1


def test_turning_alerts_on_again_sends_only_what_is_recent(project: Path) -> None:
    now = datetime.now(UTC)
    for asset, ago in (("old", 20 * DAY), ("new", timedelta(hours=2))):
        for index, rows in enumerate([*[1000] * 20, 3]):
            at = now - ago - (20 - index) * DAY
            note(project, "main", asset, LoadSize(str(index), at, at, rows), ZoneInfo("UTC"))
    before = (now - 30 * DAY).isoformat()
    events, _ = load_size_events(project, {"at": before, "first": before, "said": []})
    assert [event.subject for event in events] == ["new"]


def test_partitions_without_a_date_are_compared_with_themselves(project: Path) -> None:
    for index in range(20):
        at = START + index * DAY
        for country, rows in (("uk", 1000), ("mt", 10)):
            load = LoadSize(
                run_id=f"{country}{index}",
                at=at,
                of=at,
                rows=rows,
                partition=country,
                series=country,
            )
            assert note(project, "main", "a", load, ZoneInfo("UTC")).odd is None


def test_loads_at_the_same_time_are_all_kept(project: Path) -> None:
    def one(index: int) -> None:
        at = START + index * DAY
        load = LoadSize(run_id=str(index), at=at, of=at, rows=index)
        note(project, "main", "a", load, ZoneInfo("UTC"))

    threads = [threading.Thread(target=one, args=(index,)) for index in range(12)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert {load.rows for load in sizes(project, "main", "a").values()} == set(range(12))


@pytest.mark.parametrize(
    "broken",
    [
        "{",
        "[]",
        '{"since": {}, "loads": [{"run_id": "a", "rows": 5, "tell": true}]}',
        '{"since": {}, "loads": ["a"]}',
        '{"since": {"": 5}, "loads": []}',
    ],
)
def test_a_file_that_cannot_be_read_starts_over(project: Path, broken: str) -> None:
    loads(project, 5)
    [path] = (project / ".phlo/state/load-sizes/main").glob("*.json")
    path.write_text(broken)
    assert load_size_events(project, {"at": START.isoformat()})[0] == []
    assert sizes(project, "main", "raw.orders") == {}
    loads(project, 6)
    assert [load.rows for load in sizes(project, "main", "raw.orders").values()] == [6]


def runtime(run_id: str = "run", **tags: str) -> Any:
    return SimpleNamespace(run_id=run_id, partition_key=None, tags=tags, resources={})


def test_a_run_notes_what_each_asset_wrote(project: Path) -> None:
    spec = AssetSpec(key="orders", group="g", description=None)
    result = MaterializeResult(status="success", metadata={"rows_inserted": 0})
    summarise_results("test", spec, runtime(), [result])
    assert sizes(project, "main", "orders")["run"].rows == 0

    failed = MaterializeResult(status="failure", metadata={"rows_inserted": 7})
    summarise_results("test", spec, runtime("failed"), [failed])
    assert "failed" not in sizes(project, "main", "orders")


def test_a_staged_load_counts_and_a_try_does_not(project: Path) -> None:
    note_load(runtime("staged", **{"phlo/ref": "pipeline-run-1"}), "orders", 5)
    note_load(runtime("tried", **{"phlo/ref": "try-mine-20260101000000"}), "orders", 5)
    assert set(sizes(project, "main", "orders")) == {"staged"}


def test_a_staged_load_belongs_to_the_environment_it_is_for(project: Path) -> None:
    (project / "phlo.yaml").write_text(
        """name: shop
default_environment: prod
environments:
  prod: {nessie_ref: main, dagster_location: prod}
  staging: {nessie_ref: staging, dagster_location: staging}
"""
    )
    for environment in ("prod", "staging"):
        tags = {"phlo/ref": f"pipeline-run-{environment}", "environment": environment}
        note_load(runtime(environment, **tags), "orders", 5)
    assert set(sizes(project, "main", "orders")) == {"prod"}
    assert set(sizes(project, "staging", "orders")) == {"staging"}


class Engine:
    def __init__(self, kind: str) -> None:
        self.kind, self.asked = kind, 0

    def query(self, sql: str) -> QueryRows:
        self.asked += 1
        if "information_schema" in sql:
            return QueryRows(["table_type"], ["varchar"], [(self.kind,)])
        return QueryRows(["n"], ["bigint"], [(42,)])

    def is_nan(self, expression: str) -> str:
        return expression


@pytest.mark.parametrize(
    ("alerts", "kind", "rows"),
    [
        ("", "BASE TABLE", None),
        ("alerts: https://x.test\n", "BASE TABLE", 42),
        ("alerts: https://x.test\n", "VIEW", None),
        ("alerts: {to: https://x.test, events: [run_failed]}\n", "BASE TABLE", None),
        ("alerts: {to: https://x.test, ignore_unusual_loads: ['mart*']}\n", "BASE TABLE", None),
    ],
)
def test_a_table_that_reports_no_rows_is_counted_for_alerts(
    project: Path, alerts: str, kind: str, rows: int | None
) -> None:
    (project / "phlo.yaml").write_text(f"name: shop\n{alerts}")
    engine = Engine(kind)
    register_capability("query_engine", QueryEngineSpec(name="test", provider=engine))
    register_capability(
        "asset",
        AssetSpec(
            key="mart_sales", group="g", description=None, metadata={"phlo/relation": "marts.sales"}
        ),
    )
    note_load(runtime(), "mart_sales", None)
    found = sizes(project, "main", "mart_sales").get("run")
    assert (found and found.rows) == rows
    assert found is None or found.counted
    if "ignore" in alerts or not alerts:
        assert engine.asked == 0


def test_a_load_never_fails_because_its_size_cannot_be_kept(project: Path) -> None:
    (project / ".phlo/state").write_text("in the way")
    note_load(runtime(), "orders", 5)


def test_each_unusual_load_is_told_once(project: Path) -> None:
    now = datetime.now(UTC)
    start = now - 20 * DAY
    loads(project, *[1200] * 20, start=start)
    [*_, strange] = loads(project, 0, start=now)
    assert strange.tell

    # Someone who turns alerts on hears about what comes next.
    events, state = load_size_events(project, {})
    assert events == []
    assert load_size_events(project, state)[0] == []

    state = {"at": (now - timedelta(minutes=1)).isoformat(), "said": []}
    [event], state = load_size_events(project, state)
    assert (event.kind, event.severity, event.subject) == ("load_unusual", "warning", "raw.orders")
    assert event.message.startswith("It loaded 0 rows. It usually loads 1,200.\n")
    assert load_size_events(project, state)[0] == []
    assert load_size_events(project, {**state, "said": []}, ["raw.*"])[0] == []
