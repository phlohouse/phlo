"""Retention enforcement is found by capability, never by engine name."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

import pytest

from phlo.capabilities import CapabilitySupport, TableStoreSpec, register_capability
from phlo.capabilities.registry import get_capability_registry
from phlo.exceptions import PhloConfigError
from phlo.retention import (
    RetentionPolicy,
    TablePolicy,
    resolve_enforcer,
    run_retention,
)

NOW = datetime(2026, 12, 3, 12, 0, tzinfo=UTC)


class FakeStore:
    """Counts and deletes rows older than a cutoff in memory."""

    def __init__(self, tables: dict[str, list[datetime]], *, expirable: int = 2) -> None:
        self.tables = tables
        self.expirable = expirable
        self.calls: list[tuple[str, Any]] = []

    def count_rows_older_than(self, *, table_name: str, column: str, cutoff: datetime, **_: Any):
        if table_name not in self.tables:
            raise LookupError(f"table {table_name} does not exist yet")
        return sum(1 for value in self.tables[table_name] if value < cutoff)

    def delete_rows_older_than(self, *, table_name: str, column: str, cutoff: datetime, **_: Any):
        self.calls.append(("delete", table_name))
        before = len(self.tables[table_name])
        self.tables[table_name] = [v for v in self.tables[table_name] if v >= cutoff]
        return {"rows_deleted": before - len(self.tables[table_name])}

    def expire_history(self, *, table_name: str, older_than_hours: int, dry_run: bool = True, **_):
        self.calls.append(("expire", (table_name, older_than_hours, dry_run)))
        return {
            "status": "planned" if dry_run else "succeeded",
            "snapshots_expired": self.expirable,
        }


@pytest.fixture(autouse=True)
def _clean_registry() -> Any:
    registry = get_capability_registry()
    registry.clear("table_store")
    yield
    registry.clear("table_store")


def _register(name: str, store: Any, **support: bool) -> None:
    register_capability(
        "table_store",
        TableStoreSpec(name=name, provider=store, support=CapabilitySupport(**support)),
    )


def _policy(table: str = "raw.events", *, snapshots: timedelta | None = None) -> TablePolicy:
    return TablePolicy(table, RetentionPolicy("ts", timedelta(days=30), snapshots), "test")


def _rows() -> dict[str, list[datetime]]:
    return {
        "raw.events": [NOW - timedelta(days=90), NOW - timedelta(days=45), NOW - timedelta(days=1)]
    }


def test_nothing_configured_resolves_nothing_and_deletes_nothing() -> None:
    report = run_retention([], now=NOW)
    assert report.outcomes == []
    assert report.enforcer is None


def test_no_installed_table_store_fails_from_the_capability_lookup() -> None:
    with pytest.raises(PhloConfigError, match="no table store is installed"):
        run_retention([_policy()], now=NOW)


def test_error_names_installed_stores_and_what_each_declares() -> None:
    _register("lake-a", FakeStore({}), supports_snapshots=True)
    with pytest.raises(PhloConfigError) as caught:
        run_retention([_policy()], now=NOW)
    assert "supports_row_delete" in str(caught.value)
    assert "lake-a (row delete: no, snapshot expiry: no)" in str(caught.value)


def test_snapshots_need_a_store_that_declares_expiry() -> None:
    _register("rows-only", FakeStore(_rows()), supports_row_delete=True)
    with pytest.raises(PhloConfigError, match="supports_snapshot_expiry"):
        run_retention([_policy(snapshots=timedelta(days=30))], now=NOW)


def test_any_declaring_plugin_works_without_core_naming_it() -> None:
    store = FakeStore(_rows())
    _register("somebody-elses-format", store, supports_row_delete=True)
    report = run_retention([_policy()], now=NOW)
    assert report.enforcer == "somebody-elses-format"
    assert report.rows == 2
    assert len(store.tables["raw.events"]) == 1


def test_dry_run_counts_and_changes_nothing() -> None:
    store = FakeStore(_rows())
    _register("fmt", store, supports_row_delete=True, supports_snapshot_expiry=True)
    report = run_retention([_policy(snapshots=timedelta(days=30))], dry_run=True, now=NOW)
    [outcome] = report.outcomes
    assert (outcome.status, outcome.rows) == ("would_delete", 2)
    assert outcome.snapshot_status == "planned"
    assert len(store.tables["raw.events"]) == 3
    assert [call[0] for call in store.calls] == ["expire"]
    assert store.calls[0][1] == ("raw.events", 720, True)


def test_real_run_deletes_old_rows_and_keeps_new_ones() -> None:
    store = FakeStore(_rows())
    _register("fmt", store, supports_row_delete=True, supports_snapshot_expiry=True)
    report = run_retention([_policy(snapshots=timedelta(days=30))], now=NOW)
    [outcome] = report.outcomes
    assert (outcome.status, outcome.rows, outcome.snapshots_expired) == ("deleted", 2, 2)
    assert store.tables["raw.events"] == [NOW - timedelta(days=1)]
    assert outcome.cutoff == (NOW - timedelta(days=30)).isoformat(timespec="seconds")


def test_nothing_older_than_the_window_is_a_noop() -> None:
    store = FakeStore({"raw.events": [NOW - timedelta(days=1)]})
    _register("fmt", store, supports_row_delete=True)
    report = run_retention([_policy()], now=NOW)
    assert report.outcomes[0].status == "nothing_to_delete"
    assert store.calls == []


def test_missing_table_is_skipped_and_other_tables_still_run() -> None:
    store = FakeStore(_rows())
    _register("fmt", store, supports_row_delete=True)
    report = run_retention([_policy("raw.absent"), _policy()], now=NOW)
    assert [o.status for o in report.outcomes] == ["skipped", "deleted"]
    assert not report.failed


def test_a_failing_table_is_reported_and_does_not_stop_the_rest() -> None:
    class Flaky(FakeStore):
        def count_rows_older_than(self, *, table_name: str, **kwargs: Any) -> int:
            if table_name == "raw.bad":
                raise RuntimeError("catalogue unreachable")
            return super().count_rows_older_than(table_name=table_name, **kwargs)

    _register("fmt", Flaky(_rows()), supports_row_delete=True)
    report = run_retention([_policy("raw.bad"), _policy()], now=NOW)
    assert [o.status for o in report.outcomes] == ["error", "deleted"]
    assert report.failed
    assert "catalogue unreachable" in (report.outcomes[0].detail or "")


def test_several_declaring_stores_need_a_configured_default() -> None:
    _register("a", FakeStore({}), supports_row_delete=True)
    _register("b", FakeStore({}), supports_row_delete=True)
    with pytest.raises(PhloConfigError, match="configured default"):
        resolve_enforcer()


def test_a_failed_expiry_plan_marks_the_table_as_an_error() -> None:
    class FailingExpiry(FakeStore):
        def expire_history(self, **_: Any):
            return {"status": "failed", "snapshots_expired": 0, "detail": "catalogue unreachable"}

    _register(
        "fmt", FailingExpiry(_rows()), supports_row_delete=True, supports_snapshot_expiry=True
    )
    report = run_retention([_policy(snapshots=timedelta(days=30))], dry_run=True, now=NOW)
    [outcome] = report.outcomes
    assert outcome.status == "error"
    assert outcome.snapshot_status == "failed"
    assert outcome.detail == "catalogue unreachable"
    assert report.failed


def _stored(table: str, store: str) -> TablePolicy:
    return TablePolicy(table, RetentionPolicy("ts", timedelta(days=30), store=store), "test")


def test_each_policy_runs_on_the_store_it_names() -> None:
    lake = FakeStore(_rows())
    serving = FakeStore({"marts.daily": [NOW - timedelta(days=60), NOW]})
    _register("lake", lake, supports_row_delete=True)
    _register("serving", serving, supports_row_delete=True)
    report = run_retention(
        [_stored("raw.events", "lake"), _stored("marts.daily", "serving")], now=NOW
    )
    assert [(o.table, o.store, o.rows) for o in report.outcomes] == [
        ("raw.events", "lake", 2),
        ("marts.daily", "serving", 1),
    ]
    assert report.enforcer == "lake, serving"
    assert lake.calls == [("delete", "raw.events")]
    assert serving.calls == [("delete", "marts.daily")]


def test_a_named_store_that_is_missing_or_undeclared_fails_before_any_delete() -> None:
    lake = FakeStore(_rows())
    _register("lake", lake, supports_row_delete=True)
    _register("plain", FakeStore({}))
    with pytest.raises(PhloConfigError, match="'plain', which does not declare"):
        run_retention([_policy(), _stored("raw.other", "plain")], now=NOW)
    with pytest.raises(PhloConfigError, match="'nowhere', which is not installed"):
        run_retention([_policy(), _stored("raw.other", "nowhere")], now=NOW)
    assert lake.calls == []


def test_unset_store_and_the_named_default_are_the_same_table() -> None:
    lake = FakeStore(_rows())
    _register("lake", lake, supports_row_delete=True)
    default = _policy()
    named = _stored("raw.events", "lake")
    report = run_retention([default, named], now=NOW)
    assert [(o.table, o.rows) for o in report.outcomes] == [("raw.events", 2)]
    assert lake.calls == [("delete", "raw.events")]
    other = TablePolicy(
        "raw.events", RetentionPolicy("ts", timedelta(days=5), store="lake"), "phlo.yaml"
    )
    with pytest.raises(PhloConfigError, match="two different retention policies"):
        run_retention([default, other], now=NOW)


def test_the_report_counts_removed_files_only_when_the_store_reports_them(
    capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    from phlo.cli.commands.retention import _print

    monkeypatch.setenv("COLUMNS", "200")

    table = {
        "table": "raw.events",
        "status": "deleted",
        "rows": 2,
        "cutoff": "2026-12-01T00:00:00+00:00",
        "column": "ts",
        "snapshot_status": "succeeded",
        "snapshots_expired": 0,
    }
    _print({"dry_run": False, "enforcer": "iceberg", "rows": 2, "tables": [table]})
    run = capsys.readouterr().out
    assert "(0 expired)" in run
    assert "Unused files" not in run
    _print(
        {
            "dry_run": True,
            "enforcer": "iceberg",
            "rows": 2,
            "tables": [{**table, "files_removed": 13}],
        }
    )
    planned = capsys.readouterr().out
    assert "Unused files" in planned and "13" in planned


def test_expiry_that_is_blocked_fails_the_run() -> None:
    """The deleted rows can still be read from old versions, so the job must not pass."""

    class Blocked(FakeStore):
        def expire_history(self, **_: Any):
            return {"status": "blocked", "snapshots_expired": 0, "detail": "too many files"}

    _register("fmt", Blocked(_rows()), supports_row_delete=True, supports_snapshot_expiry=True)
    report = run_retention([_policy(snapshots=timedelta(days=30))], now=NOW)

    assert report.failed is True
    assert report.outcomes[0].detail == "too many files"


def test_snapshot_expiry_rounds_up_sub_second_durations() -> None:
    recorded_hours: list[int] = []

    class RecordingStore(FakeStore):
        def expire_history(
            self, *, table_name: str, older_than_hours: int, dry_run: bool = True, **_
        ):
            recorded_hours.append(older_than_hours)
            return {"status": "planned" if dry_run else "succeeded", "snapshots_expired": 0}

    _register(
        "fmt", RecordingStore(_rows()), supports_row_delete=True, supports_snapshot_expiry=True
    )
    run_retention(
        [_policy(snapshots=timedelta(hours=1, microseconds=500_000))],
        dry_run=True,
        now=NOW,
    )
    assert recorded_hours == [2]
