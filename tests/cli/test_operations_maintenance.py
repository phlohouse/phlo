"""Tests for the guarded plan-first maintenance CLI (Plan 010)."""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from typing import TYPE_CHECKING, Any

import pytest
from click.testing import CliRunner

from phlo.cli.commands.operations import maintenance_group
from phlo.config import _get_config
from phlo.operations.maintenance import maintenance_plan_digest

if TYPE_CHECKING:
    from pathlib import Path


def _signed(plan: dict[str, Any], *, expires_in: timedelta = timedelta(hours=1)) -> dict[str, Any]:
    """Seal a hand-written plan the way ``plan_maintenance`` does."""
    now = datetime.now(UTC)
    plan = {
        **plan,
        "provider_token": str(plan.pop("plan_token", None) or plan.get("before_revision")),
        "planned_at": now.isoformat(),
        "expires_at": (now + expires_in).isoformat(),
    }
    plan["plan_token"] = maintenance_plan_digest(plan)
    return plan


def _plan(
    table: str = "lake.orders", operation: str = "compact", token: str = "plan-tok-1"
) -> dict[str, Any]:
    return _signed(
        {
            "operation": operation,
            "table_name": table,
            "ref": "main",
            "plan_token": token,
            "before_revision": 7,
            "thresholds": {"target_size_mb": 512},
        }
    )


def _plan_json(**kwargs: Any) -> str:
    return json.dumps(_plan(**kwargs))


def _compact_result(**kwargs: Any) -> dict[str, Any]:
    """Fake store compaction: dry-run returns a plan, execute returns a result."""
    if kwargs.get("dry_run"):
        return {
            "operation": "compact",
            "table_name": kwargs["table_name"],
            "ref": kwargs.get("override_ref") or "main",
            "accepted": True,
            "status": "planned",
            "before_revision": 7,
            "plan_token": "plan-tok-1",
            "planned": {"before_snapshot_id": 7},
            "thresholds": {"target_size_mb": 512},
        }
    return {"accepted": True, "status": "succeeded", "operation": "compact"}


@pytest.fixture()
def provider(monkeypatch):
    from phlo_iceberg.plugin import IcebergResourceProvider

    from phlo.capabilities.registry import clear_capabilities, register_capability

    spec = IcebergResourceProvider().get_table_stores()[0]
    store = spec.provider
    monkeypatch.setattr(store, "compact", _compact_result)
    monkeypatch.setattr(
        store,
        "expire_snapshots",
        lambda **kwargs: {
            "accepted": True,
            "status": "noop",
            "operation": "expire_snapshots",
        },
    )
    clear_capabilities("table_store")
    clear_capabilities("maintenance_executor")
    register_capability("table_store", spec)
    monkeypatch.setattr("phlo.operations.maintenance.discover_capabilities", lambda: None)
    yield store
    clear_capabilities("table_store")
    clear_capabilities("maintenance_executor")


def _invoke(args: list[str], journal_dir: Path | None = None) -> Any:
    return CliRunner().invoke(
        maintenance_group,
        args if "--json" in args else [*args, "--json"],
        env={"PHLO_OPERATIONS_JOURNAL_DIR": str(journal_dir)} if journal_dir else {},
    )


def test_plan_returns_json_without_mutation(provider) -> None:
    result = _invoke(["plan", "--operation", "compact", "--table", "lake.orders"])
    assert result.exit_code == 0
    payload = json.loads(result.output)["data"]
    assert payload["provider_token"] == "plan-tok-1"
    assert payload["plan_token"] == maintenance_plan_digest(payload)
    planned_at = datetime.fromisoformat(payload["planned_at"])
    assert datetime.fromisoformat(payload["expires_at"]) - planned_at == timedelta(hours=1)


@pytest.mark.parametrize("operation", ["compact", "snapshot_expiry"])
def test_real_iceberg_planning_rejection_is_a_cli_error(provider, monkeypatch, tmp_path, operation):
    from phlo_iceberg.resource import IcebergResource

    method = "compact" if operation == "compact" else "expire_snapshots"
    monkeypatch.setattr(provider, method, getattr(IcebergResource, method).__get__(provider))

    def unexpected_metadata(*_args, **_kwargs):
        raise AssertionError("Invalid planning input must not reach metadata")

    monkeypatch.setattr(provider, "_compaction_metadata", unexpected_metadata)
    monkeypatch.setattr(provider, "get_catalog", unexpected_metadata)
    journal_dir = tmp_path / "journal"
    result = _invoke(["plan", "--operation", operation, "--table", "raw.events.extra"], journal_dir)
    assert result.exit_code == 1
    assert "invalid_maintenance_input" in result.output
    assert operation in result.output
    assert "namespace.table" in result.output
    assert not journal_dir.exists()


def test_plan_fails_without_store(monkeypatch) -> None:
    monkeypatch.setattr(
        "phlo.operations.maintenance.resolve_capability", lambda _kind, _name=None: None
    )
    result = _invoke(["plan", "--operation", "compact", "--table", "x"])
    assert result.exit_code != 0
    assert "no table store is selected" in result.output


@pytest.mark.parametrize(
    "expect_success", [True, False], ids=["matching-token", "mismatched-token"]
)
def test_apply_checks_confirmation_token(provider, tmp_path, expect_success):
    plan = _plan()
    p = tmp_path / "plan.json"
    p.write_text(json.dumps(plan))
    result = _invoke(
        [
            "apply",
            "--plan",
            str(p),
            "--confirmation-token",
            plan["plan_token"] if expect_success else "plan-tok-1",
        ],
        journal_dir=tmp_path / "journal",
    )
    if expect_success:
        assert result.exit_code == 0, result.output
    else:
        assert result.exit_code != 0
        assert "confirmation token does not match the plan token" in result.output


def test_apply_keeps_its_journal_in_the_project(provider, tmp_path, monkeypatch) -> None:
    monkeypatch.chdir(tmp_path)
    (tmp_path / ".phlo").mkdir()
    plan = _plan()
    p = tmp_path / "plan.json"
    p.write_text(json.dumps(plan))
    result = _invoke(["apply", "--plan", str(p), "--confirmation-token", plan["plan_token"]])
    assert result.exit_code == 0, result.output
    assert list((tmp_path / ".phlo" / "operations-journal").iterdir())


def test_apply_fails_closed_without_a_durable_journal(provider, tmp_path, monkeypatch) -> None:
    monkeypatch.chdir(tmp_path)
    plan = _plan()
    p = tmp_path / "plan.json"
    p.write_text(json.dumps(plan))
    result = _invoke(["apply", "--plan", str(p), "--confirmation-token", plan["plan_token"]])
    assert result.exit_code != 0
    assert "PHLO_OPERATIONS_JOURNAL_DIR" in result.output


def test_apply_rejects_an_unknown_maintenance_operation(provider, tmp_path) -> None:
    p = tmp_path / "orphan-plan.json"
    p.write_text(
        json.dumps(
            {"operation": "orphan_delete", "table_name": "t", "ref": "main", "plan_token": "tok"}
        )
    )
    result = _invoke(
        ["apply", "--plan", str(p), "--confirmation-token", "tok"],
        journal_dir=tmp_path / "journal",
    )
    assert result.exit_code != 0
    assert "unknown_maintenance_operation" in result.output


def test_orphan_cleanup_plans_and_applies_through_the_table_store(
    provider, monkeypatch, tmp_path
) -> None:
    from phlo.capabilities import MaintenanceExecutorSpec
    from phlo.capabilities.registry import register_capability

    calls: list[dict[str, Any]] = []

    def cleanup(**kwargs):
        calls.append(kwargs)
        if kwargs["dry_run"]:
            return {
                "operation": "cleanup_orphan_files",
                "table_name": kwargs["table_name"],
                "ref": "main",
                "status": "planned",
                "accepted": True,
                "plan_token": "orphan-tok",
                "before_revision": 7,
                "planned": {
                    "before_snapshot_id": 7,
                    "retention_hours": kwargs["retention_hours"],
                    "catalog": kwargs["catalog"],
                    "max_affected_objects": kwargs["max_affected_objects"],
                    "max_affected_bytes": kwargs["max_affected_bytes"],
                },
            }
        return {"status": "succeeded", "accepted": True, "affected": {"deleted_files": 2}}

    monkeypatch.setattr(provider, "cleanup_orphan_files", cleanup)

    class Executor:
        def for_ref(self, ref):
            raise AssertionError("orphan cleanup must not resolve an engine executor")

    register_capability(
        "maintenance_executor", MaintenanceExecutorSpec(name="engine", provider=Executor())
    )
    planned = _invoke(
        [
            "plan",
            "--operation",
            "orphan_cleanup",
            "--table",
            "raw.events",
            "--retention-hours",
            "48",
        ]
    )
    assert planned.exit_code == 0, planned.output
    p = tmp_path / "plan.json"
    p.write_text(planned.output)
    applied = _invoke(
        [
            "apply",
            "--plan",
            str(p),
            "--confirmation-token",
            json.loads(planned.output)["data"]["plan_token"],
        ],
        journal_dir=tmp_path / "journal",
    )
    assert applied.exit_code == 0, applied.output
    execute = calls[-1]
    assert execute["dry_run"] is False
    assert execute["confirmation_token"] == "orphan-tok"
    assert execute["expected_snapshot_id"] == 7
    assert execute["retention_hours"] == 48
    assert "retain_last" not in execute and "executor" not in execute


def test_plan_defaults_to_human_summary_and_supports_envelope(provider):
    args = ["plan", "--operation", "compact", "--table", "lake.orders"]
    human = CliRunner().invoke(maintenance_group, args)
    assert human.exit_code == 0, human.output
    assert "Maintenance plan: compact on lake.orders" in human.output
    assert "No changes applied" in human.output
    machine = CliRunner().invoke(maintenance_group, [*args, "--json"])
    assert machine.exit_code == 0, machine.output
    payload = json.loads(machine.stdout)
    assert payload["status"] == "planned"
    assert payload["data"]["provider_token"] == "plan-tok-1"
    assert "Expires at: " in human.output


@pytest.mark.parametrize("status", ["blocked", "failed"])
@pytest.mark.parametrize("output_args", [[], ["--json"]])
def test_apply_rejected_provider_result_is_failure(provider, tmp_path, status, output_args):
    from phlo.capabilities.maintenance import MaintenanceOperationResult, MaintenanceOperationState

    evidence = MaintenanceOperationResult(
        operation="compact",
        table_name="lake.orders",
        ref="main",
        dry_run=False,
        status=MaintenanceOperationState(status),
        accepted=False,
        executed=False,
        failure={"reason": "precondition_failed"},
    )
    provider.compact = lambda **kwargs: evidence
    plan = _plan()
    plan_path = tmp_path / "plan.json"
    plan_path.write_text(json.dumps(plan))
    journal_dir = tmp_path / "journal"
    result = CliRunner().invoke(
        maintenance_group,
        [
            "apply",
            "--plan",
            str(plan_path),
            "--confirmation-token",
            plan["plan_token"],
            *output_args,
        ],
        env={"PHLO_OPERATIONS_JOURNAL_DIR": str(journal_dir)},
    )
    assert result.exit_code == 1, result.output
    if "--json" in output_args:
        payload = json.loads(result.stdout)
        assert payload["status"] == "error"
        assert payload["reason_code"] == "maintenance_rejected"
        assert payload["data"] == evidence.to_dict()
    elif output_args:
        assert json.loads(result.stdout) == evidence.to_dict()
    else:
        assert status in result.stdout
    entry = json.loads(next(journal_dir.glob("*.json")).read_text())
    assert entry["state"] == "failed"
    assert entry["result"] == evidence.to_dict()


def test_blocked_plan_is_not_reported_as_planned(provider):
    from phlo.capabilities.maintenance import MaintenanceOperationResult, MaintenanceOperationState

    provider.compact = lambda **kwargs: MaintenanceOperationResult(
        operation="compact",
        table_name="lake.orders",
        ref="main",
        dry_run=True,
        status=MaintenanceOperationState.BLOCKED,
        accepted=False,
        executed=False,
        failure={"reason": "active_writer"},
    )
    result = _invoke(["plan", "--operation", "compact", "--table", "lake.orders", "--json"])
    assert result.exit_code == 1, result.output
    payload = json.loads(result.stdout)
    assert payload["status"] == "error"
    assert payload["data"]["status"] == "blocked"


def test_apply_snapshot_expiry_replays_plan_parameters(provider, tmp_path) -> None:
    """Apply must replay plan-time parameters so the recomputed token matches."""
    captured: dict[str, Any] = {}
    provider.expire_snapshots = lambda **kwargs: (
        captured.update(kwargs)
        or {
            "accepted": True,
            "status": "noop",
            "operation": "expire_snapshots",
        }
    )
    plan = _signed(
        {
            "operation": "snapshot_expiry",
            "table_name": "lake.orders",
            "ref": "main",
            "plan_token": "tok-expiry",
            "before_revision": 42,
            "planned": {
                "before_snapshot_id": 42,
                "retention_hours": 720,
                "retain_last": 3,
                "catalog": "iceberg",
            },
        }
    )
    plan_path = tmp_path / "plan.json"
    plan_path.write_text(json.dumps(plan))
    result = _invoke(
        ["apply", "--plan", str(plan_path), "--confirmation-token", plan["plan_token"]],
        journal_dir=tmp_path / "journal",
    )
    assert result.exit_code == 0, result.output
    assert captured["dry_run"] is False
    assert captured["confirmation_token"] == "tok-expiry"
    assert captured["expected_snapshot_id"] == 42
    assert captured["retention_hours"] == 720
    assert captured["retain_last"] == 3


def test_apply_journals_each_exact_plan_for_the_authorized_principal(provider, tmp_path) -> None:
    """A fresh plan for the same table applies again; the same plan twice is refused."""
    journal_dir = tmp_path / "journal"
    env = {"PHLO_OPERATIONS_JOURNAL_DIR": str(journal_dir), "PHLO_AUTH_SUBJECT": "ops@example.com"}
    plans = {}
    digests = {}
    for token in ("plan-tok-1", "plan-tok-2"):
        plan = _plan(token=token)
        digests[token] = plan["plan_token"]
        plans[token] = tmp_path / f"{token}.json"
        plans[token].write_text(json.dumps(plan))

    def apply(token: str) -> Any:
        return CliRunner().invoke(
            maintenance_group,
            [
                "apply",
                "--plan",
                str(plans[token]),
                "--confirmation-token",
                digests[token],
            ],
            env=env,
        )

    first = apply("plan-tok-1")
    assert first.exit_code == 0, first.output
    second = apply("plan-tok-2")
    assert second.exit_code == 0, second.output
    entries = [json.loads(path.read_text()) for path in sorted(journal_dir.glob("*.json"))]
    assert sorted(entry["operation_id"] for entry in entries) == sorted(
        f"compact:lake.orders:main:{digest}" for digest in digests.values()
    )
    assert {entry["subject"] for entry in entries} == {"ops@example.com"}
    assert {entry["state"] for entry in entries} == {"succeeded"}

    repeat = apply("plan-tok-2")
    assert repeat.exit_code != 0
    assert "conflicting_claim" in repeat.output


@pytest.mark.parametrize("phase", ["preflight", "submission"])
def test_real_iceberg_submission_ambiguity_fences_fresh_plans(
    provider, monkeypatch, tmp_path, phase
):
    from phlo_iceberg.resource import IcebergResource
    from phlo_trino.plugin import TrinoResourceProvider
    from phlo_trino.resource import TrinoResource

    from phlo.capabilities.registry import register_capability
    from phlo.operations.journal_store import FileOperationJournalStore

    resource = IcebergResource(ref="review")
    monkeypatch.setattr(
        resource,
        "_compaction_metadata",
        lambda *_args: (41, {"file_count": 4, "snapshot_count": 2}),
    )
    submissions = []

    def execute(self, sql, **kwargs):
        assert self._resolved_ref() == "review"
        if sql.startswith("SELECT") and phase != "preflight":
            return [(41,)]
        submissions.append(sql)
        raise ConnectionError("reset")

    provider.compact = resource.compact
    register_capability(
        "maintenance_executor", TrinoResourceProvider().get_maintenance_executors()[0]
    )
    monkeypatch.setattr(TrinoResource, "execute", execute)
    journal_dir = tmp_path / "journal"
    plan_path = tmp_path / "plan.json"

    plans = {
        name: _signed(
            {
                "operation": "compact",
                "table_name": "raw.events",
                "ref": "review",
                "plan_token": name,
                "before_revision": 41,
            }
        )
        for name in ("original", "fresh")
    }

    def apply(name):
        plan_path.write_text(json.dumps(plans[name]))
        return _invoke(
            ["apply", "--plan", str(plan_path), "--confirmation-token", plans[name]["plan_token"]],
            journal_dir,
        )

    first = apply("original")
    assert first.exit_code == 1, first.output
    evidence = json.loads(first.stdout)["data"]
    assert evidence["status"] == "failed"
    assert evidence["failure"]["outcome"] == (
        "unknown" if phase == "submission" else "not_submitted"
    )
    entry = FileOperationJournalStore(journal_dir).read(
        f"compact:raw.events:review:{plans['original']['plan_token']}"
    )
    assert entry.state == ("unknown" if phase == "submission" else "failed")
    assert entry.result == evidence
    assert apply("original").exit_code == 1
    fresh = apply("fresh")
    assert fresh.exit_code == 1
    if phase == "submission":
        assert "conflicting_claim" in fresh.output
        assert submissions == ['ALTER TABLE "raw"."events" EXECUTE optimize']
    else:
        assert len(submissions) == 2
        assert all(sql.startswith("SELECT") for sql in submissions)


def test_real_iceberg_stale_zero_revision_is_not_dropped(provider, monkeypatch, tmp_path):
    from phlo_iceberg.resource import IcebergResource

    provider.compact = IcebergResource.compact.__get__(provider)
    monkeypatch.setattr(provider, "_compaction_metadata", lambda *_: (0, {"file_count": 4}))
    planned = _invoke(["plan", "--operation", "compact", "--table", "raw.events"])
    assert planned.exit_code == 0, planned.output
    plan = json.loads(planned.output)["data"]
    assert plan["provider_token"] == "0"
    path = tmp_path / "plan.json"
    path.write_text(json.dumps(plan), encoding="utf-8")
    monkeypatch.setattr(provider, "_compaction_metadata", lambda *_: (1, {"file_count": 4}))
    applied = _invoke(
        ["apply", "--plan", str(path), "--confirmation-token", plan["plan_token"]],
        tmp_path / "journal",
    )
    assert applied.exit_code == 1, applied.output
    assert json.loads(applied.output)["data"]["failure"]["code"] == "concurrent_change_detected"


def test_real_iceberg_expiry_plan_applies_with_nondefault_parameters(
    provider, monkeypatch, tmp_path
):
    from types import SimpleNamespace

    from phlo_iceberg.resource import IcebergResource

    snapshot = SimpleNamespace(snapshot_id=42, timestamp_ms=1)
    table = SimpleNamespace(
        snapshots=lambda: [snapshot],
        current_snapshot=lambda: snapshot,
        refs=lambda: {"main": snapshot},
    )
    provider.expire_snapshots = IcebergResource.expire_snapshots.__get__(provider)
    monkeypatch.setattr(
        provider, "get_catalog", lambda **_: SimpleNamespace(load_table=lambda _: table)
    )
    monkeypatch.setattr(
        "phlo_iceberg.resource.get_table_stats", lambda **_: {"current_snapshot_id": 42}
    )
    planned = _invoke(
        [
            "plan",
            "--operation",
            "snapshot_expiry",
            "--table",
            "raw.events",
            "--ref",
            "review",
            "--catalog",
            "review_catalog",
            "--retention-hours",
            "720",
            "--retain-last",
            "3",
            "--max-affected-objects",
            "17",
            "--max-affected-bytes",
            "123456",
        ]
    )
    assert planned.exit_code == 0, planned.output
    plan = json.loads(planned.output)["data"]
    assert plan["operation"] == "expire_snapshots"
    assert plan["planned"]["retention_hours"] == 720
    assert plan["planned"]["retain_last"] == 3
    path = tmp_path / "expiry.json"
    path.write_text(json.dumps(plan), encoding="utf-8")
    applied = _invoke(
        ["apply", "--plan", str(path), "--confirmation-token", plan["plan_token"]],
        tmp_path / "journal",
    )
    assert applied.exit_code == 0, applied.output
    result = json.loads(applied.output)["data"]
    assert result["status"] == "noop"
    assert result["operation_id"] == f"snapshot_expiry:raw.events:review:{plan['plan_token']}"
    for key in (
        "retention_hours",
        "retain_last",
        "catalog",
        "max_affected_objects",
        "max_affected_bytes",
    ):
        assert result["planned"][key] == plan["planned"][key]


def test_a_short_retention_window_is_planned_with_a_warning(provider, monkeypatch) -> None:
    monkeypatch.setattr(
        provider,
        "expire_snapshots",
        lambda **kwargs: {
            "accepted": True,
            "status": "planned",
            "operation": "expire_snapshots",
            "plan_token": "plan-tok-2",
            "planned": {"retention_hours": kwargs.get("retention_hours")},
        },
    )

    result = CliRunner().invoke(
        maintenance_group,
        [
            "plan",
            "--operation",
            "snapshot_expiry",
            "--table",
            "raw.events",
            "--retention-hours",
            "24",
        ],
    )

    assert result.exit_code == 0, result.output
    assert "Warning: retention of 24h is shorter than the recommended 168h" in result.stderr
    assert "Confirmation token: " in result.output
    assert "plan-tok-2" not in result.output


def test_compaction_never_warns_about_retention(provider) -> None:
    result = CliRunner().invoke(
        maintenance_group,
        [
            "plan",
            "--operation",
            "compact",
            "--table",
            "lake.orders",
            "--retention-hours",
            "24",
        ],
    )

    assert result.exit_code == 0, result.output
    assert "Warning" not in result.stderr


def test_apply_refuses_an_expired_plan(provider, tmp_path) -> None:
    plan = _signed(
        {"operation": "compact", "table_name": "lake.orders", "ref": "main", "before_revision": 7},
        expires_in=timedelta(seconds=-1),
    )
    path = tmp_path / "plan.json"
    path.write_text(json.dumps(plan))
    result = _invoke(
        ["apply", "--plan", str(path), "--confirmation-token", plan["plan_token"]],
        tmp_path / "journal",
    )
    assert result.exit_code != 0
    assert "plan_expired" in result.output
    assert not (tmp_path / "journal").exists()


def test_apply_refuses_a_plan_whose_expiry_was_edited(provider, tmp_path) -> None:
    plan = _signed(
        {"operation": "compact", "table_name": "lake.orders", "ref": "main", "before_revision": 7},
        expires_in=timedelta(seconds=-1),
    )
    token = plan["plan_token"]
    plan["expires_at"] = (datetime.now(UTC) + timedelta(days=1)).isoformat()
    path = tmp_path / "plan.json"
    path.write_text(json.dumps(plan))
    result = _invoke(
        ["apply", "--plan", str(path), "--confirmation-token", token], tmp_path / "journal"
    )
    assert result.exit_code != 0
    assert "confirmation token does not match the plan token" in result.output


def test_apply_refuses_a_plan_without_expiry(provider, tmp_path) -> None:
    plan = {
        "operation": "compact",
        "table_name": "lake.orders",
        "ref": "main",
        "before_revision": 7,
        "provider_token": "7",
    }
    plan["plan_token"] = maintenance_plan_digest(plan)
    path = tmp_path / "plan.json"
    path.write_text(json.dumps(plan))
    result = _invoke(
        ["apply", "--plan", str(path), "--confirmation-token", plan["plan_token"]],
        tmp_path / "journal",
    )
    assert result.exit_code != 0
    assert "plan has no expiry" in result.output


def test_inventory_lists_each_requested_ref_and_reports_unreadable_stats(
    provider, monkeypatch
) -> None:
    from phlo.capabilities.interfaces import MaintenanceDiscovery

    tables = {"main": ["raw.events"], "review": ["raw.events", "raw.extra"]}

    def stats(*, table_name, ref):
        if table_name == "raw.extra":
            raise ConnectionError("metadata unreadable")
        return {"ref": ref, "snapshot_count": 2}

    monkeypatch.setattr(provider, "list_namespaces", lambda *, ref: ["raw"])
    monkeypatch.setattr(provider, "list_tables", lambda *, namespace, ref: tables[ref])
    monkeypatch.setattr(provider, "get_table_stats", stats)
    assert isinstance(provider, MaintenanceDiscovery)

    result = _invoke(["inventory", "--ref", "main", "--ref", "review", "--json"])

    assert result.exit_code == 0, result.output
    inventory = json.loads(result.output)["data"]["tables"]
    assert [(entry["table"], entry["ref"]) for entry in inventory] == [
        ("raw.events", "main"),
        ("raw.events", "review"),
        ("raw.extra", "review"),
    ]
    assert inventory[1]["stats"] == {"ref": "review", "snapshot_count": 2}
    assert "stats" not in inventory[2]
    assert inventory[2]["stats_unavailable"] == "ConnectionError: metadata unreadable"


def test_maintenance_uses_the_selected_store_and_reports_its_name(provider, monkeypatch) -> None:
    from dataclasses import replace

    from phlo.capabilities.registry import get_capability_registry, register_capability

    (iceberg,) = get_capability_registry().list("table_store")
    lake = SimpleNamespace(
        support=SimpleNamespace(supports_planned_maintenance=True),
        list_namespaces=lambda *, ref: [],
        list_tables=lambda *, namespace, ref: [],
        get_table_stats=lambda *, table_name, ref: {},
    )
    register_capability("table_store", replace(iceberg, name="lake", provider=lake))
    register_capability(
        "table_store", replace(iceberg, name="plain", provider=SimpleNamespace(support=None))
    )

    monkeypatch.setenv("PHLO_DEFAULT_CAPABILITIES", '{"table_store": "lake"}')
    _get_config.cache_clear()
    result = _invoke(["inventory"])
    assert result.exit_code == 0, result.output
    assert json.loads(result.output)["data"] == {"store": "lake", "tables": []}

    monkeypatch.setenv("PHLO_DEFAULT_CAPABILITIES", '{"table_store": "plain"}')
    _get_config.cache_clear()
    result = _invoke(["plan", "--operation", "compact", "--table", "lake.orders"])
    assert result.exit_code == 1
    assert "the plain table store does not plan maintenance" in result.output

    monkeypatch.undo()
    _get_config.cache_clear()
