"""CLI tests for `phlo retention run` (the enforcer and the orchestrator are faked)."""

from __future__ import annotations

import json
from datetime import timedelta
from types import SimpleNamespace

import pytest
from click.testing import CliRunner

import phlo.cli.commands.retention as cli_retention
from phlo.cli.commands.retention import retention_group
from phlo.retention import RetentionPolicy, TablePolicy
from phlo.retention.enforce import RetentionReport, TableOutcome


@pytest.fixture()
def fakes(monkeypatch: pytest.MonkeyPatch) -> SimpleNamespace:
    state = SimpleNamespace(policies=[], runs=[], loaded=0, service_calls=[])
    monkeypatch.setattr("phlo.application.discovery.discover_capabilities", lambda: None)

    def load() -> None:
        state.loaded += 1

    monkeypatch.setattr(
        "phlo.orchestrators.selection.get_active_orchestrator",
        lambda: SimpleNamespace(load_user_pipelines=load),
    )
    monkeypatch.setattr("phlo.retention.collect.collect_policies", lambda: state.policies)

    def run(policies: list[TablePolicy], *, dry_run: bool) -> RetentionReport:
        state.runs.append(dry_run)
        return RetentionReport(
            dry_run=dry_run,
            enforcer="fmt",
            outcomes=[
                TableOutcome(
                    table=p.table,
                    column=p.policy.column,
                    cutoff="2026-11-03T12:00:00+00:00",
                    status="would_delete" if dry_run else "deleted",
                    rows=3,
                )
                for p in policies
            ],
        )

    monkeypatch.setattr("phlo.retention.enforce.run_retention", run)
    monkeypatch.setattr(
        cli_retention, "_run_in_service", lambda *a: state.service_calls.append(a) or None
    )
    return state


def _policy() -> TablePolicy:
    return TablePolicy("raw.events", RetentionPolicy("ts", timedelta(days=30)), "phlo.yaml")


def test_unconfigured_project_deletes_nothing(fakes: SimpleNamespace) -> None:
    result = CliRunner().invoke(retention_group, ["run", "--local"])
    assert result.exit_code == 0, result.output
    assert "nothing is deleted" in result.output
    assert fakes.runs == []
    assert fakes.loaded == 1


def test_dry_run_reports_what_would_be_deleted(fakes: SimpleNamespace) -> None:
    fakes.policies = [_policy()]
    result = CliRunner().invoke(retention_group, ["run", "--local", "--dry-run"])
    assert result.exit_code == 0, result.output
    assert "This would delete 3 rows" in result.output
    assert "raw.events  would delete" in result.output
    assert fakes.runs == [True]


def test_real_run_json(fakes: SimpleNamespace) -> None:
    fakes.policies = [_policy()]
    result = CliRunner().invoke(retention_group, ["run", "--local", "--json"])
    assert result.exit_code == 0, result.output
    data = json.loads(result.output)["data"]
    assert data["dry_run"] is False
    assert data["tables"][0]["status"] == "deleted"
    assert fakes.runs == [False]


def test_failed_table_exits_nonzero(
    fakes: SimpleNamespace, monkeypatch: pytest.MonkeyPatch
) -> None:
    fakes.policies = [_policy()]
    monkeypatch.setattr(
        "phlo.retention.enforce.run_retention",
        lambda policies, *, dry_run: RetentionReport(
            dry_run=dry_run,
            outcomes=[TableOutcome("raw.events", "ts", "x", "error", detail="boom")],
        ),
    )
    result = CliRunner().invoke(retention_group, ["run", "--local"])
    assert result.exit_code == 1
    assert "boom" in result.output


def test_without_local_it_tries_the_orchestrator_service_first(fakes: SimpleNamespace) -> None:
    result = CliRunner().invoke(retention_group, ["run", "--dry-run"])
    assert result.exit_code == 0, result.output
    assert fakes.service_calls == [(True, False)]
    assert "nothing is deleted" in result.output


def test_a_snapshots_window_under_the_recommended_floor_runs_with_a_warning(
    fakes: SimpleNamespace,
) -> None:
    short = RetentionPolicy("ts", timedelta(days=30), snapshots=timedelta(days=1))
    fakes.policies = [TablePolicy("raw.events", short, "phlo.yaml")]

    result = CliRunner().invoke(retention_group, ["run", "--local", "--json"])

    assert result.exit_code == 0, result.output
    envelope = json.loads(result.output)
    assert envelope["status"] == "success"
    assert envelope["warnings"] and "raw.events: retention snapshots 1d" in envelope["warnings"][0]
    assert fakes.runs == [False]


@pytest.mark.parametrize("output_json", [False, True])
def test_a_store_that_cannot_enforce_is_a_clean_error(
    fakes: SimpleNamespace, monkeypatch: pytest.MonkeyPatch, output_json: bool
) -> None:
    from phlo.exceptions import PhloConfigError

    fakes.policies = [_policy()]

    def refuse(policies: list[TablePolicy], *, dry_run: bool) -> RetentionReport:
        raise PhloConfigError(
            message="retention names table store 'nowhere', which is not installed"
        )

    monkeypatch.setattr("phlo.retention.enforce.run_retention", refuse)
    args = ["run", "--local", "--dry-run", *(["--json"] if output_json else [])]
    result = CliRunner().invoke(retention_group, args)
    assert result.exit_code == 1
    assert result.exception is None or isinstance(result.exception, SystemExit)
    assert "'nowhere', which is not installed" in result.output
    if output_json:
        body = json.loads(result.output)
        assert body["status"] == "error"
        assert body["reason_code"] == "configuration_error"
