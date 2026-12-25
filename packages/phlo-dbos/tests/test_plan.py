"""What a launch is planned to do: units, order, partitions."""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta

import pytest
from phlo.capabilities.specs import AssetSpec, PartitionSpec
from phlo.orchestrators.asset_selection import SelectionError

from phlo_dbos.project import Project, plan_launch, plan_tick

DAILY = PartitionSpec(kind="daily")


def _plan(project: Project, keys: list[str], partitions: tuple[str, ...] = (), **options):
    return plan_launch("launch", project, keys, partitions, job="materialize", tags={}, **options)


def test_units_wait_for_what_is_upstream_even_past_an_unselected_asset(asset):
    project = Project.from_specs([asset("a"), asset("b", ("a",)), asset("c", ("b",))], [], [])
    [run] = _plan(project, ["c", "a"])["runs"]
    assert [unit["assets"] for unit in run["units"]] == [["a"], ["c"]]
    assert run["units"][1]["upstream"] == [0]


def test_one_run_per_partition_with_unpartitioned_assets_once(asset):
    project = Project.from_specs(
        [asset("dim"), asset("daily", ("dim",), partitions=DAILY), asset("total", ("daily",))],
        [],
        [],
    )
    runs = _plan(project, ["dim", "daily", "total"], ("2026-01-01", "2026-01-02"))["runs"]
    built = [(run["partition"], [u["assets"][0] for u in run["units"]]) for run in runs]
    assert built == [
        (None, ["dim"]),
        ("2026-01-01", ["daily"]),
        ("2026-01-02", ["daily"]),
        (None, ["total"]),
    ]
    assert len({run["run_id"] for run in runs}) == 4


def test_a_tick_gives_each_asset_its_own_partition(asset):
    project = Project.from_specs([asset("dim"), asset("daily", ("dim",), partitions=DAILY)], [], [])
    plan = plan_tick(
        "launch", project, ["dim", "daily"], lambda spec: "2026-01-01", job="cron", tags={}
    )
    [run] = plan["runs"]
    assert [unit["partition"] for unit in run["units"]] == [None, "2026-01-01"]
    assert run["partition"] == "2026-01-01"


def test_an_asset_another_system_writes_cannot_be_selected():
    source = AssetSpec(key="crm", group="shop", description=None)
    project = Project.from_specs([source], [], [])
    with pytest.raises(SelectionError, match="another system writes it"):
        _plan(project, ["crm"])


@pytest.mark.parametrize(
    ("day", "problem"),
    [
        ("2026-1-5", "write it as YYYY-MM-DD"),
        ("yesterday", "write it as YYYY-MM-DD"),
        ("2025-12-31", "its first day is 2026-01-01"),
        ((datetime.now(UTC) + timedelta(days=2)).date().isoformat(), "its newest complete day is"),
    ],
)
def test_a_day_the_asset_does_not_have_is_refused(asset, day, problem):
    """It ran anyway, and wrote a day that no schedule or other orchestrator knows."""
    since = PartitionSpec(kind="daily", start_date=date(2026, 1, 1))
    project = Project.from_specs([asset("daily", partitions=since), asset("total")], [], [])
    with pytest.raises(SelectionError, match=problem):
        _plan(project, ["daily"], (day,))
    assert _plan(project, ["total"], (day,))["runs"], "an asset without days does not mind"
