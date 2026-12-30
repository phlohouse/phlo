"""A whole try: two copies, one run, a comparison, and nothing left behind on failure."""

from __future__ import annotations

from dataclasses import replace
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING, Any

import pytest

from phlo.capabilities.interfaces import PrivateRunAsset
from phlo.capabilities.lake_copies import LAKE_COPY_DAYS
from phlo.capabilities.refs import is_try_ref, new_try_ref
from phlo.capabilities.registry import get_capability_registry
from phlo.capabilities.specs import PartitionSpec
from phlo.exceptions import PhloConfigError
from phlo.tries import (
    TryRecord,
    discard_try,
    drop_expired_tries,
    list_records,
    plan_try,
    read_record,
    run_try,
    sample_try,
)
from phlo.tries.records import write_record
from tests.tries.conftest import LIVE, Lake, Orchestrator, model

if TYPE_CHECKING:
    from pathlib import Path

ASSETS = [model("clean", unique_key=["id"]), model("daily", "clean", unique_key=["country"])]
CLEAN = "SELECT * FROM (VALUES (1, 'GB', 10), (2, 'GB', 5), (3, 'DE', 7)) t(id, country, amount)"
DAILY = "SELECT country, sum(amount)::BIGINT AS amount FROM {raw}.clean GROUP BY 1"


@pytest.fixture(autouse=True)
def _live(project: Path, lake: Lake, orchestrator: Orchestrator) -> None:
    lake.build(LIVE, "clean", CLEAN)
    lake.build(LIVE, "daily", DAILY)
    orchestrator.builds = {"clean": f"{CLEAN} WHERE id <> 2", "daily": DAILY}


@pytest.mark.parametrize(
    ("spec", "partition", "says"),
    [
        (None, "2026-12-21", "clean is built whole"),
        (PartitionSpec(kind="daily"), "banana", "'banana' is not a day"),
    ],
)
def test_a_partition_that_cannot_be_built_is_refused_before_a_copy_is_made(
    lake: Lake, orchestrator: Orchestrator, spec: PartitionSpec | None, partition: str, says: str
) -> None:
    assets = [replace(asset, partitions=spec) for asset in ASSETS]
    with pytest.raises(PhloConfigError, match=says):
        run_try(plan_try(assets, "clean"), assets, partition=partition)
    assert (orchestrator.runs, lake.refs) == ([], [])


def _live_rows(lake: Lake, table: str) -> int:
    return lake.query(f'SELECT count(*) FROM "{lake.catalog(LIVE)}".raw.{table}').rows[0][0]


def test_a_try_compares_its_models_and_leaves_the_live_tables_alone(
    lake: Lake, orchestrator: Orchestrator
) -> None:
    days = [replace(asset, partitions=PartitionSpec(kind="daily")) for asset in ASSETS]
    record = run_try(plan_try(days, "clean"), days, partition="2026-12-21")

    assert (record.name, record.status, record.partition) == ("clean-1", "success", "2026-12-21")
    assert orchestrator.runs == [(["clean", "daily"], record.ref, "2026-12-21")]
    clean, daily = record.comparisons
    assert (clean.table, clean.added, clean.removed, clean.changed) == ("raw.clean", 0, 1, 0)
    assert (daily.changed, daily.changed_columns) == (1, {"amount": 1})
    assert sample_try(record)["raw.daily"]["changed"] == [
        {"key": {"country": "GB"}, "changes": {"amount": [15, 10]}}
    ]
    assert _live_rows(lake, "clean") == 3
    assert all(is_try_ref(ref) for ref in lake.refs)
    assert read_record("clean-1").to_dict() == record.to_dict()


def test_live_changes_after_the_try_do_not_change_what_before_means(lake: Lake) -> None:
    record = run_try(plan_try(ASSETS, "clean"), ASSETS)
    lake.build(LIVE, "clean", "SELECT 9 AS id, 'XX' AS country, 0 AS amount")

    assert [row["id"] for row in sample_try(record)["raw.clean"]["removed"]] == [2]


def test_the_record_holds_no_table_values(project: Path) -> None:
    run_try(plan_try(ASSETS, "clean"), ASSETS)
    text = (project / ".phlo" / "tries" / "clean-1.json").read_text(encoding="utf-8")
    assert "GB" not in text


def test_a_failed_model_is_reported_and_the_rest_is_still_compared(
    orchestrator: Orchestrator,
) -> None:
    orchestrator.builds["daily"] = lambda ref: PrivateRunAsset("daily", "failed", error="no column")

    record = run_try(plan_try(ASSETS, "clean"), ASSETS)

    assert record.status == "failed"
    assert [item.table for item in record.comparisons] == ["raw.clean"]
    assert record.assets[1]["error"] == "no column"


def test_a_model_whose_test_failed_is_compared(lake: Lake, orchestrator: Orchestrator) -> None:
    def build(ref: str) -> PrivateRunAsset:
        lake.build(ref, "clean", f"{CLEAN} WHERE id = 1")
        return PrivateRunAsset("clean", "failed", error="unique", failed_checks=("unique",))

    orchestrator.builds["clean"] = build
    record = run_try(plan_try(ASSETS, "clean"), ASSETS)
    assert (record.status, record.comparisons[0].removed) == ("failed", 2)


def test_a_run_that_cannot_start_leaves_no_copy_and_no_record(
    lake: Lake, orchestrator: Orchestrator
) -> None:
    del orchestrator.builds["clean"]
    with pytest.raises(KeyError):
        run_try(plan_try(ASSETS, "clean"), ASSETS)
    assert (lake.refs, lake.provisioned, list_records()) == ([], set(), [])


def test_the_users_key_wins_and_an_unusable_one_is_said() -> None:
    plan = plan_try(ASSETS, "clean")
    assert run_try(plan, ASSETS, key=["id", "country"]).comparisons[0].key == ["id", "country"]
    record = run_try(plan, ASSETS, key=["nope"])
    assert record.comparisons[0].key == []
    assert any("nope was not used" in warning for warning in record.warnings)


def test_discard_removes_both_copies_and_the_record(lake: Lake) -> None:
    first = run_try(plan_try(ASSETS, "clean"), ASSETS)
    second = run_try(plan_try(ASSETS, "clean"), ASSETS)

    discard_try(first)

    assert lake.refs == [second.base_ref, second.ref]
    assert [record.name for record in list_records()] == ["clean-2"]
    with pytest.raises(PhloConfigError, match="clean-2"):
        read_record("clean-1")


def test_old_tries_and_copies_without_a_record_are_dropped(lake: Lake) -> None:
    old = datetime.now(UTC).replace(microsecond=0) - timedelta(days=LAKE_COPY_DAYS)
    kept = run_try(plan_try(ASSETS, "clean"), ASSETS)
    expired = TryRecord(
        name="clean-9",
        model="clean",
        ref=new_try_ref("clean-9", old),
        base_ref=new_try_ref("clean-9-base", old),
        created_at=old,
    )
    write_record(expired)
    orphan = new_try_ref("orphan-1", old)
    for ref in (expired.ref, expired.base_ref, orphan):
        lake.create_lake_copy(ref, source=LIVE)

    assert drop_expired_tries() == ["clean-9", orphan]
    assert lake.refs == [kept.base_ref, kept.ref]


def test_a_live_table_older_than_what_it_reads_is_pointed_out(
    lake: Lake, monkeypatch: pytest.MonkeyPatch
) -> None:
    written = {"raw.clean": "2026-12-22T10:00:00", "raw.daily": "2026-12-21T10:00:00"}

    def list_snapshots(*, table_name: str, limit: int) -> list[dict[str, Any]]:
        return [{"timestamp": written[table_name]}]

    monkeypatch.setattr(lake, "list_snapshots", list_snapshots, raising=False)
    (warning,) = run_try(plan_try(ASSETS, "clean"), ASSETS).warnings
    assert "daily is older than clean" in warning


class _Bare:
    """Declares nothing a try needs."""


@pytest.mark.parametrize("kind", ["table_store", "query_engine"])
def test_a_store_or_engine_without_the_capability_refuses_before_anything_runs(
    kind: str, lake: Lake, orchestrator: Orchestrator
) -> None:
    from phlo.capabilities import TableStoreSpec, register_capability
    from phlo.capabilities.specs import QueryEngineSpec

    get_capability_registry().clear(kind)
    bare: Any = _Bare()
    spec = TableStoreSpec("bare", bare) if kind == "table_store" else QueryEngineSpec("bare", bare)
    register_capability(kind, spec)

    with pytest.raises(PhloConfigError, match="'bare'.*private copy"):
        run_try(plan_try(ASSETS, "clean"), ASSETS)
    assert (orchestrator.runs, lake.refs, list_records()) == ([], [], [])


def test_an_orchestrator_without_the_capability_refuses(
    lake: Lake, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("phlo.orchestrators.selection.get_active_orchestrator", _Bare)
    monkeypatch.setattr("phlo.orchestrators.selection.active_orchestrator_name", lambda: "bare")
    with pytest.raises(PhloConfigError, match="'bare' orchestrator cannot run"):
        run_try(plan_try(ASSETS, "clean"), ASSETS)
    assert lake.refs == []


def test_a_name_never_leaves_the_records_folder() -> None:
    for name in ("../secrets-1", "/etc/passwd-1", "clean"):
        with pytest.raises(PhloConfigError, match="no try called"):
            read_record(name)


def test_a_missing_column_gets_the_name_it_most_likely_means(
    lake: Lake, orchestrator: Orchestrator
) -> None:
    said = 'Binder Error: Referenced column "amounts" not found in FROM clause!'
    orchestrator.builds["daily"] = lambda _ref: PrivateRunAsset("daily", "failed", 0.1, said)
    record = run_try(plan_try(ASSETS, "clean"), ASSETS)
    assert [asset["instead"] for asset in record.assets] == [
        None,
        {"column": "amounts", "use": "amount"},
    ]
    said = said.replace("amounts", "colour")
    record = run_try(plan_try(ASSETS, "clean"), ASSETS)
    assert record.assets[1]["instead"] is None


def test_only_files_in_the_project_can_meet_its_next_scheduled_run(
    orchestrator: Orchestrator, monkeypatch: pytest.MonkeyPatch
) -> None:
    run = orchestrator.run_privately
    at = datetime(2026, 12, 29, 6, tzinfo=UTC)
    monkeypatch.setattr(
        orchestrator,
        "run_privately",
        lambda *args, **kwargs: replace(run(*args, **kwargs), next_scheduled=at),
    )
    (warning,) = run_try(plan_try(ASSETS, "clean"), ASSETS).warnings
    assert "2026-12-29 06:00 UTC" in warning
    # A change is kept beside the files until it goes live.
    change = ("clean-1", "0" * 64)
    assert run_try(plan_try(ASSETS, "clean"), ASSETS, change=change).warnings == []
