"""Read and drive the project's orchestrator through its ``orchestrator_read_model``.

The v1 routes build asset, run, job and schedule pages from internal records:
asset nodes, run rows and materialization events whose field names follow the
shared run-row shape of :mod:`phlo.capabilities.events`. An orchestrator that
declares an ``orchestrator_read_model`` (Airflow) is read through it, and this
module turns its neutral records into those internal records, so every view,
scope check and validation runs unchanged. The routes keep their built-in
GraphQL reader for an orchestrator that declares no read model (Dagster). No
route names an orchestrator (ADR 0127).
"""

from __future__ import annotations

import json
from collections.abc import Awaitable, Iterable, Mapping
from datetime import datetime
from typing import Any, TypeVar

from phlo.application.discovery import discover_capabilities
from phlo.capabilities import get_capability_registry
from phlo.capabilities.orchestrator_reads import (
    OrchestratorActionRefused,
    OrchestratorAsset,
    OrchestratorCheckExecution,
    OrchestratorInvalid,
    OrchestratorMaterialization,
    OrchestratorReadModel,
    OrchestratorRun,
    OrchestratorUnavailable,
)

from phlo_api.errors import BackendUnavailableError, BadGatewayError

T = TypeVar("T")

# Not a Dagster repository: the one set of definitions a read model serves.
REPOSITORY_NAME = "__repository__"


def active_read_model() -> OrchestratorReadModel | None:
    """The read model of the orchestrator that runs the project, if it declares one."""
    from phlo.orchestrators.selection import active_orchestrator_name

    registry = get_capability_registry()
    if not registry.list("orchestrator_read_model"):
        discover_capabilities()
    name = active_orchestrator_name()
    for spec in registry.list("orchestrator_read_model"):
        if spec.name == name:
            return spec.provider
    return None


async def call[T](awaitable: Awaitable[T]) -> T:
    """Await a read-model call, mapping its failures onto API errors."""
    try:
        return await awaitable
    except OrchestratorUnavailable as exc:
        raise BackendUnavailableError(str(exc) or "The orchestrator is unavailable.") from exc
    except OrchestratorInvalid as exc:
        raise BadGatewayError(str(exc) or "The orchestrator returned an invalid response.") from exc
    except OrchestratorActionRefused as exc:
        # A refusal means the orchestrator started or changed nothing, so an
        # idempotent action may be retried (no unknown-outcome exclusion).
        from phlo_api.api.operation_controls import MutationDeferred

        raise MutationDeferred(
            status_code=409, detail=str(exc) or "The orchestrator refused the request."
        ) from exc


def require_feature(model: OrchestratorReadModel, feature: str, action: str) -> None:
    """Refuse ``action`` when the orchestrator does not implement ``feature``."""
    if feature not in model.features:
        from phlo_api.api.operation_controls import MutationDeferred

        raise MutationDeferred(
            status_code=501,
            detail=f"The project's orchestrator does not support {action}.",
        )


def key_path(key: Iterable[str]) -> dict[str, list[str]]:
    """An asset key as the internal ``{"path": [...]}`` record."""
    return {"path": list(key)}


def _seconds(value: datetime | None) -> float | None:
    return value.timestamp() if value is not None else None


def tag_list(tags: Mapping[str, str]) -> list[dict[str, str]]:
    """Tags as the internal ``[{"key", "value"}]`` list."""
    return [{"key": key, "value": value} for key, value in sorted(tags.items())]


def run_row(run: OrchestratorRun) -> dict[str, Any]:
    """A run in the shared run-row shape the run views read."""
    return {
        "__typename": "Run",
        "runId": run.run_id,
        "launchRunId": run.launch_run_id,
        "status": run.status,
        "creationTime": _seconds(run.created_at),
        "startTime": _seconds(run.started_at),
        "endTime": _seconds(run.ended_at),
        "pipelineName": run.job_id,
        "assetSelection": [key_path(key) for key in run.assets] or None,
        "tags": tag_list(run.tags),
        "repositoryOrigin": {
            "repositoryLocationName": run.location,
            "repositoryName": REPOSITORY_NAME,
        },
    }


def metadata_entries(metadata: Mapping[str, Any]) -> list[dict[str, Any]]:
    """Asset or write metadata as the internal labelled entries the views parse."""
    entries: list[dict[str, Any]] = []
    for label, value in metadata.items():
        if label == "phlo/column_schema" and isinstance(value, list):
            columns = [
                {
                    "name": str(column.get("name", "")),
                    "type": str(column.get("type", "")),
                    "description": str(column.get("description", "")),
                }
                for column in value
                if isinstance(column, dict)
            ]
            entries.append(
                {
                    "__typename": "TableSchemaMetadataEntry",
                    "label": "phlo/column_schema",
                    "schema": {"columns": columns},
                }
            )
            continue
        if value is None:
            entries.append({"__typename": "NullMetadataEntry", "label": label})
        elif isinstance(value, bool):
            entries.append({"__typename": "BoolMetadataEntry", "label": label, "boolValue": value})
        elif isinstance(value, int):
            entries.append(
                {
                    "__typename": "IntMetadataEntry",
                    "label": label,
                    "intValue": value,
                    "intRepr": str(value),
                }
            )
        elif isinstance(value, float):
            entries.append(
                {"__typename": "FloatMetadataEntry", "label": label, "floatValue": value}
            )
        elif isinstance(value, str):
            entries.append({"__typename": "TextMetadataEntry", "label": label, "text": value})
        else:
            entries.append(
                {
                    "__typename": "JsonMetadataEntry",
                    "label": label,
                    "jsonString": json.dumps(value, default=str),
                }
            )
    return entries


def materialization_event(
    item: OrchestratorMaterialization, location: str, *, partitioned: bool
) -> dict[str, Any]:
    """A write as the internal materialization event (milliseconds, like the views expect)."""
    return {
        "timestamp": str(int(item.timestamp.timestamp() * 1000)),
        "runId": item.run_id,
        "partition": item.partition if partitioned else None,
        "runOrError": run_row(item.run)
        if item.run is not None
        else {"__typename": "RunNotFoundError"},
        "metadataEntries": metadata_entries(item.metadata),
    }


def asset_node(
    asset: OrchestratorAsset,
    materializations: Iterable[OrchestratorMaterialization],
    location: str,
) -> dict[str, Any]:
    """An asset as the internal asset node the asset views read."""
    partitioned = asset.partition_kind is not None
    return {
        "id": ".".join(asset.key),
        "assetKey": key_path(asset.key),
        "description": asset.description,
        "computeKind": None,
        "kinds": list(asset.kinds),
        "groupName": asset.group,
        "isMaterializable": asset.materializable,
        "isObservable": False,
        "isPartitioned": partitioned,
        "hasMaterializePermission": asset.materializable,
        "repository": {"name": REPOSITORY_NAME, "location": {"name": location}},
        "hasAssetChecks": bool(asset.checks),
        "tags": tag_list(asset.tags),
        "jobNames": list(asset.job_ids),
        "dependencyKeys": [key_path(dep) for dep in asset.deps],
        "internalFreshnessPolicy": {
            "__typename": "TimeWindowFreshnessPolicy",
            "failWindowSeconds": asset.freshness_fail_seconds,
        }
        if asset.freshness_fail_seconds
        else None,
        "metadataEntries": metadata_entries(asset.metadata),
        "assetMaterializations": [
            materialization_event(item, location, partitioned=partitioned)
            for item in materializations
        ],
        "partitionDefinition": {"type": "TIME_WINDOW", "fmt": "%Y-%m-%d"}
        if asset.partition_kind == "daily"
        else ({"type": "STATIC"} if partitioned else None),
        "assetChecksOrError": {
            "__typename": "AssetChecks",
            "checks": [
                {"name": check.name, "description": check.description} for check in asset.checks
            ],
        },
        "_phlo_check_definition_scope": "unique",
    }


async def asset_nodes(
    model: OrchestratorReadModel, *, limit_per_asset: int = 100
) -> tuple[list[dict[str, Any]], set[str]]:
    """Every asset node with its recent writes, and the locations the orchestrator serves."""
    locations = await call(model.locations())
    assets = await call(model.list_assets())
    writes = await call(model.list_materializations(None, limit_per_asset=limit_per_asset))
    by_key: dict[tuple[str, ...], list[OrchestratorMaterialization]] = {}
    for item in writes:
        by_key.setdefault(tuple(item.asset_key), []).append(item)
    location = next(iter(sorted(locations)), "")
    return [asset_node(asset, by_key.get(tuple(asset.key), []), location) for asset in assets], (
        locations
    )


def check_execution(item: OrchestratorCheckExecution) -> dict[str, Any]:
    """A check evaluation as the internal check execution record."""
    return {
        "status": item.status,
        "runId": item.run_id,
        "timestamp": item.timestamp.timestamp(),
        "evaluation": None
        if item.passed is None
        else {
            "success": item.passed,
            "severity": item.severity,
            "metadataEntries": metadata_entries(item.metadata),
        },
        "run": {
            "runId": item.run_id,
            "launchRunId": item.run.launch_run_id if item.run else None,
            "tags": tag_list(item.run.tags if item.run else {}),
            "repositoryOrigin": {
                "repositoryLocationName": item.run.location if item.run else "",
                "repositoryName": REPOSITORY_NAME,
            },
        },
    }
