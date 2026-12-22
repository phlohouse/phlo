"""Loaded partitions leave one Dagster and arrive in another as they were."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import dagster as dg
import pytest
from phlo.capabilities.load_history import AssetLoad, LoadHistory
from phlo.exceptions import PhloConfigError

from phlo_dagster.adapter import DagsterOrchestratorAdapter

DAYS = dg.DailyPartitionsDefinition("2026-01-01")


@dg.asset(partitions_def=DAYS)
def orders() -> None: ...


@dg.asset(key=["marts", "totals"], deps=[orders])
def totals() -> None: ...


@pytest.fixture
def home(tmp_path, monkeypatch):
    """Switch DAGSTER_HOME to a named, empty folder and return its instance."""

    def switch(name: str) -> dg.DagsterInstance:
        path = tmp_path / name
        path.mkdir(exist_ok=True)
        monkeypatch.setenv("DAGSTER_HOME", str(path))
        return dg.DagsterInstance.get()

    return switch


def test_loads_move_to_a_new_instance_unchanged(home) -> None:
    adapter = DagsterOrchestratorAdapter()
    assert isinstance(adapter, LoadHistory)
    with home("old") as old:
        for day in ("2026-01-02", "2026-01-01", "2026-01-02"):
            assert dg.materialize([orders], partition_key=day, instance=old).success
        last = dg.materialize([totals], instance=old, selection=[totals])
    loads = adapter.list_loads()
    assert [(load.asset, load.partition) for load in loads] == [
        ("marts.totals", None),
        ("orders", "2026-01-01"),
        ("orders", "2026-01-02"),
    ]
    assert loads[0].run_id == last.run_id

    with home("new") as new:
        assert adapter.accept_loads(loads) == 3
        assert new.get_materialized_partitions(orders.key) == {"2026-01-01", "2026-01-02"}
        assert new.get_runs() == []
        # Moving on again keeps the first run and its time, and adds nothing here.
        assert adapter.list_loads() == loads
        assert adapter.accept_loads(loads) == 0


def test_a_day_the_new_instance_loaded_itself_is_kept(home) -> None:
    adapter = DagsterOrchestratorAdapter()
    with home("new") as new:
        result = dg.materialize([orders], partition_key="2026-01-01", instance=new)
        old = AssetLoad("orders", "2026-01-01", datetime(2026, 1, 3, tzinfo=UTC), "old-run")
        assert adapter.accept_loads([old]) == 0
        assert [load.run_id for load in adapter.list_loads()] == [result.run_id]
        # Another stack loaded the day again since, and the project moved back with it.
        newer = AssetLoad("orders", "2026-01-01", datetime(2999, 1, 1, tzinfo=UTC), "their-run")
        assert adapter.accept_loads([newer]) == 1
        assert adapter.list_loads() == [newer]


def test_a_staged_batch_is_a_load_only_once_published(home, tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("PHLO_PROJECT_PATH", str(tmp_path))
    reports = tmp_path / ".phlo" / "wap-reports"
    reports.mkdir(parents=True)
    (reports / "good.json").write_text('{"status": "promoted", "merge_state": "merged"}')
    (reports / "held.json").write_text('{"status": "promotion_blocked"}')

    def load(day: str, batch: str, instance: dg.DagsterInstance) -> str:
        tags = {"phlo/wap_branch": f"pipeline-run-{batch}"}
        return dg.materialize([orders], partition_key=day, instance=instance, tags=tags).run_id

    adapter = DagsterOrchestratorAdapter()
    with home("old") as old:
        published = load("2026-01-01", "good", old)
        for batch in ("held", "unknown"):
            load("2026-01-01", batch, old)
        load("2026-01-02", "held", old)
        assert [(load.partition, load.run_id) for load in adapter.list_loads()] == [
            ("2026-01-01", published)
        ]
        # A day that is only staged here still takes the load of another stack.
        moved = AssetLoad("orders", "2026-01-02", datetime(2026, 1, 3, tzinfo=UTC), "other")
        assert adapter.accept_loads([moved]) == 1


def test_accepted_loads_start_no_cron_run(home) -> None:
    now = datetime.now(UTC)
    condition = dg.AutomationCondition.on_cron("0 0 * * *")

    @dg.asset
    def source() -> None: ...

    @dg.asset(deps=[source], automation_condition=condition)
    def daily() -> None: ...

    definitions = dg.Definitions([source, daily])
    daily_only = dg.AssetSelection.assets(daily)
    with home("new") as new:
        first = dg.evaluate_automation_conditions(definitions, new, asset_selection=daily_only)
        DagsterOrchestratorAdapter().accept_loads(
            [AssetLoad(name, None, now - timedelta(days=9)) for name in ("source", "daily")]
        )
        second = dg.evaluate_automation_conditions(
            definitions, new, asset_selection=daily_only, cursor=first.cursor
        )
    assert (first.total_requested, second.total_requested) == (0, 0)


def test_a_machine_without_history_is_refused(tmp_path, monkeypatch) -> None:
    monkeypatch.delenv("DAGSTER_HOME", raising=False)
    monkeypatch.setenv("PHLO_PROJECT_PATH", str(tmp_path))
    with pytest.raises(PhloConfigError, match="no history on this machine"):
        DagsterOrchestratorAdapter().list_loads()
