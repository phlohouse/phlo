"""Asset operation plans, revision guards and owning-service payloads."""

import asyncio
import copy
import os
import signal
import sys
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from datetime import date, timedelta
from pathlib import Path

import pytest
import test_v1_api
from dagster_graphql.schema import create_schema
from fastapi import HTTPException
from graphql import parse, validate
from test_v1_api import _asset_inventory_response

from phlo_api.api import operation_controls, v1_assets, v1_branch_workflows
from phlo_api.observatory_api import orchestrator_operations, run_action_contract

client = test_v1_api.client


@pytest.fixture
def operations(client, monkeypatch, tmp_path):
    http, *_ = client
    for name in ("SINGLE_REPLICA", "SINGLE_PROCESS", "REF_TAG_CONTRACT"):
        monkeypatch.setenv(f"PHLO_V1_ACTIONS_{name}", "1")
    monkeypatch.setenv("PHLO_PROJECT_PATH", str(tmp_path))
    monkeypatch.setenv("PHLO_OPERATIONS_JOURNAL_DIR", str(tmp_path / "journal"))
    monkeypatch.setattr(
        operation_controls,
        "require_scope",
        lambda *_: {"subject": "alice", "scopes": ["lakehouse:operate"]},
    )
    monkeypatch.setattr(operation_controls, "enforce_rate_limit", lambda *_: None)
    monkeypatch.setattr(run_action_contract, "require_idempotency_key", lambda key: key)
    nodes = []
    for name, deps in [("orders", []), ("summary", [["warehouse", "orders"]])]:
        nodes.append(
            {
                "id": name,
                "assetKey": {"path": ["warehouse", name]},
                "description": None,
                "computeKind": "dbt",
                "kinds": ["dbt"],
                "tags": [{"key": "phlo/full_refresh", "value": "supported"}],
                "groupName": "warehouse",
                "isMaterializable": True,
                "isPartitioned": True,
                "hasMaterializePermission": True,
                "opVersion": "code-1",
                "jobNames": ["warehouse_job"],
                "repository": {"name": "prod_repo", "location": {"name": "production_jobs"}},
                "dependencyKeys": [{"path": dep} for dep in deps],
                "assetMaterializations": [],
                "partitionDefinition": {"type": "TIME_WINDOW", "fmt": "%Y-%m-%d"},
                "partitionKeyConnection": {
                    "results": ["2026-09-27", "2026-09-26", "2026-09-25"],
                    "cursor": "",
                    "hasMore": False,
                },
            }
        )
    revision = {"hash": "head-1", "job": "job-1"}
    calls = []

    async def reference(name):
        return {"name": name, "type": "BRANCH", "hash": revision["hash"]}

    async def graphql(query, variables=None):
        if "V1Assets" in query or "AssetActionContext" in query:
            return _asset_inventory_response(nodes)
        if "AssetOperationNode" in query:
            selector = variables["selector"]
            scoped = [
                copy.deepcopy(node)
                for node in nodes
                if node["repository"]["name"] == selector["repositoryName"]
                and node["repository"]["location"]["name"] == selector["repositoryLocationName"]
            ]
            for node in scoped:
                keys = node["partitionKeyConnection"]["results"]
                start = keys.index(variables["cursor"]) + 1 if variables["cursor"] else 0
                page = keys[start : start + variables["limit"]]
                node["partitionKeyConnection"] = {
                    "results": page,
                    "cursor": page[-1] if page else "",
                    "hasMore": start + len(page) < len(keys),
                }
            return {
                "data": {
                    "repositoryOrError": {
                        "__typename": "Repository",
                        "name": selector["repositoryName"],
                        "location": {"name": selector["repositoryLocationName"]},
                        "assetNodes": scoped,
                    }
                }
            }
        if "V1BackfillPartitionSet" in query:
            return {
                "data": {
                    "partitionSetOrError": {
                        "__typename": "PartitionSet",
                        "pipelineName": "warehouse_job",
                        "repositoryOrigin": variables["repositorySelector"],
                    }
                }
            }
        if "AssetOperationJob" in query:
            return {
                "data": {
                    "pipelineOrError": {
                        "__typename": "Pipeline",
                        "pipelineSnapshotId": revision["job"],
                        "hasLaunchExecutionPermission": True,
                    }
                }
            }
        if "AssetOperationPartition" in query:
            return {
                "data": {
                    "pipelineOrError": {
                        "__typename": "Pipeline",
                        "partition": {
                            "runConfigOrError": {
                                "__typename": "PartitionRunConfig",
                                "yaml": f"ops:\n  ingest:\n    config:\n      date: '{variables['partition']}'",
                            }
                        },
                    }
                }
            }
        raise AssertionError("Actions must not query global asset definitions.")

    class Provider:
        async def materialize_asset(self, asset, request):
            calls.append((asset, copy.deepcopy(request)))
            return {"accepted": True, "run_id": f"run-{len(calls)}"}

        async def backfill_asset(self, asset, request):
            calls.append((asset, copy.deepcopy(request)))
            return {"accepted": True, "backfill_id": "backfill-1"}

    monkeypatch.setattr(v1_assets, "_graphql", graphql)
    monkeypatch.setattr(v1_branch_workflows, "_reference", reference)
    monkeypatch.setattr(
        orchestrator_operations, "resolve_orchestrator_operations", lambda: Provider()
    )
    return http, calls, revision, nodes


def estimate(http, **changes):
    params = {
        "env": "prod",
        "job_name": "warehouse_job",
        "mode": "backfill",
        "write_ref": "prod-work",
        "from_time": "2026-09-25T00:00:00Z",
        "to_time": "2026-09-27T00:00:00Z",
        "rebuild_downstream": "true",
        **changes,
    }
    return http.get(
        "/api/v1/assets/warehouse/orders/materialization-estimate",
        params={key: value for key, value in params.items() if value is not None},
    )


def action(plan_hash, **changes):
    return {
        "job_name": "warehouse_job",
        "mode": "backfill",
        "write_ref": "prod-work",
        "from_time": "2026-09-25T00:00:00Z",
        "to_time": "2026-09-27T00:00:00Z",
        "rebuild_downstream": True,
        "dry_run": False,
        "confirmed": True,
        "plan_hash": plan_hash,
        "idempotency_key": "operation-1",
        **changes,
    }


def test_plan_backfill_uses_real_partition_configs_and_downstream_selection(operations):
    http, calls, *_ = operations
    response = estimate(http)
    assert response.status_code == 200, response.text
    plan = response.json()
    assert plan["partition_keys"] == ["2026-09-25", "2026-09-26"]
    assert plan["partition_count"] == 2
    assert plan["selected_assets"] == ["warehouse/orders", "warehouse/summary"]
    assert plan["estimated_cost"] is None
    body = action(plan["plan_hash"])
    result = http.post("/api/v1/assets/warehouse/orders/materialize?env=prod", json=body)
    assert result.status_code == 200, result.text
    assert result.json()["result"]["run_ids"] == ["run-1", "run-2"]
    assert (
        http.post("/api/v1/assets/warehouse/orders/materialize?env=prod", json=body).json()
        == result.json()
    )
    assert len(calls) == 2
    for index, (_, request) in enumerate(calls):
        assert request["partition_key"] == ["2026-09-25", "2026-09-26"][index]
        assert request["run_config"]["ops"]["ingest"]["config"]["date"] == request["partition_key"]
        assert request["asset_selection"] == ["warehouse/orders", "warehouse/summary"]
        assert request["tags"]["phlo/ref"] == "prod-work"
        assert request["tags"]["phlo/actor"] == "alice"
        assert request["tags"]["phlo/ref_hash"] == "head-1"
        assert request["repository_location_name"] == "production_jobs"
    assert calls[0][1]["idempotency_key"] != calls[1][1]["idempotency_key"]


@pytest.mark.parametrize("runs", [2, 3], ids=["the last run", "a run before the last"])
def test_a_plan_of_which_a_run_was_refused_is_not_reported_as_accepted(
    operations, monkeypatch, runs
):
    http, *_ = operations
    until = f"2026-09-{25 + runs}T00:00:00Z"
    asked = []

    class RefusesTheSecond:
        async def materialize_asset(self, _asset, request):
            asked.append(request["partition_key"])
            if len(asked) == 2:
                return {"accepted": False, "message": "The queue is full."}
            return {"accepted": True, "run_id": f"run-{len(asked)}"}

    monkeypatch.setattr(
        orchestrator_operations, "resolve_orchestrator_operations", lambda: RefusesTheSecond()
    )
    plan = estimate(http, to_time=until).json()
    assert len(plan["partition_keys"]) == runs
    response = http.post(
        "/api/v1/assets/warehouse/orders/materialize?env=prod",
        json=action(plan["plan_hash"], to_time=until),
    )

    result = response.json()["result"]
    assert result["accepted"] is False
    assert result["run_ids"] == ["run-1"]  # So that somebody can find what did start.
    assert asked == plan["partition_keys"][:2]


def test_a_backfill_reaches_the_oldest_partition_and_says_which_there_are(operations, monkeypatch):
    http, _, _, nodes = operations
    monkeypatch.setattr(v1_assets, "_PARTITIONS_AT_ONCE", 100)
    newest = date(2026, 9, 27)
    days = [(newest - timedelta(days=back)).isoformat() for back in range(723)]
    for node in nodes:
        node["partitionKeyConnection"]["results"] = days
    oldest = days[-1]

    found = estimate(http, from_time=f"{oldest}T00:00:00Z", to_time=f"{days[-3]}T00:00:00Z")
    before = estimate(http, from_time="2020-01-01T00:00:00Z", to_time=f"{days[-3]}T00:00:00Z")
    many = estimate(http, from_time=f"{oldest}T00:00:00Z", to_time=f"{days[0]}T00:00:00Z")

    assert found.json()["partition_keys"] == [oldest, days[-2]]
    assert before.status_code == 422
    assert f"from {oldest} up to and including {days[0]}" in before.text
    assert many.status_code == 422
    assert "722 parts" in many.text


@pytest.mark.parametrize("revision_field", ["hash", "job"])
def test_changed_revision_refuses_execution(operations, revision_field):
    http, calls, revision, _ = operations
    plan = estimate(http).json()
    revision[revision_field] = "changed"
    response = http.post(
        "/api/v1/assets/warehouse/orders/materialize?env=prod", json=action(plan["plan_hash"])
    )
    assert response.status_code == 409
    assert calls == []


def test_scoped_refs_downstream_permissions_and_unsupported_full_refresh(operations):
    http, calls, _, nodes = operations
    assert estimate(http, write_ref="candidate").status_code == 404
    nodes[1]["hasMaterializePermission"] = False
    assert estimate(http).status_code == 403
    nodes[1]["hasMaterializePermission"] = True
    nodes[0]["tags"] = [{"key": "asset_type", "value": "ingestion"}]
    assert estimate(http, mode="full", from_time=None, to_time=None).status_code == 422
    assert calls == []


def test_full_refresh_requires_work_branch_confirmation_and_a_second_factor(
    operations, monkeypatch
):
    monkeypatch.setattr("phlo.compliance.signatures.step_up.needs_second_factor", lambda: True)
    http, calls, *_ = operations
    assert (
        estimate(http, mode="full", from_time=None, to_time=None, write_ref="main").status_code
        == 403
    )
    plan = estimate(http, mode="full", from_time=None, to_time=None).json()
    body = action(plan["plan_hash"], mode="full", from_time=None, to_time=None)
    assert (
        http.post(
            "/api/v1/assets/warehouse/orders/materialize?env=prod",
            json={**body, "confirmed": False},
        ).status_code
        == 422
    )
    assert (
        http.post("/api/v1/assets/warehouse/orders/materialize?env=prod", json=body).status_code
        == 403
    )
    assert calls == []


def test_full_refresh_accepts_recent_verified_mfa_and_targets_only_root(operations, monkeypatch):
    from datetime import UTC, datetime

    from phlo.capabilities import AuthenticatedSession, AuthPrincipal, AuthResult

    from phlo_api.api import authentication

    http, calls, *_ = operations
    principal = AuthPrincipal(
        subject="alice",
        principal_type="user",
        claims={"amr": ["mfa"], "auth_time": datetime.now(UTC).timestamp()},
    )
    session = AuthenticatedSession(
        principal=principal,
        auth_method="bearer_token",
        provider_name="jwt",
        attributes={
            "jwt_issuer": "issuer",
            "jwt_audience": "audience",
            "jwt_issuer_validated": "true",
            "jwt_audience_validated": "true",
        },
    )
    monkeypatch.setattr(
        authentication,
        "authenticate_request",
        lambda request: AuthResult(authenticated=True, principal=principal, session=session),
    )
    plan = estimate(http, mode="full", from_time=None, to_time=None).json()
    response = http.post(
        "/api/v1/assets/warehouse/orders/materialize?env=prod",
        json=action(plan["plan_hash"], mode="full", from_time=None, to_time=None),
    )
    assert response.status_code == 200, response.text
    assert len(calls) == 1
    assert calls[0][1]["partition_key"] is None
    assert calls[0][1]["tags"]["phlo/full_refresh_asset"] == "warehouse/orders"


def test_adapter_checks_every_selected_asset_permission(monkeypatch):
    import asyncio

    from phlo_api.observatory_api import dagster

    async def details(key):
        return {"has_materialize_permission": key == "orders", "op_names": [key]}

    monkeypatch.setattr(dagster, "get_asset_details", details)
    response = asyncio.run(
        dagster.materialize_asset(
            "orders",
            dagster.MaterializeAssetRequest(
                dry_run=False,
                job_name="orders_job",
                asset_selection=["orders", "summary"],
            ),
        )
    )
    assert response.accepted is False
    assert response.status == "NOT_MATERIALIZABLE"
    with pytest.raises(HTTPException):
        asyncio.run(
            dagster.materialize_asset(
                "orders", dagster.MaterializeAssetRequest(asset_selection=["summary"])
            )
        )


def test_adapter_uses_shared_launch_journal_without_local_fallback(monkeypatch, tmp_path):
    import asyncio

    from phlo.operations.journal_store import FileOperationJournalStore
    from phlo_dagster import operations as provider

    from phlo_api.observatory_api import dagster

    monkeypatch.delenv("PHLO_OPERATIONS_JOURNAL_DIR", raising=False)
    store = FileOperationJournalStore(tmp_path / "shared-journal")
    monkeypatch.setattr(dagster, "durable_operation_journal", lambda: store)
    launches = 0

    async def details(key):
        return {"has_materialize_permission": True, "op_names": [key]}

    async def graphql(url, query, variables=None, **kwargs):
        nonlocal launches
        if "ExistingMaterializationRun" in query:
            return {"data": {"runsOrError": {"__typename": "Runs", "results": []}}}
        launches += 1
        return {
            "data": {
                "launchPipelineExecution": {
                    "__typename": "LaunchRunSuccess",
                    "run": {"runId": "shared-run", "status": "STARTED"},
                }
            }
        }

    monkeypatch.setattr(dagster, "get_asset_details", details)
    monkeypatch.setattr(provider, "_graphql", graphql)
    request = dagster.MaterializeAssetRequest(
        dry_run=False, job_name="orders_job", idempotency_key="shared-key"
    )
    assert asyncio.run(dagster.materialize_asset("orders", request)).run_id == "shared-run"
    assert asyncio.run(dagster.materialize_asset("orders", request)).run_id == "shared-run"
    assert launches == 1


def test_time_range_rejects_partial_partition_and_naive_boundaries():
    keys = ["2026-09-25", "2026-09-27", "2026-09-26"]
    assert v1_assets._time_range_keys(
        keys, "%Y-%m-%d", "2026-09-25T00:00:00Z", "2026-09-27T00:00:00Z"
    ) == ["2026-09-25", "2026-09-26"]
    for start, end in [
        ("2026-09-25T00:00:00", "2026-09-27T00:00:00Z"),
        ("2026-09-25T00:00:00Z", "2026-09-26T12:00:00Z"),
        ("2026-09-24T00:00:00Z", "2026-09-27T00:00:00Z"),
    ]:
        with pytest.raises(HTTPException):
            v1_assets._time_range_keys(keys, "%Y-%m-%d", start, end)


def test_plan_queries_match_installed_dagster_schema():
    from phlo_api.observatory_api import dagster

    schema = create_schema().graphql_schema
    for query in (
        v1_assets.ASSET_QUERY,
        v1_assets.ASSET_DETAIL_QUERY,
        v1_assets._OPERATION_NODE_QUERY,
        v1_assets._OPERATION_JOB_QUERY,
        v1_assets._OPERATION_PARTITION_QUERY,
        dagster._ASSET_OPERATION_PERMISSION_QUERY,
    ):
        assert validate(schema, parse(query)) == []


def test_duplicate_keys_keep_estimate_materialize_and_latest_backfill_scoped(operations):
    http, calls, _, nodes = operations
    stage = copy.deepcopy(nodes)
    for node in stage:
        node["repository"] = {"name": "stage_repo", "location": {"name": "testing_jobs"}}
        node["partitionKeyConnection"]["results"] = ["2026-09-26", "2026-09-25", "2026-09-24"]
    nodes.extend(stage)
    # Prod is first and has newer partitions; a global lookup would reject staging
    # or silently choose the production partition instead.
    plan = estimate(
        http, env="staging", write_ref="candidate", mode="latest", from_time=None, to_time=None
    )
    assert plan.status_code == 200, plan.text
    assert plan.json()["partition_keys"] == ["2026-09-26"]
    response = http.post(
        "/api/v1/assets/warehouse/orders/materialize?env=staging",
        json=action(
            plan.json()["plan_hash"],
            mode="latest",
            write_ref="candidate",
            from_time=None,
            to_time=None,
        ),
    )
    assert response.status_code == 200, response.text
    response = http.post(
        "/api/v1/assets/warehouse/orders/backfill?env=staging",
        json={
            "job_name": "warehouse_job",
            "selection": "latest",
            "idempotency_key": "stage-backfill",
        },
    )
    assert response.status_code == 200, response.text
    unconfirmed = http.post(
        "/api/v1/assets/warehouse/orders/backfill?env=staging",
        json={
            "job_name": "warehouse_job",
            "selection": "latest",
            "idempotency_key": "stage-live-backfill",
            "dry_run": False,
        },
    )
    assert unconfirmed.status_code == 422, unconfirmed.text
    assert len(calls) == 2
    assert calls[0][1]["partition_key"] == "2026-09-26"
    assert calls[1][1]["partitions"] == ["2026-09-26"]
    for _, request in calls:
        assert request["repository_location_name"] == "testing_jobs"
        assert request["repository_name"] == "stage_repo"
        assert request["tags"]["phlo/ref"] == "candidate"
    nodes.append(copy.deepcopy(stage[0]))
    assert estimate(http, env="staging", write_ref="candidate").status_code == 503
    assert len(calls) == 2


@contextmanager
def _native_dagster(monkeypatch, tmp_path, files):
    """A real Dagster instance and workspace that load and run ``files`` in this process.

    ``files`` maps each code location to its definitions file. Code servers and run
    processes are left out: they take seconds to start and the API never sees them.
    """
    import dagster as dg
    from dagster._core.launcher.sync_in_memory_run_launcher import SyncInMemoryRunLauncher
    from dagster._core.remote_origin import InProcessCodeLocationOrigin
    from dagster._core.types.loadable_target_origin import LoadableTargetOrigin
    from dagster._core.workspace.context import WorkspaceProcessContext
    from dagster._core.workspace.load_target import InProcessWorkspaceLoadTarget

    launch = SyncInMemoryRunLauncher.launch_run

    def launch_outside_the_event_loop(launcher, context):
        # The GraphQL request runs an event loop, and Dagster cannot execute a run inside one.
        with ThreadPoolExecutor(max_workers=1) as thread:
            thread.submit(launch, launcher, context).result()

    monkeypatch.setattr(SyncInMemoryRunLauncher, "launch_run", launch_outside_the_event_loop)
    origins = [
        InProcessCodeLocationOrigin(
            LoadableTargetOrigin(
                executable_path=sys.executable,
                python_file=str(definitions),
                attribute="defs",
                working_directory=str(definitions.parent),
            ),
            location_name=location,
        )
        for location, definitions in files.items()
    ]
    instance_dir = tmp_path / "dagster"
    instance_dir.mkdir()
    overrides = {
        "run_coordinator": {
            "module": "dagster._core.run_coordinator.default_run_coordinator",
            "class": "DefaultRunCoordinator",
        },
        "run_launcher": {
            "module": "dagster._core.launcher.sync_in_memory_run_launcher",
            "class": "SyncInMemoryRunLauncher",
        },
        # Capturing a run's output redirects this process's stdout, which an xdist worker
        # talks to its parent over, and leaves ``tail`` processes behind.
        "compute_logs": {
            "module": "dagster._core.storage.noop_compute_log_manager",
            "class": "NoOpComputeLogManager",
        },
    }
    # Loading in this process points SIGTERM at Dagster's interrupt handler.
    sigterm = signal.getsignal(signal.SIGTERM)
    try:
        with (
            dg.instance_for_test(temp_dir=str(instance_dir), overrides=overrides) as instance,
            WorkspaceProcessContext(instance, InProcessWorkspaceLoadTarget(origins)) as workspace,
        ):
            yield instance, workspace.create_request_context()
    finally:
        signal.signal(signal.SIGTERM, sigterm)


def test_duplicate_definitions_execute_in_requested_repository(operations, monkeypatch, tmp_path):
    import asyncio
    import json

    import dagster as dg
    from dagster_graphql.test.utils import execute_dagster_graphql
    from phlo_dagster import operations as provider

    from phlo_api.observatory_api import dagster as adapter

    http, *_ = operations
    files = {}
    for location, factor in [("production_jobs", 1), ("testing_jobs", 5)]:
        directory = tmp_path / location
        directory.mkdir()
        definitions = directory / f"{location}_definitions.py"
        definitions.write_text(
            f"""
import json
from pathlib import Path
import dagster as dg
parts = dg.DailyPartitionsDefinition(start_date="2026-09-24")
@dg.asset(key_prefix="warehouse", partitions_def=parts, config_schema={{"count": int}})
def orders(context):
    count = context.op_execution_context.op_config["count"]
    Path(__file__).with_name("executed.json").write_text(json.dumps({{"count": count, "partition": context.partition_key, "ref": context.run.tags["phlo/ref"]}}))
    return count
@dg.asset(key_prefix="warehouse", partitions_def=parts, ins={{"orders": dg.AssetIn(key=["warehouse", "orders"])}})
def summary(orders):
    Path(__file__).with_name("summary.json").write_text(json.dumps({{"total": orders * 7}}))
    return orders * 7
def partition_config(key):
    return dict(ops=dict(warehouse__orders=dict(config=dict(count=int(key[-2:]) * {factor}))))
config = dg.PartitionedConfig(partitions_def=parts, run_config_for_partition_key_fn=partition_config)
defs = dg.Definitions(assets=[orders, summary], jobs=[dg.define_asset_job("warehouse_job", config=config)], executor=dg.in_process_executor)
""",
            encoding="utf-8",
        )
        files[location] = definitions
    with _native_dagster(monkeypatch, tmp_path, files) as (instance, context):

        async def graphql(query, variables=None):
            result = await asyncio.to_thread(execute_dagster_graphql, context, query, variables)
            assert not result.errors, result.errors
            return {"data": result.data}

        async def transport(url, query, variables, **kwargs):
            return await graphql(query, variables)

        monkeypatch.setattr(v1_assets, "_graphql", graphql)
        monkeypatch.setattr(adapter, "graphql_request", transport)
        monkeypatch.setattr(provider, "_graphql", transport)
        monkeypatch.setattr(
            orchestrator_operations,
            "resolve_orchestrator_operations",
            lambda: orchestrator_operations.LegacyDagsterOrchestratorOperationsProvider(),
        )
        plan = estimate(http, env="staging", write_ref="candidate")
        assert plan.status_code == 200, plan.text
        assert plan.json()["partition_keys"] == ["2026-09-25", "2026-09-26"]
        body = action(plan.json()["plan_hash"], write_ref="candidate")
        # Dagster warns about the deliberately duplicated workspace asset keys.
        # Assert that warning while exercising the repository-qualified launch.
        with pytest.warns(
            UserWarning,
            match="Found MATERIALIZATION nodes for some asset keys in multiple code locations",
        ):
            response = http.post(
                "/api/v1/assets/warehouse/orders/materialize?env=staging", json=body
            )
        assert response.status_code == 200, response.text
        assert response.json()["result"]["accepted"] is True, response.text
        assert (
            http.post("/api/v1/assets/warehouse/orders/materialize?env=staging", json=body).json()
            == response.json()
        )
        run_ids = response.json()["result"]["run_ids"]
        assert len(run_ids) == 2
        for run_id in run_ids:
            run = instance.get_run_by_id(run_id)
            assert run.status == dg.DagsterRunStatus.SUCCESS
            assert (
                run.remote_job_origin.repository_origin.code_location_origin.location_name
                == "testing_jobs"
            )
            assert run.tags["phlo/ref"] == "candidate"
        assert len(instance.get_runs()) == 2
        assert not (tmp_path / "production_jobs" / "executed.json").exists()
        executed = json.loads((tmp_path / "testing_jobs" / "executed.json").read_text())
        assert executed["count"] in (125, 130)
        assert json.loads((tmp_path / "testing_jobs" / "summary.json").read_text())["total"] in (
            875,
            910,
        )
        response = http.post(
            "/api/v1/assets/warehouse/orders/backfill?env=staging",
            json={
                "job_name": "warehouse_job",
                "selection": "latest",
                "idempotency_key": "native-backfill",
                "dry_run": False,
                "confirmed": True,
            },
        )
        assert response.status_code == 200, response.text
        assert response.json()["result"]["accepted"] is True
        backfill = instance.get_backfills()[0]
        assert (
            backfill.partition_set_origin.repository_origin.code_location_origin.location_name
            == "testing_jobs"
        )
        assert backfill.tags["phlo/ref"] == "candidate"
        # Whoever started it follows it at the bottom of every page.
        assert backfill.tags["phlo/actor"]
        assert len(backfill.partition_names) == 1


def test_automatic_plan_discovers_common_implicit_job_and_launches_selection(operations):
    http, calls, _, nodes = operations
    nodes[0]["jobNames"] = ["warehouse_job", "__ASSET_JOB_7", "__ASSET_JOB_3"]
    nodes[1]["jobNames"] = ["warehouse_job", "__ASSET_JOB_7"]
    plan = estimate(http, job_name=None).json()
    assert plan["job_name"] == "__ASSET_JOB_7"
    assert plan["job_selection"] == "automatic"
    assert plan["partition_count"] == 2
    assert plan["selected_assets"] == ["warehouse/orders", "warehouse/summary"]
    assert all(
        plan[field] is None
        for field in (
            "estimated_rows",
            "estimated_bytes",
            "estimated_duration_seconds",
            "estimated_cost",
        )
    )
    body = action(plan["plan_hash"])
    body.pop("job_name")
    response = http.post("/api/v1/assets/warehouse/orders/materialize?env=prod", json=body)
    assert response.status_code == 200, response.text
    assert response.json()["result"]["job_name"] == "__ASSET_JOB_7"
    assert len(calls) == 2
    assert all(call[1]["job_name"] == "__ASSET_JOB_7" for call in calls)
    assert all(
        call[1]["asset_selection"] == ["warehouse/orders", "warehouse/summary"] for call in calls
    )


def test_caller_supplied_count_is_not_a_verified_or_launchable_plan(operations):
    http, calls, *_ = operations
    response = estimate(http, job_name=None, partition_count=3)
    assert response.status_code == 200, response.text
    value = response.json()
    assert value["partition_count"] == 3
    assert value["plan_hash"] is None
    assert value["job_name"] is None
    assert (
        value["workload_status"]
        == "Caller-supplied run count; no launch plan has been verified and no workload source is configured."
    )
    response = http.post(
        "/api/v1/assets/warehouse/orders/materialize?env=prod", json=action(value["plan_hash"])
    )
    assert response.status_code == 409
    assert calls == []


def test_automatic_plan_requires_unique_common_job_and_all_permissions(operations):
    http, calls, _, nodes = operations
    assert estimate(http, job_name=None).status_code == 422
    for node in nodes:
        node["jobNames"] += ["__ASSET_JOB_3", "__ASSET_JOB_7"]
    assert estimate(http, job_name=None).status_code == 422
    assert estimate(http).status_code == 200  # Explicit configured job remains valid.
    nodes[0]["jobNames"].remove("__ASSET_JOB_3")
    nodes[1]["hasMaterializePermission"] = False
    assert estimate(http, job_name=None).status_code == 403
    assert calls == []


@pytest.mark.parametrize("changed", ["job_name", "selected_assets", "op_version"])
def test_automatic_plan_pins_job_identity_selection_and_code(operations, changed):
    http, calls, _, nodes = operations
    for node in nodes:
        node["jobNames"] += ["__ASSET_JOB_7"]
    plan = estimate(http, job_name=None).json()
    body = action(plan["plan_hash"])
    body.pop("job_name")
    if changed == "job_name":
        for node in nodes:
            node["jobNames"] = ["warehouse_job", "__ASSET_JOB_8"]
    elif changed == "selected_assets":
        body["rebuild_downstream"] = False
    else:
        nodes[1]["opVersion"] = "code-2"
    response = http.post("/api/v1/assets/warehouse/orders/materialize?env=prod", json=body)
    assert response.status_code == 409
    assert calls == []


@pytest.mark.parametrize("partitioned", [False, True])
def test_native_implicit_job_executes_only_selected_asset(
    operations, monkeypatch, tmp_path, partitioned
):
    import asyncio

    import dagster as dg
    from dagster_graphql.test.utils import execute_dagster_graphql
    from phlo_dagster import operations as provider

    from phlo_api.observatory_api import dagster as adapter

    http, *_ = operations
    definitions = tmp_path / f"implicit_{partitioned}_definitions.py"
    definitions.write_text(
        f"""
from pathlib import Path
import dagster as dg
parts = dg.DailyPartitionsDefinition(start_date="2026-09-24") if {partitioned!r} else None
@dg.asset(key_prefix="warehouse", partitions_def=parts)
def orders(context):
    Path(__file__).with_name("executed.txt").write_text(context.run.tags["phlo/ref"])
    return 19
@dg.asset(key_prefix="warehouse", deps=[orders], partitions_def=parts)
def summary():
    raise AssertionError("Unselected asset must not execute")
defs = dg.Definitions(assets=[orders, summary], executor=dg.in_process_executor)
""",
        encoding="utf-8",
    )
    with _native_dagster(monkeypatch, tmp_path, {"production_jobs": definitions}) as (
        instance,
        context,
    ):

        async def graphql(query, variables=None):
            result = await asyncio.to_thread(execute_dagster_graphql, context, query, variables)
            assert not result.errors, result.errors
            return {"data": result.data}

        async def transport(url, query, variables, **kwargs):
            return await graphql(query, variables)

        monkeypatch.setattr(v1_assets, "_graphql", graphql)
        monkeypatch.setattr(adapter, "graphql_request", transport)
        monkeypatch.setattr(provider, "_graphql", transport)
        monkeypatch.setattr(
            orchestrator_operations,
            "resolve_orchestrator_operations",
            lambda: orchestrator_operations.LegacyDagsterOrchestratorOperationsProvider(),
        )
        mode = "backfill" if partitioned else "latest"
        start = "2026-09-25T00:00:00Z" if partitioned else None
        end = "2026-09-27T00:00:00Z" if partitioned else None
        response = estimate(
            http,
            job_name=None,
            mode=mode,
            from_time=start,
            to_time=end,
            rebuild_downstream=False,
        )
        assert response.status_code == 200, response.text
        plan = response.json()
        assert plan["job_name"] == "__ASSET_JOB"
        assert plan["selected_assets"] == ["warehouse/orders"]
        assert plan["partition_keys"] == (["2026-09-25", "2026-09-26"] if partitioned else [])
        body = action(
            plan["plan_hash"],
            mode=mode,
            from_time=start,
            to_time=end,
            rebuild_downstream=False,
        )
        body.pop("job_name")
        response = http.post("/api/v1/assets/warehouse/orders/materialize?env=prod", json=body)
        assert response.status_code == 200, response.text
        result = response.json()["result"]
        assert result["accepted"] is True
        run_ids = result["run_ids"]
        assert len(run_ids) == (2 if partitioned else 1)
        for run_id in run_ids:
            run = instance.get_run_by_id(run_id)
            assert run.status == dg.DagsterRunStatus.SUCCESS
            assert run.job_name == "__ASSET_JOB"
            assert run.asset_selection == {dg.AssetKey(["warehouse", "orders"])}
            assert run.tags["phlo/plan"] == plan["plan_hash"]
        if partitioned:
            assert {
                instance.get_run_by_id(run_id).tags["dagster/partition"] for run_id in run_ids
            } == {"2026-09-25", "2026-09-26"}
        assert (tmp_path / "executed.txt").read_text(encoding="utf-8") == "prod-work"


def test_under_wap_materialize_queues_a_wap_launch_per_planned_run(operations, monkeypatch):
    """The Materialize button never starts a run WAP refuses: it queues WAP launches."""
    from phlo.orchestrators.wap.serial import WapLaunchQueue

    http, calls, *_ = operations
    monkeypatch.setattr(v1_assets, "_wap_launches_queued", lambda: True)
    plan = estimate(http, write_ref=None).json()
    endpoint = "/api/v1/assets/warehouse/orders/materialize?env=prod"

    other_ref = http.post(endpoint, json=action(plan["plan_hash"]))
    assert other_ref.status_code == 422
    assert "publish to main" in other_ref.text

    result = http.post(endpoint, json=action(plan["plan_hash"], write_ref=None))

    assert result.status_code == 200, result.text
    body = result.json()["result"]
    assert body["accepted"] is True
    assert body["run_ids"] == []
    assert [run["status"] for run in body["runs"]] == ["QUEUED", "QUEUED"]
    assert calls == []
    queue = WapLaunchQueue(Path(os.environ["PHLO_PROJECT_PATH"]))
    queued = queue.queued()
    assert {launch.logical_run_id for launch in queued} == {
        run["logical_run_id"] for run in body["runs"]
    }
    for launch in queued:
        assert launch.assets == ("warehouse/orders", "warehouse/summary")
        assert launch.launch["kind"] == "request"
        assert launch.launch["environment"] == "prod"
        assert launch.launch["tags"]["phlo/actor"] == "alice"
        assert launch.launch["partition_key"] in {"2026-09-25", "2026-09-26"}
        assert launch.launch["partitioned_keys"] == ["warehouse/orders", "warehouse/summary"]
    # A replay returns the same queued launches and queues nothing more.
    again = http.post(endpoint, json=action(plan["plan_hash"], write_ref=None))
    assert again.json() == result.json()
    assert len(queue.queued()) == 2


def test_under_wap_a_table_without_days_is_not_sealed_to_the_day(operations, monkeypatch):
    """The run refuses a table that builds another part than its launch says."""
    from phlo.orchestrators.wap.serial import WapLaunchQueue

    http, _, _, nodes = operations
    monkeypatch.setattr(v1_assets, "_wap_launches_queued", lambda: True)
    summary = next(node for node in nodes if node["assetKey"]["path"][-1] == "summary")
    summary["partitionDefinition"] = None
    plan = estimate(http, write_ref=None).json()

    result = http.post(
        "/api/v1/assets/warehouse/orders/materialize?env=prod",
        json=action(plan["plan_hash"], write_ref=None),
    )

    assert result.status_code == 200, result.text
    queued = WapLaunchQueue(Path(os.environ["PHLO_PROJECT_PATH"])).queued()
    assert len(queued) == 2
    for launch in queued:
        assert launch.assets == ("warehouse/orders", "warehouse/summary")
        assert launch.launch["partitioned_keys"] == ["warehouse/orders"]


def test_under_wap_backfill_queues_one_wap_launch_per_partition(operations, monkeypatch):
    from phlo.orchestrators.wap.serial import WapLaunchQueue

    http, calls, *_ = operations
    monkeypatch.setattr(v1_assets, "_wap_launches_queued", lambda: True)
    response = http.post(
        "/api/v1/assets/warehouse/orders/backfill?env=prod",
        json={
            "job_name": "warehouse_job",
            "selection": "explicit",
            "partitions": ["2026-09-26", "2026-09-25"],
            "dry_run": False,
            "confirmed": True,
            "idempotency_key": "backfill-1",
        },
    )

    assert response.status_code == 200, response.text
    result = response.json()["result"]
    assert result["status"] == "QUEUED"
    assert result["details"]["partitions"] == ["2026-09-25", "2026-09-26"]
    assert calls == []
    queued = WapLaunchQueue(Path(os.environ["PHLO_PROJECT_PATH"])).queued()
    assert sorted(launch.launch["partition_key"] for launch in queued) == [
        "2026-09-25",
        "2026-09-26",
    ]
    assert {launch.assets for launch in queued} == {("warehouse/orders",)}


def test_under_wap_an_orchestrator_that_starts_queued_launches_is_told_to(monkeypatch, tmp_path):
    from phlo.capabilities.orchestrator_reads import FEATURE_WAP_QUEUE
    from phlo.orchestrators.wap.serial import WapLaunchQueue

    monkeypatch.setenv("PHLO_PROJECT_PATH", str(tmp_path))
    started = []

    class Model:
        features = frozenset({FEATURE_WAP_QUEUE})

        async def start_queued_launch(self, logical_run_id):
            started.append(logical_run_id)

    class Refusing(Model):
        async def start_queued_launch(self, logical_run_id):
            from phlo.capabilities.orchestrator_reads import OrchestratorActionRefused

            raise OrchestratorActionRefused("paused")

    request = {
        "asset_selection": ["orders"],
        "partition_key": None,
        "idempotency_key": "k-1",
        "tags": {"phlo/actor": "alice", "phlo/ref": "main"},
        "environment": "dev",
    }
    result = asyncio.run(v1_assets._queue_wap_launch(Model(), "orders", request))
    assert started == [result["logical_run_id"]]
    queue = WapLaunchQueue(tmp_path)
    # Routing tags come from the launch, never from the caller.
    assert queue.get(result["logical_run_id"]).launch["tags"] == {"phlo/actor": "alice"}

    with pytest.raises(Exception, match="paused"):
        asyncio.run(
            v1_assets._queue_wap_launch(Refusing(), "orders", {**request, "idempotency_key": "k-2"})
        )
    # Nothing will start it, so it does not hold later runs of the asset up.
    assert [launch.logical_run_id for launch in queue.queued()] == [result["logical_run_id"]]

    class Lost(Model):
        async def start_queued_launch(self, logical_run_id):
            from phlo.capabilities.orchestrator_reads import OrchestratorUnavailable

            raise OrchestratorUnavailable("response lost")

    with pytest.raises(Exception, match="response lost"):
        asyncio.run(
            v1_assets._queue_wap_launch(Lost(), "orders", {**request, "idempotency_key": "k-3"})
        )
    # The orchestrator may have started it: the run it started needs the record.
    assert len(queue.queued()) == 2


def test_a_wap_backfill_queues_in_order_then_starts_every_partition(monkeypatch, tmp_path):
    import asyncio

    from phlo.capabilities.orchestrator_reads import FEATURE_WAP_QUEUE
    from phlo.orchestrators.wap.serial import WapLaunchQueue

    from phlo_api.api import v1_assets

    monkeypatch.setenv("PHLO_PROJECT_PATH", str(tmp_path))
    started: list[str] = []
    in_flight = {"now": 0, "most": 0}

    class Model:
        features = frozenset({FEATURE_WAP_QUEUE})

        async def start_queued_launch(self, logical_run_id):
            in_flight["now"] += 1
            in_flight["most"] = max(in_flight["most"], in_flight["now"])
            await asyncio.sleep(0)
            in_flight["now"] -= 1
            started.append(logical_run_id)

    partitions = [f"2026-11-{day:02d}" for day in range(1, 31)]
    result = asyncio.run(
        v1_assets._queue_wap_backfill(
            Model(), "orders", partitions, actor="alice", idempotency_key="k", environment="dev"
        )
    )
    ids = result["details"]["logical_run_ids"]
    assert sorted(started) == sorted(ids)
    assert 1 < in_flight["most"] <= v1_assets._START_CONCURRENCY
    queued = WapLaunchQueue(tmp_path).queued()
    # Their place in line follows the partitions, whatever order they started in.
    assert [launch.launch["partition_key"] for launch in queued] == partitions


def test_a_plan_s_queued_wap_launches_are_started_once_all_are_in_line(monkeypatch, tmp_path):
    import asyncio

    from phlo.capabilities.orchestrator_reads import FEATURE_WAP_QUEUE

    monkeypatch.setenv("PHLO_PROJECT_PATH", str(tmp_path))
    started: list[str] = []

    class Model:
        features = frozenset({FEATURE_WAP_QUEUE})

        async def start_queued_launch(self, logical_run_id):
            started.append(logical_run_id)

    results = [{"logical_run_id": "request-a"}, {"logical_run_id": "request-b"}]
    asyncio.run(v1_assets._start_wap_launches(Model(), True, False, results))
    assert sorted(started) == ["request-a", "request-b"]
    # A dry run, or WAP off, starts nothing.
    asyncio.run(v1_assets._start_wap_launches(Model(), True, True, results))
    asyncio.run(v1_assets._start_wap_launches(Model(), False, False, results))
    assert len(started) == 2


def test_a_wap_backfill_that_fails_part_way_withdraws_what_it_queued(monkeypatch, tmp_path):
    """The caller is told nothing ran, so no queued partition may start later."""
    import asyncio

    from phlo.orchestrators.wap.serial import WapLaunchQueue

    from phlo_api.api import v1_assets

    monkeypatch.setenv("PHLO_PROJECT_PATH", str(tmp_path))
    queue_launch = v1_assets._queue_wap_launch
    calls = {"n": 0}

    async def flaky(model, asset_id, request, *, start=True):
        calls["n"] += 1
        if calls["n"] == 3:
            raise OSError("volume full")
        return await queue_launch(model, asset_id, request, start=start)

    monkeypatch.setattr(v1_assets, "_queue_wap_launch", flaky)
    with pytest.raises(OSError, match="volume full"):
        asyncio.run(
            v1_assets._queue_wap_backfill(
                None,
                "orders",
                ["2026-11-01", "2026-11-02", "2026-11-03"],
                actor="alice",
                idempotency_key="k",
                environment="dev",
            )
        )
    assert WapLaunchQueue(tmp_path).queued() == []


def test_a_wap_backfill_whose_start_fails_withdraws_its_queued_launches(monkeypatch, tmp_path):
    """Airflow went away part way: the caller is told it failed, so none start later."""
    import asyncio

    from phlo.capabilities.orchestrator_reads import FEATURE_WAP_QUEUE, OrchestratorUnavailable
    from phlo.orchestrators.wap.serial import WapLaunchQueue

    from phlo_api.api import v1_assets

    monkeypatch.setenv("PHLO_PROJECT_PATH", str(tmp_path))

    class Model:
        features = frozenset({FEATURE_WAP_QUEUE})

        async def start_queued_launch(self, logical_run_id):
            raise OrchestratorUnavailable("Airflow is unavailable.")

    with pytest.raises(Exception, match="unavailable"):
        asyncio.run(
            v1_assets._queue_wap_backfill(
                Model(),
                "orders",
                ["2026-11-01", "2026-11-02"],
                actor="alice",
                idempotency_key="k",
                environment="dev",
            )
        )
    assert WapLaunchQueue(tmp_path).queued() == []
