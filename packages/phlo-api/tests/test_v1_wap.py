"""WAP reads must correlate environment, run, ref, and lifecycle evidence."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest
from phlo.orchestrators.backfills import BACKFILL_TAG
from phlo_dagster import event_source as dagster_events
from phlo_nessie.table_branches import NessieBranches
from test_v1_branches import branch_api as branch_api

from phlo_api.api import v1_branches, v1_jobs, v1_wap
from phlo_api.errors import BackendUnavailableError


def _run(logical_id: str, location: str = "prod_loc", **overrides):
    tags = {
        "phlo/run_id": logical_id,
        "phlo/wap_branch": f"pipeline-run-{logical_id}",
        "phlo/ref": f"pipeline-run-{logical_id}",
        "phlo/project_id": "project",
        "phlo/attempt": "1",
        "phlo/catalog_system": "nessie",
    }
    return {
        "runId": f"dagster-{logical_id}",
        "pipelineName": "daily",
        "status": "SUCCESS",
        "creationTime": 1791023400,
        "startTime": None,
        "endTime": None,
        "assetSelection": None,
        "repositoryOrigin": {"repositoryLocationName": location},
        "tags": [{"key": key, "value": value} for key, value in tags.items()],
        **overrides,
    }


@pytest.fixture
def wap_api(branch_api, monkeypatch, tmp_path):
    client, calls = branch_api
    monkeypatch.setenv("PHLO_PROJECT_PATH", str(tmp_path))
    monkeypatch.setattr(v1_wap, "require_scope", v1_branches.require_scope)
    runs = [_run("prod-one"), _run("stage-one", "stage_loc")]
    references = {
        "references": [
            {"name": f"pipeline-run-{name}", "type": "BRANCH", "hash": revision}
            for name, revision in (("prod-one", "p1"), ("stage-one", "s1"), ("orphan", "o1"))
        ]
    }

    async def graphql(query, variables=None):
        calls.setdefault("graphql", []).append((query, variables))
        return {"data": {"runsOrError": {"__typename": "Runs", "results": runs}}}

    async def nessie(method, path, **kwargs):
        calls["requests"].append((method, path))
        assert method == "GET"
        return references

    monkeypatch.setattr(v1_jobs, "_graphql", graphql)
    monkeypatch.setattr(NessieBranches, "_ask", staticmethod(nessie))
    return client, runs, references, tmp_path, calls


def _write_report(root: Path, row: dict, strategy="branch", context=None, **overrides):
    tags = {tag["key"]: tag["value"] for tag in row["tags"]}
    logical_id = tags["phlo/run_id"]
    report_root = root / ".phlo" / "wap-reports"
    launches = report_root / "launches"
    launches.mkdir(parents=True, exist_ok=True)
    binding = {
        "schema_version": "phlo.wap_launch_manifest.v1",
        "logical_run_id": logical_id,
        "dagster_run_id": row["runId"],
        "branch": tags["phlo/wap_branch"],
        "tags": tags,
        "source_hash": "launch-source",
        "target_hash_before": "launch-target",
        "target_branch": "main",
    }
    if context is not None:
        binding.update(
            schema_version="phlo.wap_launch_manifest.v2",
            context=context,
            target_branch=context["target_ref"],
        )
    raw = json.dumps(binding).encode()
    checksum = hashlib.sha256(raw).hexdigest()
    run_key = hashlib.sha256(logical_id.encode()).hexdigest()[:24]
    launch_path = launches / f"{run_key}.{checksum}.json"
    launch_path.write_bytes(raw)
    report = {
        "schema_version": "phlo.wap_report.v2",
        "run_id": logical_id,
        "dagster_run_id": row["runId"],
        "branch": tags["phlo/wap_branch"],
        "launch_tags": tags,
        "launch_manifest_checksum": checksum,
        "strategy": strategy,
        "status": "checks_failed",
        "updated_at": "2026-10-03T09:11:12Z",
        **overrides,
    }
    if context is not None:
        report.update(context=context, target_branch=context["target_ref"])
    (report_root / f"{logical_id}.json").write_text(json.dumps(report))
    return launch_path


def test_a_launch_of_several_runs_is_listed_once(wap_api):
    """Its report names the launch, which each of its runs carries."""
    client, runs, _references, root, _calls = wap_api
    _write_report(root, {**runs[0], "runId": "launch-one"})
    newest = {**runs[0], "runId": "launch-one-b", "launchRunId": "launch-one"}
    runs[:] = [newest, {**newest, "runId": "launch-one-a"}]
    [item] = client.get("/api/v1/wap/runs?env=prod").json()["items"]
    assert (item["run_id"], item["report_state"]) == ("launch-one-b", "verified")


def test_environment_inventory_excludes_foreign_and_uncorrelated_refs(wap_api):
    client, runs, references, root, calls = wap_api
    _write_report(root, runs[0])
    prod = client.get("/api/v1/wap/runs?env=prod")
    assert prod.status_code == 200
    (item,) = prod.json()["items"]
    assert item["staging_ref"] == "pipeline-run-prod-one"
    assert item["branch_hash"] == "p1"
    assert item["branch_state"] == "present"
    assert item["status"] == "SUCCESS"
    assert item["lifecycle_status"] == "checks_failed"
    assert item["report_state"] == "verified"
    assert "stage-one" not in prod.text and "orphan" not in prod.text
    stage = client.get("/api/v1/wap/runs?env=staging").json()
    assert [item["logical_run_id"] for item in stage["items"]] == ["stage-one"]
    assert calls["graphql"][0][1] == {"limit": 500, "cursor": None}
    assert all(method == "GET" for method, _ in calls["requests"])


@pytest.mark.parametrize("damage", ["ref", "logical_id", "origin", "duplicate_tag"])
def test_inconsistent_run_identity_fails_closed(wap_api, damage):
    client, runs, _, _, _ = wap_api
    row = runs[0]
    if damage == "ref":
        row["tags"][2]["value"] = "pipeline-run-other"
    elif damage == "logical_id":
        row["tags"][0]["value"] = "../../secrets"
    elif damage == "origin":
        row["repositoryOrigin"] = None
    else:
        row["tags"].append(dict(row["tags"][0]))
    result = client.get("/api/v1/wap/runs?env=prod")
    assert result.status_code == 502
    assert "pipeline-run-prod-one" not in result.text


@pytest.mark.parametrize("damage", ["digest", "physical_id", "report_tags", "json"])
def test_invalid_report_never_establishes_promotion(wap_api, damage):
    client, runs, _, root, _ = wap_api
    launch = _write_report(root, runs[0], status="promoted")
    report_path = root / ".phlo" / "wap-reports" / "prod-one.json"
    report = json.loads(report_path.read_text())
    if damage == "digest":
        launch.write_text(launch.read_text() + " ")
    elif damage == "physical_id":
        report["dagster_run_id"] = "foreign-run"
        report_path.write_text(json.dumps(report))
    elif damage == "report_tags":
        report["launch_tags"]["phlo/project_id"] = "foreign-project"
        report_path.write_text(json.dumps(report))
    else:
        report_path.write_text("not json")
    (item,) = client.get("/api/v1/wap/runs?env=prod").json()["items"]
    assert item["report_state"] == "invalid"
    assert item["lifecycle_status"] is None
    assert item["reported_at"] is None
    assert item["branch_state"] == "present"


def test_snapshot_namespace_does_not_claim_a_nessie_branch(wap_api):
    client, runs, references, root, _ = wap_api
    _write_report(root, runs[0], strategy="snapshot", status="candidates_staged")
    references["references"] = []
    (item,) = client.get("/api/v1/wap/runs?env=prod").json()["items"]
    assert item["strategy"] == "snapshot"
    assert item["branch_state"] == "not_applicable"
    assert item["branch_hash"] is None
    assert item["lifecycle_status"] == "candidates_staged"


def test_missing_report_and_catalog_are_unknown_not_published(wap_api, monkeypatch):
    client, _, _, _, _ = wap_api

    async def unavailable(*args, **kwargs):
        raise BackendUnavailableError()

    monkeypatch.setattr(NessieBranches, "_ask", staticmethod(unavailable))
    result = client.get("/api/v1/wap/runs?env=prod").json()
    assert result["catalog_available"] is False
    (item,) = result["items"]
    assert item["report_state"] == "missing"
    assert item["strategy"] == "unknown"
    assert item["branch_state"] == "unknown"
    assert item["lifecycle_status"] is None


def test_paginated_catalog_does_not_establish_branch_absence(wap_api):
    client, runs, references, root, _ = wap_api
    _write_report(root, runs[0])
    references.update(references=[], hasMore=True)
    result = client.get("/api/v1/wap/runs?env=prod").json()
    assert result["catalog_available"] is False
    assert result["items"][0]["branch_state"] == "unknown"


def test_scan_boundary_is_reported_and_empty_is_not_provider_failure(wap_api):
    client, runs, _, _, _ = wap_api
    runs.clear()
    result = client.get("/api/v1/wap/runs?env=prod").json()
    assert result["items"] == []
    assert result["scanned_runs"] == 0
    assert result["scan_limited"] is False
    runs.extend(_run(str(index), "foreign_loc") for index in range(500))
    result = client.get("/api/v1/wap/runs?env=prod").json()
    assert result["items"] == []
    assert result["scanned_runs"] == 500
    assert result["scan_limited"] is True


def test_a_load_of_many_days_hides_no_older_staged_run(wap_api, monkeypatch):
    client, runs, _, root, _ = wap_api
    _write_report(root, runs[0])
    days = [
        _run(f"day-{number}", tags=[{"key": BACKFILL_TAG, "value": "whole"}])
        for number in range(729)
    ]
    rows = [*days, runs[0]]

    async def dagster(query, variables):
        ids = [row["runId"] for row in rows]
        start = ids.index(variables["cursor"]) + 1 if variables.get("cursor") else 0
        page = rows[start : start + variables["limit"]]
        return {"data": {"runsOrError": {"__typename": "Runs", "results": page}}}

    monkeypatch.setattr(v1_jobs, "_graphql", dagster)
    result = client.get("/api/v1/wap/runs?env=prod").json()
    assert "dagster-prod-one" in {item["run_id"] for item in result["items"]}
    assert (result["scanned_runs"], result["scan_limited"]) == (730, False)


def test_a_run_with_a_broken_tag_is_a_bad_answer(wap_api):
    client, runs, _, _, _ = wap_api
    runs[0]["tags"] = [{"key": "half"}]
    assert client.get("/api/v1/wap/runs?env=prod").status_code == 502


def test_explicit_env_and_read_scope_are_required(wap_api, monkeypatch):
    client, _, _, _, _ = wap_api
    assert client.get("/api/v1/wap/runs").status_code == 422
    assert client.get("/api/v1/wap/runs?env=production").status_code == 422
    assert client.get("/api/v1/wap/runs?env=prod&env=staging").status_code == 422
    assert client.get("/api/v1/wap/runs?env=prod&ref=pipeline-run-orphan").status_code == 400
    from fastapi import HTTPException

    def deny(request, scope):
        assert scope == "lakehouse:read"
        raise HTTPException(403, "Denied")

    monkeypatch.setattr(v1_wap, "require_scope", deny)
    assert client.get("/api/v1/wap/runs?env=prod").status_code == 403


@pytest.mark.parametrize("strict", [None, False, True])
def test_real_launch_report_writer_is_compatible(wap_api, strict):
    from phlo.orchestrators.wap.context import WapContext
    from phlo.orchestrators.wap.launch import WapLaunch, write_wap_report

    from phlo_api.api import v1

    client, runs, _, root, _ = wap_api
    launch = WapLaunch(
        logical_run_id="prod-one",
        branch="pipeline-run-prod-one",
        catalog=None,
        created_branch=False,
        source_hash="initial-source",
        target_hash_before="initial-main",
        project_id="project",
        attempt=1,
        catalog_system="nessie",
        context=WapContext(
            "prod", "main", "prod_loc", "a" * 64, require_candidate_bound_checks=strict
        )
        if strict is not None
        else None,
    )
    if strict is not None:
        launch = launch.seal()
    runs[0]["tags"] = [{"key": key, "value": value} for key, value in launch.tags.items()]
    assert launch.record_launch_result(status="launched", dagster_run_id="dagster-prod-one")
    before = {p: (p.read_bytes(), p.stat().st_mtime_ns) for p in root.rglob("*.json")}
    item = client.get("/api/v1/wap/runs?env=prod").json()["items"][0]
    assert item["report_state"] == "verified"
    assert item["lifecycle_status"] == "launched"
    assert item["strategy"] == "branch"
    if strict is not None:
        assert v1_jobs._identity(runs[0], "prod_loc", "main")
        assert not v1_jobs._identity(runs[0], "stage_loc", "candidate")
    assert {p: (p.read_bytes(), p.stat().st_mtime_ns) for p in root.rglob("*.json")} == before
    assert not write_wap_report("prod-one", status="promoted")
    assert write_wap_report(
        "prod-one",
        status="promoted",
        merge_state="merged",
        source_deleted=True,
        source_hash="audited-source",
        target_hash_after="published-target",
    )
    item = client.get("/api/v1/wap/runs?env=prod").json()["items"][0]
    assert item["lifecycle_status"] == "promoted"
    if strict is not None:
        assert v1._run_on_ref(runs[0], "main")
        assert not v1._run_on_ref(runs[0], "candidate")


def _context(**overrides):
    return {
        "environment": "laboratory",
        "target_ref": "release_test",
        "location": "prod_loc",
        "backend_id": "a" * 64,
        "strategy": "branch",
        **overrides,
    }


def _custom_targets(monkeypatch):
    from phlo_api.api import v1
    from phlo_api.event_sources import DeclaredSource
    from phlo_api.v1_contract import EnvironmentTarget

    # Read runs from Dagster alone, whatever event sources earlier tests left
    # in the process-wide capability registry.
    monkeypatch.setattr(
        v1,
        "run_sources",
        lambda: [DeclaredSource("dagster", "dagster", dagster_events.DagsterEventSource())],
    )

    monkeypatch.setattr(
        v1,
        "_targets",
        lambda: {
            "laboratory": EnvironmentTarget(dagster_location="prod_loc", nessie_ref="release_test"),
            "other": EnvironmentTarget(dagster_location="prod_loc", nessie_ref="release_other"),
        },
    )


def test_verified_v2_wap_run_belongs_to_immutable_target_not_staging_or_other_env(
    wap_api, monkeypatch
):
    from phlo_api.api import v1

    _, rows, _, root, _ = wap_api
    _custom_targets(monkeypatch)
    row = rows[0]
    _write_report(root, row, context=_context(), status="promoted")
    tags = {tag["key"]: tag["value"] for tag in row["tags"]}
    assert v1_wap._evidence().verify("prod-one", row["runId"], tags) is not None
    assert v1._run_on_ref(row, "release_test")
    assert v1_jobs._identity(row, "prod_loc", "release_test")
    assert not v1._run_on_ref(row, "release_other")
    assert not v1_jobs._identity(row, "stage_loc", "release_test")


def test_staged_wap_run_visible_in_history_without_claiming_published_materialization(
    wap_api, monkeypatch
):
    from phlo_api.api import v1

    _, rows, _, root, _ = wap_api
    _custom_targets(monkeypatch)
    row = rows[0]
    _write_report(root, row, context=_context(), status="checks_failed")
    assert v1_jobs._identity(row, "prod_loc", "release_test")
    assert not v1._run_on_ref(row, "release_test")


@pytest.mark.parametrize(
    "damage",
    ["digest", "report_context", "environment", "target", "location", "backend", "tag_env"],
)
def test_invalid_or_foreign_v2_wap_manifest_never_broadens_run_visibility(
    wap_api, monkeypatch, damage
):
    from phlo_api.api import v1

    _, rows, _, root, _ = wap_api
    _custom_targets(monkeypatch)
    row = rows[0]
    context = _context()
    if damage in {"environment", "target", "location", "backend"}:
        key = {
            "environment": "environment",
            "target": "target_ref",
            "location": "location",
            "backend": "backend_id",
        }[damage]
        context[key] = "foreign"
    if damage == "tag_env":
        row["tags"].append({"key": "environment", "value": "other"})
    launch = _write_report(root, row, context=context, status="promoted")
    if damage == "digest":
        launch.write_text(launch.read_text() + " ")
    if damage == "report_context":
        path = root / ".phlo/wap-reports/prod-one.json"
        report = json.loads(path.read_text())
        report["context"]["target_ref"] = "release_other"
        path.write_text(json.dumps(report))
    assert not v1._run_on_ref(row, "release_test")
    assert not v1_jobs._identity(row, "prod_loc", "release_other")


def test_v2_run_page_includes_verified_wap_and_keeps_bounded_cursor(wap_api, monkeypatch):
    import asyncio

    _, rows, _, root, calls = wap_api
    _custom_targets(monkeypatch)
    _write_report(root, rows[0], context=_context(), status="promoted")
    items, cursor = asyncio.run(v1_jobs._run_page("prod_loc", "release_test", 2))
    assert [item.run_id for item in items] == [rows[0]["runId"]]
    assert cursor == rows[-1]["runId"]
    assert calls["graphql"][-1][1]["filter"] == {}


def test_wap_inventory_v2_context_excludes_same_location_foreign_env_and_damaged_manifest(
    wap_api, monkeypatch
):
    import asyncio

    _, rows, _, root, _ = wap_api
    _custom_targets(monkeypatch)
    row = rows[0]
    row["tags"].append({"key": "environment", "value": "laboratory"})
    path = _write_report(root, row, context=_context(), status="promoted")
    assert asyncio.run(v1_wap._observation(row, "prod_loc", {}, False, "release_test")) is not None
    assert asyncio.run(v1_wap._observation(row, "prod_loc", {}, False, "release_other")) is None
    path.write_text(path.read_text() + " ")
    assert asyncio.run(v1_wap._observation(row, "prod_loc", {}, False, "release_test")) is None


def test_overview_counts_verified_v2_wap_target_and_excludes_uncorrelated_runs(
    wap_api, monkeypatch
):
    import asyncio

    from phlo_api.api import v1

    _, rows, _, root, _ = wap_api
    _custom_targets(monkeypatch)
    _write_report(root, rows[0], context=_context(), status="promoted")

    async def graphql(*args, **kwargs):
        return {"data": {"runsOrError": {"__typename": "Runs", "results": rows + [{"tags": []}]}}}

    monkeypatch.setattr(
        dagster_events, "_query", lambda query, variables=None: graphql(None, query, variables)
    )
    assert asyncio.run(v1._runs("prod_loc", "release_test")) == {rows[0]["runId"]: "SUCCESS"}
    assert asyncio.run(v1._runs("prod_loc", "release_other")) == {}


def test_overview_scan_limit_is_retained_after_foreign_runs_are_excluded(wap_api, monkeypatch):
    import asyncio

    from phlo_api.api import v1

    _custom_targets(monkeypatch)

    async def graphql(*args, **kwargs):
        return {"data": {"runsOrError": {"__typename": "Runs", "results": [{"tags": []}] * 100}}}

    monkeypatch.setattr(
        dagster_events, "_query", lambda query, variables=None: graphql(None, query, variables)
    )
    runs = asyncio.run(v1._runs("prod_loc", "release_test"))
    assert runs == {}
    assert runs.scan_limited is True


@pytest.mark.parametrize("lifecycle,published", [("promoted", True), ("checks_failed", False)])
def test_wap_check_verdict_uses_verified_publication_and_keeps_staging_scope(
    wap_api, monkeypatch, lifecycle, published
):
    from phlo_api.api import v1_assets

    _, rows, _, root, _ = wap_api
    _custom_targets(monkeypatch)
    row = rows[0]
    row["repositoryOrigin"]["repositoryName"] = "repo"
    path = _write_report(root, row, context=_context(), status=lifecycle)
    execution = {
        "runId": row["runId"],
        "run": row,
        "status": "SUCCEEDED",
        "timestamp": 1791023400,
        "evaluation": {"success": True, "severity": "ERROR", "metadataEntries": []},
    }
    normalized, verified = v1_assets._normalize_check_execution(
        execution, "prod_loc", "repo", "release_test", "readings_valid"
    )
    assert verified and (normalized is not None) == published
    assert v1_assets._normalize_check_execution(
        execution, "prod_loc", "repo", "release_other", "readings_valid"
    ) == (None, True)
    assert v1_assets._normalize_check_execution(
        execution, "stage_loc", "repo", "release_test", "readings_valid"
    ) == (None, True)
    staged, verified = v1_assets._normalize_check_execution(
        execution, "prod_loc", "repo", "pipeline-run-prod-one", "readings_valid"
    )
    assert verified and staged is not None
    path.write_text(path.read_text() + " ")
    normalized, verified = v1_assets._normalize_check_execution(
        execution, "prod_loc", "repo", "release_test", "readings_valid"
    )
    assert verified and normalized is None


def _held(**approval):
    return {
        "status": "promotion_blocked",
        "failure_reason": "approval_required",
        "approval": {
            "required": True,
            "required_by": ["asset:dlt_orders"],
            "requested_at": "2026-12-08T06:00:00+00:00",
            "state": "awaiting",
            "candidate": "p1",
            **approval,
        },
    }


def test_a_run_names_the_tables_and_the_part_it_was_started_for(wap_api):
    client, runs, _, root, _ = wap_api
    _write_report(root, runs[0])
    (item,) = client.get("/api/v1/wap/runs?env=prod").json()["items"]
    assert (item["tables"], item["partition"]) == ([], None)
    _write_report(
        root,
        runs[0],
        asset_selection=["dlt_orders"],
        partitioning={"partition_key": "2026-10-03"},
    )
    (item,) = client.get("/api/v1/wap/runs?env=prod").json()["items"]
    assert (item["tables"], item["partition"]) == (["dlt_orders"], "2026-10-03")


def test_held_run_shows_what_it_waits_on(wap_api):
    client, runs, _, root, _ = wap_api
    _write_report(root, runs[0], **_held())
    (item,) = client.get("/api/v1/wap/runs?env=prod").json()["items"]
    assert item["failure_reason"] == "approval_required"
    assert item["approval"] == {
        "state": "awaiting",
        "candidate": "p1",
        "required_by": ["asset:dlt_orders"],
        "stale": False,
        "requested_at": "2026-12-08T06:00:00Z",
        "decided_by": None,
        "decided_at": None,
        "reason": None,
    }


def test_approval_records_the_signed_in_person_on_the_reviewed_candidate(wap_api, monkeypatch):
    from phlo.wap_approval import WapApprovals

    client, runs, _, root, _ = wap_api
    audited = []
    monkeypatch.setattr(
        v1_wap,
        "_audit_callback",
        lambda actor, **kwargs: lambda result: audited.append((actor.subject, kwargs, result)),
    )
    _write_report(root, runs[0], **_held())
    response = client.post(
        "/api/v1/wap/runs/prod-one/approval?env=prod",
        headers={"Idempotency-Key": "approve-prod-one"},
        json={"decision": "approved", "candidate": "p1", "reason": "totals reconcile"},
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["decided_by"] == "branch-reviewer"
    assert body["decision"] == "approved"
    decision = WapApprovals(root).read("prod-one", "p1")
    assert decision.actor == "branch-reviewer"
    assert decision.channel == "api"
    assert decision.reason == "totals reconcile"
    ((subject, audit, result),) = audited
    assert subject == "branch-reviewer"
    assert audit["operation"] == "v1_wap_approval"
    assert audit["payload"] == {"decision": "approved", "candidate": "p1"}
    assert result["status"] == "succeeded"
    # The report learns of it later, but nobody is asked to decide twice.
    (item,) = client.get("/api/v1/wap/runs?env=prod").json()["items"]
    assert item["approval"]["state"] == "approved"
    assert item["approval"]["decided_by"] == "branch-reviewer"
    assert item["approval"]["reason"] == "totals reconcile"
    # Replaying the same request returns the same decision without a second write.
    replay = client.post(
        "/api/v1/wap/runs/prod-one/approval?env=prod",
        headers={"Idempotency-Key": "approve-prod-one"},
        json={"decision": "approved", "candidate": "p1", "reason": "totals reconcile"},
    )
    assert replay.json() == body


@pytest.mark.parametrize(
    ("env", "body", "status"),
    [
        ("prod", {"decision": "approved", "candidate": "p0"}, 409),
        ("prod", {"decision": "rejected", "candidate": "p1"}, 422),
        ("staging", {"decision": "approved", "candidate": "p1"}, 404),
    ],
)
def test_approval_refuses_stale_unexplained_or_foreign_decisions(wap_api, env, body, status):
    from phlo.wap_approval import WapApprovals

    client, runs, _, root, _ = wap_api
    _write_report(root, runs[0], **_held())
    response = client.post(
        f"/api/v1/wap/runs/prod-one/approval?env={env}",
        headers={"Idempotency-Key": f"decide-{env}-{body['candidate']}"},
        json=body,
    )
    assert response.status_code == status, response.text
    assert WapApprovals(root).read("prod-one", "p1") is None


def test_a_refused_decision_leaves_the_run_open_to_the_next_one(wap_api, monkeypatch):
    client, runs, _, root, _ = wap_api
    monkeypatch.setattr(v1_wap, "_audit_callback", lambda actor, **kwargs: lambda result: None)
    _write_report(root, runs[0], **_held())
    statuses = [
        client.post(
            "/api/v1/wap/runs/prod-one/approval?env=prod",
            headers={"Idempotency-Key": f"decide-{candidate}"},
            json={"decision": "approved", "candidate": candidate},
        ).status_code
        for candidate in ("p0", "p1")
    ]
    assert statuses == [409, 200]


def test_approval_refuses_a_run_that_is_not_held(wap_api):
    client, runs, _, root, _ = wap_api
    _write_report(root, runs[0], status="promoted")
    response = client.post(
        "/api/v1/wap/runs/prod-one/approval?env=prod",
        headers={"Idempotency-Key": "late"},
        json={"decision": "approved", "candidate": "p1"},
    )
    assert response.status_code == 409


def test_a_held_run_that_was_run_again_can_still_be_approved(wap_api, monkeypatch):
    """Dagster's Re-execute copies the tags: a newer run that phlo did not launch."""
    monkeypatch.setattr(v1_wap, "_audit_callback", lambda actor, **kwargs: lambda result: None)
    client, runs, _, root, _ = wap_api
    _write_report(root, runs[0], **_held())
    again = {
        **runs[0],
        "runId": "dagster-again",
        "status": "FAILURE",
        "creationTime": runs[0]["creationTime"] + 60,
    }
    runs.insert(0, again)

    response = client.post(
        "/api/v1/wap/runs/prod-one/approval?env=prod",
        json={"decision": "approved", "candidate": "p1"},
        headers={"Idempotency-Key": "approve-after-again"},
    )

    assert response.status_code == 200, response.text
