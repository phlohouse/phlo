"""Environment-scoped asset and overview read models for /api/v1."""

from __future__ import annotations

import asyncio
import base64
import hashlib
import json
import math
import re
from collections.abc import Callable, Collection
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Annotated, Any, Literal

import httpx
from fastapi import APIRouter, HTTPException, Query, Request
from phlo.capabilities.asset_roles import (
    ASSET_TYPE_TAG,
    DESCRIPTION_TAG,
    FULL_REFRESH_TAG,
    INGESTION,
    READS_METADATA,
    SUPPORTED,
    tag_list_declares,
)
from phlo.capabilities.orchestrator_reads import (
    FEATURE_BACKFILL,
    FEATURE_CHECK_HISTORY,
    FEATURE_LAUNCH,
    FEATURE_PARTITIONS,
    FEATURE_WAP_QUEUE,
    OrchestratorActionRefused,
)
from phlo.capabilities.sql_write import person_of
from phlo.config.project import load_project_model
from phlo.descriptions import described, project_descriptions
from phlo.domains import Placed, declared_domain, declared_folder, domains
from phlo.logging import get_logger
from phlo.orchestrators.backfills import BACKFILL_TAGS, backfill_tags
from phlo.orchestrators.turned_off import refusal
from phlo.plugins.observatory_settings import (
    OperationalSettings,
    StorageUnavailableError,
    get_operational_settings,
)
from phlo.table_checks import TABLE_CHECKS_METADATA, read_table_checks
from phlo.wap_approval import requires_approval
from pydantic import AwareDatetime, ConfigDict, Field

from phlo_api import engine_columns, exported_files
from phlo_api.api.asset_preview_filters import preview_filters, preview_where
from phlo_api.api.authentication import get_request_principal
from phlo_api.api.operation_controls import project_root, shared_operation_controls
from phlo_api.api.v1 import _run_on_ref, _target
from phlo_api.api.v1_audit_proposals import (
    AssetAuditProposal,
    AssetAuditProposalRequest,
    AssetAuditProposalView,
    AssetAuditTestResult,
    audit_schema_digest,
    create_audit_proposal,
    evaluate_audit_rules,
    generate_check_file,
    get_audit_proposal,
    require_fitting_rules,
)
from phlo_api.api.v1_git_review import (
    AssetAuditDraftPullRequest,
    AssetAuditPublishRequest,
    GitReviewConfig,
    GitReviewConflict,
    GitReviewUnavailable,
    project_git_review_client,
    project_git_review_config,
    publish_project_draft_pr,
)
from phlo_api.api.v1_query import QuerySessionView, start_exact_asset_count
from phlo_api.check_details import may_see_rows, without_values
from phlo_api.data_changes import DeclaredTable
from phlo_api.errors import (
    BackendUnavailableError,
    BadGatewayError,
    ConflictError,
    NotFoundError,
    UnprocessableInputError,
)
from phlo_api.exported_files import Exported
from phlo_api.kept import Kept
from phlo_api.observatory_api.dagster import graphql_request, resolve_dagster_url
from phlo_api.observatory_api.v1_preview import (
    PreviewLimitExceeded,
    PreviewUnavailable,
    execute_preview,
    preview_catalog,
    quote_table,
)
from phlo_api.orchestrator_reads import active_read_model
from phlo_api.orchestrator_reads import asset_nodes as read_model_asset_nodes
from phlo_api.orchestrator_reads import call as orchestrator_call
from phlo_api.orchestrator_reads import check_execution as orchestrator_check_execution
from phlo_api.orchestrator_reads import require_feature as require_orchestrator_feature
from phlo_api.orchestrator_reads import run_row as orchestrator_run_row
from phlo_api.problems.kept import open_problems
from phlo_api.security_manifest import HTTP_ROUTE_MANIFEST, enforce_http_operation
from phlo_api.settings import get_deployment_settings
from phlo_api.sql_access import access_of
from phlo_api.usage import QueryUsagePage, read_query_usage
from phlo_api.v1_contract import (
    Environment,
    EnvironmentTarget,
    ProviderActionResult,
    RunStatus,
    WireModel,
)

logger = get_logger(__name__)
router = APIRouter(tags=["v1 assets"])
Limit = Annotated[int, Query(ge=1, le=500)]
CheckLimit = Annotated[int, Query(ge=1, le=100)]
_CHECK_DEFINITION_LIMIT = 100
_CHECK_EXECUTION_SCAN_LIMIT = 101
_OVERVIEW_CHECK_ASSET_LIMIT = 50
_OVERVIEW_CHECK_LIMIT = 100
_CHECK_INVENTORY_METADATA_KEY = "phlo/asset-check-inventory"
_CHECK_INVENTORY_VERSION = 1
_CHECK_INVENTORY_MAX_BYTES = 16_384
_EXACT_COUNT_SNAPSHOT_LOOKUP_TIMEOUT_SECONDS = 5

SchemaSource = Literal["materialization", "definition", "catalog", "unavailable"]
ASSET_QUERY = """query V1Assets {
  repositoriesOrError {
    __typename
    ... on RepositoryConnection {
      nodes {
        name
        location { name }
        assetNodes {
          id assetKey { path } description computeKind kinds groupName isMaterializable isObservable isPartitioned
          repository { name location { name } }
          hasAssetChecks
          tags { key value }
          jobNames
          dependencyKeys { path }
          internalFreshnessPolicy { __typename ... on TimeWindowFreshnessPolicy { failWindowSeconds } }
          metadataEntries {
            __typename label
            ... on TextMetadataEntry { text }
            ... on JsonMetadataEntry { jsonString }
            ... on TableSchemaMetadataEntry { schema { columns { name type description } } }
            ... on TableColumnLineageMetadataEntry {
              lineage { columnName columnDeps { assetKey { path } columnName } }
            }
          }
          assetMaterializations(limit: 100) {
            timestamp runId partition
            runOrError {
              __typename
              ... on Run { runId status pipelineName tags { key value } repositoryOrigin { repositoryLocationName } }
            }
            metadataEntries {
              label
              ... on TextMetadataEntry { text }
              ... on JsonMetadataEntry { jsonString }
              ... on IntMetadataEntry { intValue intRepr }
              ... on TableSchemaMetadataEntry { schema { columns { name type description } } }
              ... on TableColumnLineageMetadataEntry {
                lineage { columnName columnDeps { assetKey { path } columnName } }
              }
            }
          }
        }
      }
    }
  }
}"""
ASSET_DETAIL_QUERY = """query V1AssetDetail($assetKey: AssetKeyInput!) {
  assetNodeOrError(assetKey: $assetKey) {
    __typename
    ... on AssetNode {
      id assetKey { path } description computeKind kinds groupName isMaterializable isObservable isPartitioned
      repository { name location { name } }
      tags { key value }
      jobNames
      dependencyKeys { path }
      internalFreshnessPolicy { __typename ... on TimeWindowFreshnessPolicy { failWindowSeconds } }
      metadataEntries {
        __typename label description
        ... on TextMetadataEntry { text }
        ... on JsonMetadataEntry { jsonString }
        ... on TableSchemaMetadataEntry { schema { columns { name type description } } }
        ... on TableColumnLineageMetadataEntry {
          lineage { columnName columnDeps { assetKey { path } columnName } }
        }
      }
      assetMaterializations(limit: 1) {
        timestamp runId partition
        runOrError {
          __typename
          ... on Run { runId status pipelineName tags { key value } repositoryOrigin { repositoryLocationName } }
        }
        metadataEntries {
          label
          ... on TextMetadataEntry { text }
          ... on JsonMetadataEntry { jsonString }
          ... on IntMetadataEntry { intValue intRepr }
          ... on TableSchemaMetadataEntry { schema { columns { name type description } } }
          ... on TableColumnLineageMetadataEntry {
            lineage { columnName columnDeps { assetKey { path } columnName } }
          }
        }
      }
    }
    ... on AssetNotFoundError { message }
  }
}"""
BACKFILL_PARTITION_SET_QUERY = """query V1BackfillPartitionSet($repositorySelector: RepositorySelector!, $partitionSetName: String!) {
  partitionSetOrError(repositorySelector: $repositorySelector, partitionSetName: $partitionSetName) {
    __typename
    ... on PartitionSet {
      pipelineName
      repositoryOrigin { repositoryLocationName repositoryName }
    }
    ... on PartitionSetNotFoundError { message }
  }
}"""
ASSET_RUNS_QUERY = """query V1AssetRuns($limit: Int!, $cursor: String) {
  runsFeedOrError(limit: $limit, cursor: $cursor, view: RUNS) {
    __typename
    ... on RunsFeedConnection {
      results {
        ... on Run {
          __typename runId status creationTime startTime endTime pipelineName
          repositoryOrigin { repositoryName repositoryLocationName }
          tags { key value }
          assetSelection { path }
        }
      }
      cursor hasMore
    }
    ... on PythonError { message }
  }
}"""
ASSET_CHECKS_QUERY = """query V1AssetChecks($repositorySelector: RepositorySelector!, $limit: Int!, $includeLegacy: Boolean!) {
  repositoriesOrError(repositorySelector: $repositorySelector) {
    __typename
    ... on RepositoryConnection {
      nodes {
        name
        location { name }
        assetNodes {
          assetKey { path }
          repository { name location { name } }
          metadataEntries {
            label
            ... on JsonMetadataEntry { jsonString }
          }
          assetChecksOrError(limit: $limit) @include(if: $includeLegacy) {
            __typename
            ... on AssetChecks { checks { name description } }
            ... on AssetCheckNeedsMigrationError { message }
          }
        }
      }
    }
  }
}"""
ASSET_CHECK_EXECUTIONS_QUERY = """query V1AssetCheckExecutions($assetKey: AssetKeyInput!, $checkName: String!, $limit: Int!) {
  assetCheckExecutions(assetKey: $assetKey, checkName: $checkName, limit: $limit) {
    status runId timestamp
    evaluation {
      success
      severity
      metadataEntries {
        __typename label
        ... on TextMetadataEntry { text }
        ... on IntMetadataEntry { intValue }
        ... on FloatMetadataEntry { floatValue }
        ... on BoolMetadataEntry { boolValue }
        ... on JsonMetadataEntry { jsonString }
      }
    }
    run { runId tags { key value } repositoryOrigin { repositoryLocationName repositoryName } }
  }
}"""


class AssetWriteCount(WireModel):
    run_id: str
    job_id: str | None = None
    timestamp: datetime
    rows_inserted: int | None = Field(default=None, ge=0)
    rows_deleted: int | None = Field(default=None, ge=0)


class AssetTransformRunView(WireModel):
    status: str | None = None
    action: str | None = None
    reasons: list[str] = Field(default_factory=list)
    run_id: str | None = None
    plan_id: str | None = None
    duration_ms: int | None = None
    counts: dict[str, int] = Field(default_factory=dict)
    previous_version: str | None = None
    desired_version: str | None = None
    sql_hash: str | None = None
    query_id: str | None = None


class AssetTransformView(WireModel):
    engine: str = "phlo-transform"
    model: str
    target: str | None = None
    materialization: str | None = None
    version: str | None = None
    path: str | None = None
    workspace: str | None = None
    tags: list[str] = Field(default_factory=list)
    sources: list[str] = Field(default_factory=list)
    source_assets: list[str] = Field(default_factory=list)
    tests: list[str] = Field(default_factory=list)
    last_run: AssetTransformRunView | None = None


class TransformModelView(WireModel):
    asset_id: str
    key: list[str]
    model: str
    target: str | None = None
    materialization: str | None = None
    version: str | None = None
    path: str | None = None
    workspace: str | None = None
    tags: list[str] = Field(default_factory=list)
    dependencies: list[list[str]] = Field(default_factory=list)
    sources: list[str] = Field(default_factory=list)
    source_assets: list[str] = Field(default_factory=list)
    tests: list[str] = Field(default_factory=list)
    last_run: AssetTransformRunView | None = None


class TransformWorkspaceView(WireModel):
    env: Environment
    status: Literal["available", "unavailable"]
    engine: str = "phlo-transform"
    reason: str | None = None
    workspace: str | None = None
    model_count: int = Field(default=0, ge=0)
    test_count: int = Field(default=0, ge=0)
    source_count: int = Field(default=0, ge=0)
    models: list[TransformModelView] = Field(default_factory=list)


# Where a table's limit is written. The first that has one counts.
LimitPlace = Literal["descriptions", "code", "settings"]


class AssetView(WireModel):
    id: str
    key: list[str]
    description: str | None
    compute_kind: str | None
    group_name: str | None
    is_source: bool
    dependencies: list[list[str]]
    last_materialization_at: datetime | None
    last_run_id: str | None
    freshness_observed_at: datetime | None = None
    freshness_source: Literal["dagster_materialization", "iceberg_snapshot"] | None = None
    freshness_status: Literal["fresh", "stale", "unknown"] = "unknown"
    freshness_reason: (
        Literal[
            "missing_sla",
            "no_observation",
            "future_observation",
            "invalid_observation",
            "catalog_unavailable",
            "ambiguous_observation",
        ]
        | None
    ) = None
    relation: str | None = None
    history_scoped: bool = True
    reports: list[str] = Field(default_factory=list)
    owner: str | None = None
    # What it is about, such as Shop: from its load, from what it is made of, or as someone said.
    domain: str | None = None
    # Whether a person wrote the domain in the project's descriptions.
    domain_said: bool = False
    source_name: str | None = None
    schema_contract: str | None = None
    row_count: int | None = Field(default=None, ge=0)
    # What can be loaded of it: only the newest, days chosen again, everything again.
    load_modes: list[Literal["latest", "backfill", "full"]] = Field(default_factory=list)
    size_bytes: int | None = Field(default=None, ge=0)
    table_metadata_error: str | None = None
    materializations: list[AssetWriteCount] = Field(default_factory=list)
    materialization_history_truncated: bool = False
    layer: Literal["bronze", "silver", "gold"] | None = None
    # It is late after this long without a load, and where that is written.
    freshness_sla_seconds: float | None = Field(default=None, gt=0)
    freshness_from: LimitPlace | None = None
    # Someone turned it off: nothing runs it, and its table stays as it is.
    turned_off: bool = False
    repository_name: str | None = Field(default=None, exclude=True)
    job_names: list[str] = Field(default_factory=list, exclude=True)
    is_ingestion: bool = Field(default=False, exclude=True)
    check_definition_scope: Literal["unique", "ambiguous", "unknown"] = Field(
        default="unknown", exclude=True
    )
    transform: AssetTransformView | None = None
    # The files it writes, for an export. Tables have none.
    exported: Exported | None = None


class AssetPage(WireModel):
    env: Environment
    items: list[AssetView]
    next_cursor: str | None


class AssetDetail(AssetView):
    columns: list[AssetColumn]
    schema_observed_at: datetime | None
    schema_source: SchemaSource = "unavailable"
    current_snapshot_id: str | None = None
    sort_order: list[str] | None = None
    column_lineage: dict[str, list[ColumnLineageDependency]] | None = None
    downstream: list[AssetView] = Field(default_factory=list)


class AssetExactCount(WireModel):
    env: Environment
    nessie_ref: str
    source: Literal["trino_count_star"]
    observed_at: datetime
    snapshot_id: str
    query: QuerySessionView


class AssetColumn(WireModel):
    name: str
    type: str | None
    description: str | None
    nullable: bool | None = None


class ColumnLineageDependency(WireModel):
    asset_key: list[str]
    column_name: str


class AssetRun(WireModel):
    run_id: str
    job_id: str
    status: RunStatus
    created_at: AwareDatetime
    started_at: AwareDatetime | None
    ended_at: AwareDatetime | None
    duration_seconds: float | None = Field(ge=0)
    selected_assets: list[list[str]] = Field(default_factory=list)


class AssetRuns(WireModel):
    env: Environment
    asset_id: str
    items: list[AssetRun]
    next_cursor: str | None


class CheckDefinition(WireModel):
    name: str
    description: str | None = None


class CheckMetadata(WireModel):
    label: str
    value: str | int | float | bool | dict[str, Any] | None


class CheckExecution(WireModel):
    status: str
    run_id: str
    timestamp: AwareDatetime
    check_name: str
    passed: bool | None
    severity: str | None
    metadata: list[CheckMetadata]


class CheckHistoryEvidence(WireModel):
    status: Literal["complete", "partial"]
    unverifiable_checks: list[str]


class AssetChecks(WireModel):
    env: Environment
    asset_id: str
    definitions: list[CheckDefinition]
    executions: list[CheckExecution]
    history: CheckHistoryEvidence


class IcebergSnapshot(WireModel):
    snapshot_id: int
    timestamp_ms: int
    operation: str | None
    summary: dict[str, str]
    parent_id: int | None = None
    schema_id: int | None = None
    author: str | None = None
    sequence_number: int | None = None
    manifest_list: str | None = None


class TableHistory(WireModel):
    env: Environment
    table_name: str
    nessie_ref: str
    items: list[IcebergSnapshot]
    current_snapshot_id: int | None = None
    metadata_location: str | None = None


class TableAccessPerson(WireModel):
    name: str
    roles: list[str]
    sees: Literal["everything", "part", "nothing"]


class TableAccessSurface(WireModel):
    name: str
    description: str
    applies_to: Literal["readers", "listed_users", "everyone", "nobody"]
    # Whether Observatory shows tables through it.
    in_observatory: bool = False
    # Who still sees what a policy about roles hides there, and what ends that.
    gap: str | None = None


class TableAccessEnforcer(WireModel):
    engine: str
    selected: bool
    surfaces: list[TableAccessSurface]


class TableAccessMask(WireModel):
    column: str
    # SQL for what is shown instead. Null when that is nothing at all.
    mask: str | None
    # The label that hides the column, if one does.
    label: str | None = None
    # Whether the models make no such column now. The table has it until it is built again.
    earlier: bool = False


class TableAccessLabel(WireModel):
    column: str
    label: str
    # The column that it has the label from, as schema.table.column.
    made_from: str | None


class TableAccessPolicy(WireModel):
    table: str
    catalog: str | None
    users: list[str] | None
    except_users: list[str] | None
    roles: list[str] | None
    except_roles: list[str] | None
    column_masks: list[TableAccessMask]
    row_filter: str | None


class TableAccess(WireModel):
    """Who sees which columns of a table under ``access_policies``, per engine surface."""

    env: Environment
    table_name: str
    status: Literal["not_configured", "open", "protected", "invalid", "unenforced"]
    message: str | None
    policies: list[TableAccessPolicy]
    # All that is hidden from whoever asks.
    hidden_from_you: TableAccessPolicy | None
    enforcers: list[TableAccessEnforcer]
    # Everyone with a role, for someone who may see what others may do. Null for anyone else.
    people: list[TableAccessPerson] | None = None
    # Who sees everything whatever the policies hide, and what ends that.
    still_open: list[str] = Field(default_factory=list)
    unenforced_engines: list[str]
    allow_listed_readers: list[str] = Field(default_factory=list)
    allow_listed_denied: list[str] = Field(default_factory=list)
    labels: list[TableAccessLabel] = Field(default_factory=list)
    # What is in the way of following labels into this table.
    not_followed: str | None = None


class SnapshotRollback(WireModel):
    snapshot_id: str = Field(pattern=r"^[0-9]{1,19}$")
    expected_metadata_location: str = Field(min_length=1, max_length=4096)
    nessie_ref: str = Field(min_length=1, max_length=128)
    confirmed: Literal[True]
    idempotency_key: str = Field(min_length=1, max_length=128)


class SnapshotRollbackResult(WireModel):
    env: Environment
    table_name: str
    nessie_ref: str
    rolled_back_to: str


class IcebergField(WireModel):
    field_id: int
    name: str
    type: str
    required: bool


class IcebergSchemaVersion(WireModel):
    schema_id: int
    fields: list[IcebergField]


class SchemaHistory(WireModel):
    env: Environment
    table_name: str
    nessie_ref: str
    current_schema_id: int
    items: list[IcebergSchemaVersion]


class MaterializationEstimate(WireModel):
    env: Environment
    asset_id: str
    partition_count: int
    plan_hash: str | None = None
    nessie_ref: str | None = None
    ref_hash: str | None = None
    job_name: str | None = None
    job_selection: Literal["automatic", "explicit"] | None = None
    job_snapshot_id: str | None = None
    selected_assets: list[str] = Field(default_factory=list)
    partition_keys: list[str] = Field(default_factory=list)
    estimated_rows: int | None = Field(default=None, ge=0)
    estimated_cost: float | None = Field(default=None, ge=0)
    estimated_bytes: int | None = Field(default=None, ge=0)
    estimated_duration_seconds: float | None = Field(default=None, ge=0)
    cost_status: str = "unavailable: no cost source is configured"
    workload_status: str = "unavailable: no workload source is configured"


class PreviewColumn(WireModel):
    name: str
    type: str | None = None


class AssetPreview(WireModel):
    env: Environment
    asset_id: str
    nessie_ref: str
    columns: list[PreviewColumn]
    rows: list[dict[str, Any]]
    has_more: bool
    sql: str


class PreviewAccess(WireModel):
    observed_at: AwareDatetime
    returned_row_count: int = Field(ge=0)
    has_more: bool


class AssetUsage(WireModel):
    env: Environment
    asset_id: str
    nessie_ref: str
    status: Literal["partial", "unavailable"]
    source: Literal["api_preview"] = "api_preview"
    reason: Literal["no_retained_preview_evidence"] | None = None
    items: list[PreviewAccess]
    next_cursor: str | None


class MaterializeAssetAction(WireModel):
    job_name: str | None = Field(default=None, min_length=1)
    partition_key: str | None = None
    dry_run: bool = True
    idempotency_key: str = Field(min_length=1, max_length=128)
    run_config: dict[str, Any] | None = None
    mode: Literal["latest", "backfill", "full"] | None = None
    from_time: str | None = None
    to_time: str | None = None
    write_ref: str | None = Field(default=None, min_length=1, max_length=128)
    rebuild_downstream: bool = False
    plan_hash: str | None = None
    confirmed: bool = False


class BackfillAssetAction(WireModel):
    job_name: str = Field(min_length=1)
    selection: Literal["explicit", "latest", "all"] = "explicit"
    partitions: list[str] = Field(default_factory=list, max_length=500)
    dry_run: bool = True
    idempotency_key: str = Field(min_length=1, max_length=128)
    confirmed: bool = False


class AssetActionResponse(WireModel):
    env: Environment
    asset_id: str
    nessie_ref: str
    result: dict[str, Any]


class PlannedMaterializationResult(WireModel):
    accepted: bool
    run_ids: list[str]
    runs: list[ProviderActionResult]
    job_name: str
    plan_hash: str | None
    dry_run: bool


class MaterializationResponse(WireModel):
    env: Environment
    asset_id: str
    nessie_ref: str
    result: PlannedMaterializationResult | ProviderActionResult


class BackfillDetails(WireModel):
    model_config = ConfigDict(extra="allow")
    run_ids: list[str] | None = None


class BackfillResult(ProviderActionResult):
    details: BackfillDetails | None = None


class BackfillResponse(WireModel):
    env: Environment
    asset_id: str
    nessie_ref: str
    result: BackfillResult


class LayerView(WireModel):
    group_name: str | None
    layer: Literal["bronze", "silver", "gold"] | None = None
    asset_count: int = Field(ge=0)
    materialized_asset_count: int = Field(ge=0)
    latest_materialization_at: datetime | None
    freshness_counts: FreshnessCounts | None = None


class LayerPage(WireModel):
    env: Environment
    items: list[LayerView]
    next_cursor: str | None


class FreshnessCounts(WireModel):
    fresh: int = Field(ge=0)
    stale: int = Field(ge=0)
    unknown: int = Field(ge=0)


class QualityCheckCounts(WireModel):
    passing: int = Field(ge=0)
    total: int = Field(ge=0)
    unevaluated: int = Field(ge=0)


class QualityCheckEvidence(WireModel):
    status: Literal["available", "unknown"]
    counts: QualityCheckCounts | None
    failing_assets: list[str] | None = None
    reason: str | None


class OverviewResponse(WireModel):
    env: Environment
    asset_count: int = Field(ge=0)
    materialized_asset_count: int = Field(ge=0)
    latest_materialization_at: AwareDatetime | None
    # What needs someone, by kind: load, check, late and report. None when it is not known.
    open_problems: dict[str, int] | None
    freshness_counts: FreshnessCounts
    run_status_counts: dict[str, int]
    run_history_truncated: bool
    quality_checks: QualityCheckEvidence


def _cursor(env: Environment, kind: str, offset: int) -> str:
    raw = json.dumps({"env": env, "kind": kind, "offset": offset}, separators=(",", ":")).encode()
    return base64.urlsafe_b64encode(raw).decode().rstrip("=")


def _offset(cursor: str | None, env: Environment, kind: str) -> int:
    if cursor is None:
        return 0
    try:
        raw = base64.urlsafe_b64decode(cursor + "=" * (-len(cursor) % 4))
        value = json.loads(raw)
        offset = value["offset"]
        if value["env"] != env or value["kind"] != kind or type(offset) is not int or offset < 0:
            raise ValueError
        return offset
    except (ValueError, TypeError, KeyError, json.JSONDecodeError) as exc:
        raise HTTPException(status_code=400, detail="Invalid or cross-environment cursor.") from exc


def _asset_run_cursor(env: Environment, asset_id: str, dagster_cursor: str) -> str:
    value = json.dumps(
        {"env": env, "asset_id": asset_id, "dagster_cursor": dagster_cursor},
        separators=(",", ":"),
    ).encode()
    return base64.urlsafe_b64encode(value).decode().rstrip("=")


def _decode_asset_run_cursor(cursor: str | None, env: Environment, asset_id: str) -> str | None:
    if cursor is None:
        return None
    try:
        if len(cursor) > 4096:
            raise ValueError
        value = json.loads(base64.urlsafe_b64decode(cursor + "=" * (-len(cursor) % 4)))
        dagster_cursor = value["dagster_cursor"]
        if (
            value["env"] != env
            or value["asset_id"] != asset_id
            or not isinstance(dagster_cursor, str)
            or not dagster_cursor
        ):
            raise ValueError
        return dagster_cursor
    except (ValueError, TypeError, KeyError, json.JSONDecodeError) as exc:
        raise HTTPException(status_code=400, detail="Invalid or cross-environment cursor.") from exc


def _asset_run_view(
    row: Any, asset: AssetView, repository_location: str, ref: str
) -> AssetRun | None:
    if not isinstance(row, dict) or row.get("__typename") != "Run":
        raise ValueError
    repository = row.get("repositoryOrigin")
    location = repository.get("repositoryLocationName") if isinstance(repository, dict) else None
    repository_name = repository.get("repositoryName") if isinstance(repository, dict) else None
    if not isinstance(location, str) or not isinstance(repository_name, str):
        raise ValueError
    if location != repository_location or repository_name != asset.repository_name:
        return None
    if not _run_on_ref(row, ref, required=True, wap_promoted_only=False):
        return None
    selection = row.get("assetSelection")
    if selection is None:
        if not asset.job_names or row.get("pipelineName") not in asset.job_names:
            return None
    else:
        if not isinstance(selection, list):
            raise ValueError
        if not any(_key_path(key) == asset.key for key in selection):
            return None
    status = row.get("status")
    run_id = row.get("runId")
    job_id = row.get("pipelineName")
    if (
        status
        not in {
            "NOT_STARTED",
            "MANAGED",
            "QUEUED",
            "STARTING",
            "STARTED",
            "SUCCESS",
            "FAILURE",
            "CANCELING",
            "CANCELED",
        }
        or not isinstance(run_id, str)
        or not run_id
        or not isinstance(job_id, str)
        or not job_id
    ):
        raise ValueError
    created_at = datetime.fromtimestamp(float(row["creationTime"]), UTC)
    started_at = (
        datetime.fromtimestamp(float(row["startTime"]), UTC)
        if row.get("startTime") is not None
        else None
    )
    ended_at = (
        datetime.fromtimestamp(float(row["endTime"]), UTC)
        if row.get("endTime") is not None
        else None
    )
    duration_seconds = (
        (ended_at - started_at).total_seconds()
        if started_at is not None and ended_at is not None
        else None
    )
    if duration_seconds is not None and duration_seconds < 0:
        raise ValueError
    selected_assets = [_key_path(key) for key in selection] if selection is not None else []
    return AssetRun(
        run_id=run_id,
        job_id=job_id,
        status=status,
        created_at=created_at,
        started_at=started_at,
        ended_at=ended_at,
        duration_seconds=duration_seconds,
        selected_assets=selected_assets,
    )


def _key_path(value: Any) -> list[str]:
    path = value.get("path") if isinstance(value, dict) else None
    if not isinstance(path, list) or not path or any(not isinstance(part, str) for part in path):
        raise BadGatewayError("Dagster returned an invalid asset key.")
    return path


def _repository_location(node: dict[str, Any]) -> str:
    repository = node.get("repository")
    location = repository.get("location") if isinstance(repository, dict) else None
    if not isinstance(location, dict) or not isinstance(location.get("name"), str):
        raise BadGatewayError("Dagster asset has no location identity.")
    return location["name"]


def _declared_relation(entries: Any) -> str | None:
    if not isinstance(entries, list):
        raise BadGatewayError("Dagster returned invalid asset relation metadata.")
    values = [
        entry
        for entry in entries
        if isinstance(entry, dict) and entry.get("label") in {"phlo/relation", "target_table"}
    ]
    if not values:
        return None
    if (
        len(values) > 2
        or len({value["label"] for value in values}) != len(values)
        or any(
            not isinstance(value.get("text"), str)
            or not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*\.[A-Za-z_][A-Za-z0-9_]*", value["text"])
            for value in values
        )
        or len({value["text"] for value in values}) != 1
    ):
        raise BackendUnavailableError("Asset has no valid declared physical relation.")
    return values[0]["text"]


def _declared_asset_policy(
    node: dict[str, Any],
) -> tuple[Literal["bronze", "silver", "gold"] | None, float | None]:
    """Read emitted DSL evidence, without guessing layers from model names."""
    entries = node.get("metadataEntries") or []
    layer_values = [
        entry.get("text")
        for entry in entries
        if isinstance(entry, dict) and entry.get("label") == "phlo/layer"
    ]
    if len(layer_values) > 1 or any(
        value not in {"bronze", "silver", "gold"} for value in layer_values
    ):
        raise BadGatewayError("Asset has invalid declared layer metadata.")
    layer: Literal["bronze", "silver", "gold"] | None = layer_values[0] if layer_values else None
    if layer is None:
        key = _key_path(node.get("assetKey"))
        candidates: set[Literal["bronze", "silver", "gold"]] = {
            value
            for value in ("bronze", "silver", "gold")
            if value in (node.get("groupName"), key[0])
        }
        layer = next(iter(candidates)) if len(candidates) == 1 else None
    if layer is None and any(
        isinstance(entry, dict)
        and entry.get("label") == "asset_type"
        and entry.get("text") == "ingestion"
        for entry in entries
    ):
        # Every ingestion engine (dlt, sling, airbyte, kafka...) lands raw data.
        layer = "bronze"
    slas = [entry for entry in entries if isinstance(entry, dict) and entry.get("label") == "sla"]
    if len(slas) > 1:
        raise BadGatewayError("Asset has ambiguous SLA metadata.")
    seconds = None
    if slas:
        try:
            raw = slas[0].get("jsonString")
            sla = json.loads(raw) if isinstance(raw, str) else None
            hours = sla.get("freshness_hours") if isinstance(sla, dict) else None
            if hours is not None:
                if type(hours) not in {int, float} or not math.isfinite(hours) or hours <= 0:
                    raise ValueError
                seconds = float(hours * 3600)
        except (TypeError, ValueError) as exc:
            raise BadGatewayError("Asset has invalid declared freshness SLA.") from exc
    policy = node.get("internalFreshnessPolicy")
    if (
        seconds is None
        and isinstance(policy, dict)
        and policy.get("__typename") == "TimeWindowFreshnessPolicy"
    ):
        seconds = policy.get("failWindowSeconds")
        if type(seconds) not in {int, float} or not math.isfinite(seconds) or seconds <= 0:
            raise BadGatewayError("Asset has invalid freshness policy.")
    if hours := node.get(_NAMED_LIMIT):
        # A person says when it is late now, whatever the code has.
        seconds = hours * 3600
    return layer, float(seconds) if seconds is not None else None


def _wrote_on_ref(event: Any, location: str, ref: str) -> bool:
    """Whether a successful run of this environment recorded the write."""
    run = event.get("runOrError") if isinstance(event, dict) else None
    origin = run.get("repositoryOrigin") if isinstance(run, dict) else None
    return (
        isinstance(run, dict)
        and run.get("__typename") == "Run"
        and run.get("status") == "SUCCESS"
        and isinstance(event.get("runId"), str)
        and bool(event["runId"])
        and run.get("runId") == event["runId"]
        and isinstance(origin, dict)
        and origin.get("repositoryLocationName") == location
        and _run_on_ref(run, ref)
    )


def _scoped_materialization(node: dict[str, Any], ref: str) -> dict[str, Any] | None:
    """Find the newest verified write of the whole table in the recent event window."""
    location = _repository_location(node)
    materials = node.get("assetMaterializations")
    if not isinstance(materials, list):
        raise BadGatewayError("Dagster returned invalid asset evidence.")
    if node.get("isPartitioned") is not False:
        return None
    for event in materials:
        if (
            _wrote_on_ref(event, location, ref)
            and "partition" in event
            and event["partition"] is None
        ):
            return event
    return None


def _declared_text(entries: list[Any], label: str) -> str | None:
    matches = [
        entry for entry in entries if isinstance(entry, dict) and entry.get("label") == label
    ]
    if len(matches) > 1:
        raise BadGatewayError(f"Asset has invalid {label} metadata.")
    if not matches:
        return None
    entry = matches[0]
    if entry.get("__typename") == "NullMetadataEntry" or entry.get("jsonString") == "null":
        return None
    value = entry.get("text")
    if not isinstance(value, str) or not value.strip():
        raise BadGatewayError(f"Asset has invalid {label} metadata.")
    return value


def _compute_kind(node: dict[str, Any]) -> str | None:
    kinds = node.get("kinds") or []
    if not isinstance(kinds, list) or any(not isinstance(kind, str) or not kind for kind in kinds):
        raise BadGatewayError("Asset has invalid compute kinds.")
    return node.get("computeKind") or " · ".join(sorted(kinds)) or None


def _declared_json(entries: list[Any], label: str) -> Any:
    matches = [
        entry for entry in entries if isinstance(entry, dict) and entry.get("label") == label
    ]
    if len(matches) > 1:
        raise BadGatewayError(f"Asset has invalid {label} metadata.")
    if not matches:
        return None
    entry = matches[0]
    if entry.get("__typename") == "NullMetadataEntry" or entry.get("jsonString") == "null":
        return None
    raw = entry.get("jsonString")
    if not isinstance(raw, str):
        raise BadGatewayError(f"Asset has invalid {label} metadata.")
    try:
        return json.loads(raw)
    except ValueError as exc:
        raise BadGatewayError(f"Asset has invalid {label} metadata.") from exc


def _declared_int(entries: list[Any], label: str) -> int | None:
    matches = [
        entry for entry in entries if isinstance(entry, dict) and entry.get("label") == label
    ]
    if len(matches) > 1:
        raise BadGatewayError(f"Asset has invalid {label} metadata.")
    if not matches:
        return None
    entry = matches[0]
    if entry.get("__typename") == "NullMetadataEntry":
        return None
    value = entry.get("intValue")
    if value is None:
        return None
    if type(value) is not int:
        raise BadGatewayError(f"Asset has invalid {label} metadata.")
    return value


def _string_list(value: Any) -> list[str]:
    if value is None:
        return []
    if not isinstance(value, list) or any(not isinstance(item, str) for item in value):
        raise BadGatewayError("Asset has invalid transform metadata.")
    return value


def _declared_reads(entries: list[Any]) -> dict[str, Any]:
    """The tables an asset says it reads, each with the assets that write it."""
    reads = _declared_json(entries, READS_METADATA) or {}
    if not isinstance(reads, dict):
        raise BadGatewayError("Asset has invalid table reads metadata.")
    return reads


def _source_assets(definition_entries: list[Any]) -> list[str]:
    """Return the assets that write the model's sources: named by the project, or found."""
    keys = _string_list(_declared_json(definition_entries, "transform_source_assets"))
    for writers in _declared_reads(definition_entries).values():
        keys = [*keys, *_string_list(writers)]
    return list(dict.fromkeys(keys))


def _transform_view(
    definition_entries: list[Any], materialization_entries: list[Any]
) -> AssetTransformView | None:
    """Read the transform provider's declared model facts from Dagster metadata."""
    model = _declared_text(definition_entries, "transform_model")
    if model is None:
        return None
    counts_raw = _declared_json(materialization_entries, "transform_counts")
    counts: dict[str, int] = {}
    if counts_raw is not None:
        if not isinstance(counts_raw, dict) or any(
            not isinstance(key, str) or type(value) is not int or value < 0
            for key, value in counts_raw.items()
        ):
            raise BadGatewayError("Asset has invalid transform run metadata.")
        counts = counts_raw
    status = _declared_text(materialization_entries, "transform_status")
    run_id = _declared_text(materialization_entries, "transform_run_id")
    plan_id = _declared_text(materialization_entries, "transform_plan_id")
    last_run = None
    if status or run_id:
        last_run = AssetTransformRunView(
            status=status,
            action=_declared_text(materialization_entries, "transform_action"),
            reasons=_string_list(_declared_json(materialization_entries, "transform_reasons")),
            run_id=run_id,
            plan_id=plan_id,
            duration_ms=_declared_int(materialization_entries, "transform_duration_ms"),
            counts=counts,
            previous_version=_declared_text(materialization_entries, "transform_previous_version"),
            desired_version=_declared_text(materialization_entries, "transform_desired_version"),
            sql_hash=_declared_text(materialization_entries, "transform_sql_hash"),
            query_id=_declared_text(materialization_entries, "transform_query_id"),
        )
    return AssetTransformView(
        engine=_declared_text(definition_entries, "transform_engine") or "phlo-transform",
        model=model,
        target=_declared_text(definition_entries, "transform_target"),
        materialization=_declared_text(definition_entries, "transform_materialization"),
        version=_declared_text(definition_entries, "transform_version"),
        path=_declared_text(definition_entries, "transform_path"),
        workspace=_declared_text(definition_entries, "transform_workspace"),
        tags=_string_list(_declared_json(definition_entries, "transform_tags")),
        sources=_string_list(_declared_json(definition_entries, "transform_sources")),
        source_assets=_source_assets(definition_entries),
        tests=_string_list(_declared_json(definition_entries, "transform_test_names")),
        last_run=last_run,
    )


def _exported(
    declared: list[Any], latest: dict[str, Any] | None, dependencies: list[list[str]]
) -> Exported | None:
    """What an export says about its files, or None for a table."""
    if _declared_json(declared, exported_files.OUTPUTS) is None:
        return None
    wrote = (latest.get("metadataEntries") or []) if latest is not None else None
    return exported_files.read_export(
        {
            exported_files.OUTPUTS: _declared_json(declared, exported_files.OUTPUTS),
            exported_files.DELIVER_TO: _declared_json(declared, exported_files.DELIVER_TO),
            exported_files.KEPT_IN: _declared_text(declared, exported_files.KEPT_IN),
        },
        {
            exported_files.MANIFEST: _declared_json(wrote, exported_files.MANIFEST),
            exported_files.DELIVERIES: _declared_json(wrote, exported_files.DELIVERIES),
            exported_files.HELD: _declared_text(wrote, exported_files.HELD),
        }
        if wrote is not None
        else None,
        reads={
            relation: _string_list(writers)
            for relation, writers in _declared_reads(declared).items()
        },
        dependencies=["/".join(key) for key in dependencies],
        root=project_root(),
    )


def _asset_view(node: dict[str, Any], ref: str) -> AssetView:
    materializable = node.get("isMaterializable")
    if type(materializable) is not bool:
        raise BadGatewayError("Dagster returned invalid asset materializability evidence.")
    dependencies = node.get("dependencyKeys")
    if not isinstance(dependencies, list):
        raise BadGatewayError("Dagster returned invalid asset evidence.")
    latest = _scoped_materialization(node, ref)
    try:
        observed = (
            datetime.fromtimestamp(float(latest["timestamp"]) / 1000, UTC)
            if latest is not None
            else None
        )
        run_id = latest["runId"] if latest is not None else None
    except (KeyError, TypeError, ValueError, OSError) as exc:
        raise BadGatewayError("Dagster returned invalid materialization evidence.") from exc
    key = _key_path(node.get("assetKey"))
    job_names = node.get("jobNames") or []
    if not isinstance(job_names, list) or any(not isinstance(name, str) for name in job_names):
        raise BadGatewayError("Dagster returned invalid asset job membership.")
    materializations = node.get("assetMaterializations") or []
    if not isinstance(materializations, list):
        raise BadGatewayError("Dagster returned invalid materialization history.")
    recent_writes = [
        item
        for item in _asset_write_counts(node, ref)
        if item.timestamp >= datetime.now(UTC) - timedelta(days=7)
    ]
    layer, freshness_sla = _declared_asset_policy(node)
    transform = _transform_view(
        node.get("metadataEntries") or [],
        (latest.get("metadataEntries") or []) if latest is not None else [],
    )
    reports: list[str] = []
    for entry in node.get("metadataEntries") or []:
        if entry.get("label") == "phlo/reports":
            try:
                declared = json.loads(entry.get("jsonString", entry.get("text")))
                if not isinstance(declared, list) or any(
                    not isinstance(name, str) or not name.strip() for name in declared
                ):
                    raise ValueError
                reports.extend(declared)
            except (KeyError, TypeError, ValueError) as exc:
                raise BadGatewayError("Invalid declared report metadata.") from exc
    load_modes: list[Literal["latest", "backfill", "full"]] = []
    if materializable:
        load_modes.append("latest")
        if node.get("isPartitioned") is True:
            load_modes.append("backfill")
        if tag_list_declares(node.get("tags"), FULL_REFRESH_TAG, SUPPORTED):
            load_modes.append("full")
    return AssetView(
        load_modes=load_modes,
        id="/".join(key),
        key=key,
        description=node.get("description"),
        compute_kind=_compute_kind(node),
        group_name=node.get("groupName"),
        layer=layer,
        freshness_sla_seconds=freshness_sla,
        freshness_from=(
            None if freshness_sla is None else "descriptions" if node.get(_NAMED_LIMIT) else "code"
        ),
        turned_off=bool(node.get(_TURNED_OFF)),
        is_source=not materializable,
        dependencies=[_key_path(item) for item in dependencies],
        relation=_declared_relation(node.get("metadataEntries") or []),
        last_materialization_at=observed,
        last_run_id=run_id,
        history_scoped=latest is not None,
        freshness_observed_at=observed,
        freshness_source="dagster_materialization" if observed is not None else None,
        reports=reports,
        owner=_declared_text(node.get("metadataEntries") or [], "owner"),
        domain=node.get(_DOMAIN),
        domain_said=bool(node.get(_SAID_DOMAIN)),
        source_name=_declared_text(node.get("metadataEntries") or [], "source_name"),
        schema_contract=_declared_text(node.get("metadataEntries") or [], "schema_ref"),
        materializations=recent_writes,
        materialization_history_truncated=len(materializations) >= 100,
        repository_name=node["repository"].get("name"),
        job_names=job_names,
        is_ingestion=tag_list_declares(node.get("tags"), ASSET_TYPE_TAG, INGESTION),
        check_definition_scope=node.get("_phlo_check_definition_scope", "unknown"),
        transform=transform,
        exported=_exported(
            node.get("metadataEntries") or [], latest, [_key_path(item) for item in dependencies]
        ),
    )


async def _graphql(query: str, variables: dict[str, Any] | None = None) -> dict[str, Any]:
    try:
        result = await graphql_request(resolve_dagster_url(), query, variables)
    except (httpx.HTTPError, OSError, RuntimeError) as exc:
        raise BackendUnavailableError("Dagster is unavailable.") from exc
    except ValueError as exc:
        raise BadGatewayError("Dagster returned invalid JSON.") from exc
    if not isinstance(result, dict):
        raise BadGatewayError("Dagster returned an invalid response.")
    return result


def _table_name(value: str) -> str:
    """Accept a single Iceberg namespace/table identifier, never a query fragment."""
    if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*\.[A-Za-z_][A-Za-z0-9_]*", value):
        raise HTTPException(status_code=400, detail="table_name must be namespace.table.")
    return value


def _snapshot_summary(snapshot: Any) -> dict[str, str]:
    """What a store notes about a version, with the person who made it with SQL."""
    properties = snapshot.summary.additional_properties if snapshot.summary else {}
    summary = {str(key): str(value) for key, value in properties.items()}
    # An engine with users of its own notes the user, whichever key it uses for that.
    person = next(filter(None, map(person_of, summary.values())), None)
    return {**summary, "phlo.changed_by": person} if person else summary


def _iceberg_history(table_name: str, ref: str, limit: int) -> dict[str, Any]:
    from phlo_api.table_revisions import list_snapshots, load_table

    table = load_table(table_name, ref)
    items = [
        {
            "snapshot_id": int(snapshot.snapshot_id),
            "timestamp_ms": int(snapshot.timestamp_ms),
            "operation": snapshot.summary.operation.value if snapshot.summary else None,
            "summary": _snapshot_summary(snapshot),
            "parent_id": snapshot.parent_snapshot_id,
            "schema_id": snapshot.schema_id,
            "sequence_number": snapshot.sequence_number,
            "manifest_list": snapshot.manifest_list,
            "author": snapshot.summary.additional_properties.get("author")
            if snapshot.summary
            else None,
        }
        for snapshot in list_snapshots(table, table_name, ref, limit)
    ]
    return {
        "items": items,
        "current_snapshot_id": table.metadata.current_snapshot_id,
        "metadata_location": table.metadata_location,
    }


def _iceberg_current_snapshot_id(table_name: str, ref: str) -> str | None:
    from phlo_api.table_revisions import load_table

    snapshot = load_table(table_name, ref).current_snapshot()
    snapshot_id = snapshot.snapshot_id if snapshot is not None else None
    return str(snapshot_id) if snapshot_id is not None else None


def _nonnegative_integer(value: Any) -> int | None:
    if value is None:
        return None
    if type(value) is int and value >= 0:
        return value
    if isinstance(value, str) and value.isascii() and value.isdecimal():
        return int(value)
    raise BadGatewayError("Asset has invalid row-count or size metadata.")


def _iceberg_asset_metadata(table_name: str, ref: str) -> dict[str, Any]:
    """Read current table evidence from the selected ref without scanning data files."""
    from phlo_api.table_revisions import load_table

    table = load_table(table_name, ref)
    snapshot = table.current_snapshot()
    snapshot_summary = getattr(snapshot, "summary", None)
    summary = snapshot_summary.additional_properties if snapshot_summary is not None else {}
    raw_snapshot_id = getattr(snapshot, "snapshot_id", None)
    snapshot_id = str(raw_snapshot_id) if type(raw_snapshot_id) is int else None
    freshness_observed_at = None
    freshness_reason = "no_observation" if snapshot is None else None
    if snapshot is not None:
        timestamp_ms = getattr(snapshot, "timestamp_ms", None)
        if type(timestamp_ms) is int:
            try:
                freshness_observed_at = datetime(1970, 1, 1, tzinfo=UTC) + timedelta(
                    milliseconds=timestamp_ms
                )
            except OverflowError:
                freshness_reason = "invalid_observation"
        else:
            freshness_reason = "invalid_observation"
        if snapshot_id is None:
            freshness_reason = "invalid_observation"
            freshness_observed_at = None
    row_count = None
    if (
        summary.get("total-position-deletes") == "0"
        and summary.get("total-equality-deletes") == "0"
    ):
        row_count = _nonnegative_integer(summary.get("total-records"))
    return {
        "columns": [
            {
                "name": field.name,
                "type": str(field.field_type),
                "description": field.doc,
                "nullable": not field.required,
            }
            for field in table.schema().fields
        ],
        "row_count": row_count,
        "size_bytes": _nonnegative_integer(summary.get("total-files-size")),
        "sort_order": [str(field) for field in table.sort_order().fields],
        "snapshot_id": snapshot_id,
        "freshness_observed_at": freshness_observed_at,
        "freshness_reason": freshness_reason,
    }


def _table_stats_reason(metadata: dict[str, Any]) -> str | None:
    reasons = []
    if metadata.get("row_count") is None:
        reasons.append("Exact row count is not provable from the current snapshot metadata.")
    if metadata.get("size_bytes") is None:
        reasons.append("Table size is unavailable from the current snapshot metadata.")
    return " ".join(reasons) or None


def _asset_write_counts(node: dict[str, Any], ref: str) -> list[AssetWriteCount]:
    location = _repository_location(node)
    counts = []
    for event in node.get("assetMaterializations") or []:
        if not _wrote_on_ref(event, location, ref):
            continue
        job = event["runOrError"].get("pipelineName")
        job_id = job if isinstance(job, str) and job.strip() else None
        entries = event.get("metadataEntries") or []
        metrics = {}
        for label in ("rows_inserted", "rows_deleted"):
            values = [
                entry
                for entry in entries
                if isinstance(entry, dict) and entry.get("label") == label
            ]
            if len(values) > 1:
                raise BadGatewayError("Asset has ambiguous write-count metadata.")
            entry = values[0] if values else {}
            metrics[label] = _nonnegative_integer(
                entry.get("intValue") if entry.get("intValue") is not None else entry.get("intRepr")
            )
        if any(value is not None for value in metrics.values()):
            counts.append(
                AssetWriteCount(
                    run_id=event["runId"],
                    job_id=job_id,
                    timestamp=datetime.fromtimestamp(float(event["timestamp"]) / 1000, UTC),
                    **metrics,
                )
            )
    return counts


def _iceberg_schema(table_name: str, ref: str) -> tuple[int, list[dict[str, Any]]]:
    from phlo_api.table_revisions import load_table

    table = load_table(table_name, ref)
    metadata = table.metadata
    return metadata.current_schema_id, [
        {
            "schema_id": schema.schema_id,
            "fields": [
                {
                    "field_id": field.field_id,
                    "name": field.name,
                    "type": str(field.field_type),
                    "required": field.required,
                }
                for field in schema.fields
            ],
        }
        for schema in metadata.schemas
    ]


def _response_field(result: dict[str, Any], name: str) -> dict[str, Any]:
    data = result.get("data")
    value = data.get(name) if isinstance(data, dict) else None
    if result.get("errors") or not isinstance(value, dict):
        raise BadGatewayError("Dagster returned an invalid asset response.")
    return value


def _check_definition_scope(
    selected: dict[str, Any], repositories: list[dict[str, Any]]
) -> Literal["unique", "ambiguous", "unknown"]:
    key = _key_path(selected.get("assetKey"))
    identity = (selected["repository"].get("name"), _repository_location(selected))
    if any(not isinstance(value, str) or not value for value in identity):
        return "unknown"
    for repository in repositories:
        location = repository.get("location")
        if not isinstance(location, dict) or not isinstance(repository.get("name"), str):
            return "unknown"
        origin = (repository["name"], location.get("name"))
        if not all(isinstance(value, str) and value for value in origin):
            return "unknown"
        for node in repository["assetNodes"]:
            if _key_path(node.get("assetKey")) != key:
                continue
            declared = node.get("repository")
            if (
                not isinstance(declared, dict)
                or declared.get("name") != origin[0]
                or _repository_location(node) != origin[1]
                or type(node.get("hasAssetChecks")) is not bool
            ):
                return "unknown"
            if node["hasAssetChecks"] and origin != identity:
                return "ambiguous"
    return "unique"


# One page asks for several things about a table, and each starts from every definition,
# which an orchestrator of hundreds of tables takes seconds to list.
_nodes: Kept[list[dict[str, Any]]] = Kept(fresh=5, kept=60)


# Where a definition keeps what the project's own files say about its columns.
_COLUMN_WORDS = "_phlo_column_descriptions"
_NAMED_LIMIT = "_phlo_freshness_hours"
_TURNED_OFF = "_phlo_turned_off"
_SAID_DOMAIN = "_phlo_said_domain"
# What that and the other definitions make its domain.
_DOMAIN = "_phlo_domain"


def forget_assets() -> None:
    """Read the definitions again on the next request: they have just changed."""
    _nodes.forget()


async def _asset_nodes(
    request: Request,
    env: Environment,
    *,
    allowed_query: frozenset[str] = frozenset({"env"}),
) -> list[dict[str, Any]]:
    """Read repository-bound definitions, never globally preferred duplicate keys."""
    location = _target(request, env, allowed_query=allowed_query).dagster_location
    if request.scope.get("method") != "GET":
        # What someone changes is checked against the definitions as they are.
        nodes = await _read_asset_nodes(location)
    else:
        nodes = await _nodes.get(location, lambda: _read_asset_nodes(location))
    return await asyncio.to_thread(as_people_know_them, nodes)


def as_people_know_them(nodes: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The definitions with what people say about them, and with their domains."""
    return _with_domains(with_descriptions(nodes))


def _with_domains(nodes: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The described definitions, each with the domain that it is in.

    It takes all of them, because a table is in the domain of what it is made from.
    """
    keys = ["/".join(_key_path(node.get("assetKey"))) for node in nodes]
    found = domains(
        Placed(
            key=key,
            said=node.get(_SAID_DOMAIN),
            declared=declared_domain(
                {tag["key"]: tag.get("value") for tag in node.get("tags") or []}, metadata
            ),
            folder=declared_folder(metadata),
            group=node.get("groupName"),
            inputs=tuple("/".join(_key_path(item)) for item in node.get("dependencyKeys") or []),
            tools=frozenset(
                kind.lower()
                for kind in [node.get("computeKind"), *(node.get("kinds") or [])]
                if isinstance(kind, str)
            ),
        )
        for key, node in zip(keys, nodes, strict=True)
        for metadata in [
            {entry.get("label"): entry.get("text") for entry in node.get("metadataEntries") or []}
        ]
    )
    return [{**node, _DOMAIN: found.get(key)} for key, node in zip(keys, nodes, strict=True)]


def with_descriptions(nodes: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The definitions with what the project's ``descriptions/`` say about them."""
    root = project_root()
    if not project_descriptions(root):
        return nodes
    found = []
    for node in nodes:
        said = described(
            root,
            _declared_relation(node.get("metadataEntries") or []),
            "/".join(_key_path(node.get("assetKey"))),
        )
        if said is not None:
            node = {
                **node,
                "description": said.description or node.get("description"),
                # A person says what it is now, whatever phlo had made up.
                "tags": [
                    tag
                    for tag in node.get("tags") or []
                    if not (said.description and tag.get("key") == DESCRIPTION_TAG)
                ],
                _COLUMN_WORDS: said.columns,
                _NAMED_LIMIT: said.freshness_hours,
                _TURNED_OFF: said.turned_off,
                _SAID_DOMAIN: said.domain,
            }
            if said.owner:
                node["metadataEntries"] = [
                    *(
                        entry
                        for entry in node.get("metadataEntries") or []
                        if entry.get("label") != "owner"
                    ),
                    {"__typename": "TextMetadataEntry", "label": "owner", "text": said.owner},
                ]
        found.append(node)
    return found


def domains_in(nodes: list[dict[str, Any]]) -> list[str]:
    """The domains of definitions that :func:`as_people_know_them` gave, by name."""
    return sorted({node[_DOMAIN] for node in nodes if node[_DOMAIN]}, key=str.casefold)


def turned_off_assets(nodes: list[dict[str, Any]]) -> set[str]:
    """Which of the described definitions are turned off, by their id."""
    return {"/".join(_key_path(node.get("assetKey"))) for node in nodes if node.get(_TURNED_OFF)}


async def turned_off_now(request: Request, env: Environment) -> set[str]:
    """The ids of the assets that are turned off."""
    if not any(said.turned_off for said in project_descriptions(project_root()).values()):
        return set()
    return turned_off_assets(await _asset_nodes(request, env))


def refuse_turned_off(asset_ids: Collection[str]) -> None:
    """Refuse to run what someone turned off."""
    if asset_ids:
        raise ConflictError(refusal(asset_ids), code="turned_off")


def _described_columns(node: dict[str, Any], columns: list[AssetColumn]) -> list[AssetColumn]:
    words = node.get(_COLUMN_WORDS)
    if not words:
        return columns
    return [
        column.model_copy(
            update={"description": words.get(column.name.lower(), column.description)}
        )
        for column in columns
    ]


def _with_declared_words(
    columns: list[AssetColumn], declared: list[AssetColumn]
) -> list[AssetColumn]:
    """``columns`` as the table has them, with the descriptions that only its definition has."""
    words = {column.name.lower(): column.description for column in declared if column.description}
    return [
        column
        if column.description
        else column.model_copy(
            update={"description": words.get(column.name.lower(), column.description)}
        )
        for column in columns
    ]


async def declared_tables(location: str) -> list[DeclaredTable]:
    """The tables that the project's models and loads write."""
    tables = []
    for node in await _read_asset_nodes(location):
        entries = node.get("metadataEntries") or []
        relation = _declared_relation(entries)
        if relation is None:
            continue
        checks = next(
            (
                read_table_checks(entry.get("text") or entry.get("jsonString"))
                for entry in entries
                if entry.get("label") == TABLE_CHECKS_METADATA
            ),
            [],
        )
        tables.append(
            DeclaredTable(
                relation=relation,
                written_by="/".join(_key_path(node.get("assetKey"))),
                needs_approval=requires_approval(
                    {tag.get("key"): tag.get("value") for tag in node.get("tags") or []}
                ),
                checks=checks,
            )
        )
    return tables


async def _read_asset_nodes(location: str) -> list[dict[str, Any]]:
    model = active_read_model()
    if model is not None:
        nodes, locations = await read_model_asset_nodes(model)
        if location not in locations:
            raise BackendUnavailableError("The selected code location is unavailable.")
        keys = [tuple(_key_path(node.get("assetKey"))) for node in nodes]
        if len(keys) != len(set(keys)):
            raise BackendUnavailableError("Asset keys are ambiguous within the orchestrator.")
        return nodes
    result = await _graphql(ASSET_QUERY)
    data = result.get("data") if isinstance(result, dict) else None
    repositories = data.get("repositoriesOrError") if isinstance(data, dict) else None
    repositories_nodes = (
        repositories.get("nodes")
        if isinstance(repositories, dict)
        and repositories.get("__typename") == "RepositoryConnection"
        else None
    )
    if result.get("errors") or not isinstance(repositories_nodes, list):
        raise BadGatewayError("Dagster returned an invalid asset inventory.")
    if not any(
        isinstance(repository, dict)
        and isinstance(repository.get("location"), dict)
        and repository["location"].get("name") == location
        for repository in repositories_nodes
    ):
        raise BackendUnavailableError("The selected Dagster code location is unavailable.")
    raw_nodes = [
        asset
        for repository in repositories_nodes
        if isinstance(repository, dict) and isinstance(repository.get("assetNodes"), list)
        for asset in repository["assetNodes"]
    ]
    if any(
        not isinstance(repository, dict) or not isinstance(repository.get("assetNodes"), list)
        for repository in repositories_nodes
    ) or any(not isinstance(node, dict) for node in raw_nodes):
        raise BadGatewayError("Dagster returned an invalid asset inventory.")
    selected = []
    for repository in repositories_nodes:
        repository_location = repository.get("location")
        if not isinstance(repository_location, dict) or repository_location.get("name") != location:
            continue
        for node in repository["assetNodes"]:
            if _repository_location(node) != location:
                raise BadGatewayError("Dagster asset definition does not match its repository.")
            selected.append(
                {
                    **node,
                    "_phlo_check_definition_scope": _check_definition_scope(
                        node, repositories_nodes
                    ),
                }
            )
    keys = [tuple(_key_path(node.get("assetKey"))) for node in selected]
    if len(keys) != len(set(keys)):
        raise BackendUnavailableError("Asset keys are ambiguous within the selected code location.")
    return selected


async def _assets(
    request: Request,
    env: Environment,
    *,
    allowed_query: frozenset[str] = frozenset({"env"}),
) -> list[AssetView]:
    target = _target(request, env, allowed_query=allowed_query)
    nodes = await _asset_nodes(request, env, allowed_query=allowed_query)
    return sorted(
        (_asset_view(node, target.nessie_ref) for node in nodes), key=lambda asset: asset.id
    )


def _page(
    env: Environment, kind: str, items: list[AssetView], limit: int, cursor: str | None
) -> AssetPage:
    offset = _offset(cursor, env, kind)
    selected = items[offset : offset + limit]
    next_cursor = _cursor(env, kind, offset + limit) if offset + limit < len(items) else None
    return AssetPage(env=env, items=selected, next_cursor=next_cursor)


_ASSET_PAGE_STATS_TIMEOUT_SECONDS = 5


async def _asset_page_with_table_stats(page: AssetPage, ref: str) -> AssetPage:
    """Enrich only the returned page using the selected Nessie ref."""
    semaphore = asyncio.Semaphore(8)

    async def enrich(asset: AssetView) -> AssetView:
        if asset.relation is None:
            return asset.model_copy(
                update={
                    "table_metadata_error": None
                    if asset.exported
                    else "No declared table relation is available.",
                    "freshness_reason": "no_observation"
                    if asset.freshness_source is None
                    else asset.freshness_reason,
                }
            )
        try:
            async with semaphore:
                metadata = await asyncio.wait_for(
                    asyncio.to_thread(_iceberg_asset_metadata, _table_name(asset.relation), ref),
                    timeout=5,
                )
        except Exception:
            return asset.model_copy(
                update={
                    "table_metadata_error": "Ref-scoped table statistics are unavailable. Check the catalogue connection.",
                    "freshness_reason": "catalog_unavailable"
                    if asset.freshness_source is None
                    else asset.freshness_reason,
                }
            )
        observed = metadata.get("freshness_observed_at")
        use_snapshot = asset.freshness_source is None
        return asset.model_copy(
            update={
                "row_count": metadata.get("row_count"),
                "size_bytes": metadata.get("size_bytes"),
                "table_metadata_error": _table_stats_reason(metadata),
                "freshness_observed_at": observed if use_snapshot else asset.freshness_observed_at,
                "freshness_source": "iceberg_snapshot"
                if use_snapshot and observed is not None
                else asset.freshness_source,
                "freshness_reason": metadata.get("freshness_reason")
                if use_snapshot and observed is None
                else asset.freshness_reason,
            }
        )

    try:
        items = await asyncio.wait_for(
            asyncio.gather(*(enrich(item) for item in page.items)),
            timeout=_ASSET_PAGE_STATS_TIMEOUT_SECONDS,
        )
    except TimeoutError:
        items = [
            item.model_copy(
                update={
                    "row_count": None,
                    "size_bytes": None,
                    "table_metadata_error": "Ref-scoped table statistics exceeded the page read time budget.",
                    "freshness_reason": "catalog_unavailable"
                    if item.freshness_source is None
                    else item.freshness_reason,
                }
            )
            for item in page.items
        ]
    return page.model_copy(update={"items": items})


_AGGREGATE_FRESHNESS_METADATA_LIMIT = 100


async def _assets_with_freshness_evidence(
    assets: list[AssetView], env: Environment, ref: str
) -> list[AssetView]:
    """Read selected-ref snapshots within the normal first-page metadata budget."""
    selected = assets[:_AGGREGATE_FRESHNESS_METADATA_LIMIT]
    page = await _asset_page_with_table_stats(
        AssetPage(env=env, items=selected, next_cursor=None), ref
    )
    return page.items + [
        asset.model_copy(
            update={
                "freshness_reason": "catalog_unavailable"
                if asset.freshness_source is None
                else asset.freshness_reason
            }
        )
        for asset in assets[len(selected) :]
    ]


@router.get("/tables/{table_name}/snapshots", response_model=TableHistory)
async def v1_table_snapshots(
    request: Request, table_name: str, env: Environment = Query(), limit: Limit = 100
) -> TableHistory:
    """List the snapshots of a table: its state after each write."""
    target = _target(request, env, allowed_query=frozenset({"env", "limit"}))
    name = _table_name(table_name)
    try:
        raw = await asyncio.wait_for(
            asyncio.to_thread(_iceberg_history, name, target.nessie_ref, limit), timeout=5
        )
        history = TableHistory(env=env, table_name=name, nessie_ref=target.nessie_ref, **raw)
    except TimeoutError as exc:
        raise BackendUnavailableError("Iceberg history exceeded the read time budget.") from exc
    except Exception as exc:
        logger.warning("table_history_not_read", table=name, exc_info=True)
        raise BackendUnavailableError("Ref-scoped Iceberg history is unavailable.") from exc
    return history


@router.get("/tables/{table_name}/access", response_model=TableAccess)
async def v1_table_access(
    request: Request, table_name: str, env: Environment = Query()
) -> TableAccess:
    """Describe the ``access_policies`` that protect a table and where each engine applies them."""
    _target(request, env, allowed_query=frozenset({"env"}))
    name = _table_name(table_name)
    schema, table = name.split(".")

    names_others = access_of(request, env).may_see_access()

    def describe() -> dict[str, Any]:
        from phlo.application.access_policies import describe_table_access, people_and_table
        from phlo.security.policies_now import settings_now

        settings = settings_now()
        view = describe_table_access(settings, schema, table).model_dump()
        if names_others:
            people = people_and_table(settings, schema, table, env)
            view["people"] = [one.model_dump() for one in people]
        return view

    try:
        view = await asyncio.to_thread(describe)
    except (OSError, ValueError) as exc:
        raise BackendUnavailableError("The project configuration could not be read.") from exc
    return TableAccess.model_validate({"env": env, "table_name": name, **view})


@router.post("/tables/{table_name}/rollback", response_model=SnapshotRollbackResult)
async def v1_table_rollback(
    request: Request, table_name: str, payload: SnapshotRollback, env: Environment = Query()
) -> dict[str, Any]:
    """Put a table back to an earlier snapshot."""
    from phlo.capabilities import StaleTableRevision
    from phlo.compliance.signatures.step_up import project_challenge
    from phlo.exceptions import PhloConfigError

    from phlo_api.api.authentication import authenticate_request
    from phlo_api.api.operation_controls import (
        MutationDeferred,
        audit_operation,
        before_change,
        enforce_rate_limit,
        replay_or_execute_async,
        require_scope,
    )
    from phlo_api.table_revisions import table_revision_store

    target = _target(request, env)
    name = _table_name(table_name)
    if payload.nessie_ref != target.nessie_ref:
        raise HTTPException(
            status_code=409, detail="Environment reference changed; refresh history."
        )
    authentication = authenticate_request(request)
    if not authentication.authenticated or authentication.session is None:
        raise HTTPException(status_code=401, detail="Verified authentication session is required.")
    proof = project_challenge().challenge(authentication.session)
    if not proof.success:
        raise HTTPException(status_code=403, detail=f"{proof.message}.")
    auth = require_scope(request, "lakehouse:operate")
    enforce_rate_limit(auth["subject"], "snapshot_rollback")
    intent = payload.model_dump(exclude={"idempotency_key"})
    digest = hashlib.sha256(json.dumps(intent, sort_keys=True).encode()).hexdigest()
    action_target = f"{auth['subject']}:{env}:{name}@{target.nessie_ref}:rollback:{digest}"

    async def execute() -> dict[str, Any]:
        with before_change():
            store = table_revision_store()
        try:
            result = await asyncio.to_thread(
                lambda: store.rollback_table(
                    table_name=name,
                    snapshot_id=int(payload.snapshot_id),
                    ref=target.nessie_ref,
                    expected_metadata_location=payload.expected_metadata_location,
                )
            )
        # The store refuses these before it changes the table, so a later attempt may run.
        except PermissionError as exc:
            raise MutationDeferred(
                status_code=403,
                detail="Direct writes to main are protected; use a branch and signed merge.",
            ) from exc
        except StaleTableRevision as exc:
            raise MutationDeferred(
                status_code=409, detail="Table revision changed; refresh history."
            ) from exc
        except PhloConfigError as exc:
            raise MutationDeferred(status_code=422, detail=exc.message) from exc
        except (LookupError, ValueError) as exc:
            raise MutationDeferred(
                status_code=422, detail="Snapshot is not a current ancestor."
            ) from exc
        except Exception as exc:
            raise BackendUnavailableError(
                "Snapshot rollback failed; inspect history before retrying."
            ) from exc
        return {
            "env": env,
            "table_name": name,
            "nessie_ref": target.nessie_ref,
            "rolled_back_to": str(result["rolled_back_to"]),
        }

    return await replay_or_execute_async(
        idempotency_key=payload.idempotency_key,
        operation="v1_table_rollback",
        target=action_target,
        exclusion_target=f"{env}:{name}@{target.nessie_ref}",
        execute=execute,
        audit=lambda result: audit_operation(
            operation="v1_table_rollback",
            target=action_target,
            dry_run=False,
            auth=auth,
            payload=intent,
            result=result,
        ),
    )


@router.get("/tables/{table_name}/schema-history", response_model=SchemaHistory)
async def v1_table_schema_history(
    request: Request, table_name: str, env: Environment = Query(), limit: Limit = 100
) -> SchemaHistory:
    """List the earlier schemas of a table."""
    target = _target(request, env, allowed_query=frozenset({"env", "limit"}))
    name = _table_name(table_name)
    try:
        current_schema_id, raw = await asyncio.wait_for(
            asyncio.to_thread(_iceberg_schema, name, target.nessie_ref), timeout=5
        )
        items = [IcebergSchemaVersion.model_validate(item) for item in raw[-limit:]]
    except TimeoutError as exc:
        raise BackendUnavailableError(
            "Iceberg schema history exceeded the read time budget."
        ) from exc
    except Exception as exc:
        raise BackendUnavailableError("Ref-scoped Iceberg schema history is unavailable.") from exc
    return SchemaHistory(
        env=env,
        table_name=name,
        nessie_ref=target.nessie_ref,
        current_schema_id=current_schema_id,
        items=items,
    )


@router.get(
    "/assets/{asset_id:path}/materialization-estimate", response_model=MaterializationEstimate
)
async def v1_materialization_estimate(
    request: Request,
    asset_id: str,
    env: Environment = Query(),
    partition_count: Annotated[int, Query(ge=1, le=5000)] = 1,
    job_name: str | None = None,
    mode: Literal["latest", "backfill", "full"] = "latest",
    from_time: str | None = None,
    to_time: str | None = None,
    write_ref: str | None = None,
    rebuild_downstream: bool = False,
) -> MaterializationEstimate:
    """Say what a run of one asset would build, before you start it."""
    allowed = frozenset(
        {
            "env",
            "partition_count",
            "job_name",
            "mode",
            "from_time",
            "to_time",
            "write_ref",
            "rebuild_downstream",
        }
    )
    _target(request, env, allowed_query=allowed)
    asset_id = asset_id.strip("/")
    if job_name is not None or "partition_count" not in request.query_params:
        plan = await _materialization_plan(
            request,
            env,
            asset_id,
            MaterializeAssetAction(
                job_name=job_name,
                idempotency_key="estimate",
                mode=mode,
                from_time=from_time,
                to_time=to_time,
                write_ref=write_ref,
                rebuild_downstream=rebuild_downstream,
            ),
            allowed_query=allowed,
        )
        return MaterializationEstimate(
            env=env,
            asset_id=asset_id,
            partition_count=len(plan["runs"]),
            plan_hash=_plan_hash(plan),
            nessie_ref=plan["write_ref"],
            ref_hash=plan["ref_hash"],
            job_name=plan["job_name"],
            job_selection="explicit" if job_name else "automatic",
            job_snapshot_id=plan["job_snapshot_id"],
            selected_assets=plan["selected_assets"],
            partition_keys=[run["partition_key"] for run in plan["runs"] if run["partition_key"]],
            workload_status="Run count, partitions and asset selection verified with the orchestrator. No future workload or cost estimates are supported.",
        )
    assets = await _assets(request, env, allowed_query=allowed)
    if not any(asset.id == asset_id for asset in assets):
        raise NotFoundError("Asset was not found.")
    return MaterializationEstimate(
        env=env,
        asset_id=asset_id,
        partition_count=partition_count,
        workload_status="Caller-supplied run count; no launch plan has been verified and no workload source is configured.",
    )


async def _column_types(relation: str, env: str, target: EnvironmentTarget) -> dict[str, str]:
    """A table's current columns: from its own metadata, or as the query engine lists them."""
    try:
        current_id, schemas = await asyncio.wait_for(
            asyncio.to_thread(_iceberg_schema, relation, target.nessie_ref), timeout=5
        )
    except Exception:
        # Not every table format keeps metadata that can be read without its engine.
        logger.info("table_metadata_not_read", relation=relation, exc_info=True)
        if found := await engine_columns.column_types(relation, env, target):
            return found
        raise BackendUnavailableError("The table's columns could not be read.") from None
    return {
        field["name"]: field["type"]
        for schema in schemas
        if schema["schema_id"] == current_id
        for field in schema["fields"]
    }


async def _engine_preview(
    env: str, ref: str, relation: str, where: str, limit: int
) -> tuple[str, dict[str, Any]] | None:
    """Preview through the selected engine's read-only path, or ``None`` for Trino.

    Trino previews run on the dedicated read-only preview Trino; an in-process
    engine (DuckDB) or another engine with a read-only path reads the table itself,
    with that path's validation, file and catalogue limits.
    """
    from phlo.capabilities.read_only_query import (
        ReadOnlyQueryBudget,
        ReadOnlyQueryInvalid,
        ReadOnlyQueryLimitExceeded,
        ReadOnlyQueryUnavailable,
    )
    from phlo.capabilities.resolver import resolve_read_only_query

    from phlo_api.trino_read_only import TrinoReadOnlyQuery

    try:
        _, engine = resolve_read_only_query()
    except ReadOnlyQueryUnavailable:
        return None
    if isinstance(engine, TrinoReadOnlyQuery):
        return None
    target = ".".join('"' + part.replace('"', '""') + '"' for part in relation.split("."))
    sql = f"SELECT * FROM {target}{where}"
    try:
        scope = engine.scope(env, ref)
        result = await engine.run(
            engine.validate(sql, scope),
            scope=scope,
            limit=limit,
            budget=ReadOnlyQueryBudget(rows=limit, seconds=15),
        )
    except ReadOnlyQueryInvalid as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except (ReadOnlyQueryUnavailable, ReadOnlyQueryLimitExceeded) as exc:
        raise BackendUnavailableError(str(exc)) from exc
    return sql, result


@router.get("/assets/{asset_id:path}/preview", response_model=AssetPreview)
async def v1_asset_preview(
    request: Request,
    asset_id: str,
    env: Environment = Query(),
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
    filters: Annotated[str, Query(max_length=16384)] = "[]",
    find: Annotated[str, Query(max_length=200)] = "",
) -> AssetPreview:
    """Read the first rows of one asset."""
    allowed = frozenset({"env", "limit", "filters", "find"})
    target = _target(request, env, allowed_query=allowed)
    if len(request.query_params.getlist("filters")) > 1:
        raise HTTPException(status_code=422, detail="Provide one filter list.")
    try:
        predicates = preview_filters.validate_json(filters)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail="Invalid preview filters.") from exc
    asset_id = asset_id.strip("/")
    matches = [
        asset
        for asset in await _assets(request, env, allowed_query=allowed)
        if asset.id == asset_id
    ]
    if not matches:
        raise NotFoundError("Asset was not found.")
    if not matches[0].relation:
        raise BackendUnavailableError("Asset has no declared physical relation for preview.")
    access_of(request, env).require_read([matches[0].relation])
    where = ""
    find = find.strip()
    if predicates or find:
        known = await _column_types(matches[0].relation, env, target)
        try:
            where = preview_where(predicates, known, find)
        except ValueError as exc:
            raise HTTPException(
                status_code=422, detail="Invalid preview filter column or value."
            ) from exc
    engine_preview = await _engine_preview(
        env, target.nessie_ref, matches[0].relation, where, limit
    )
    if engine_preview is not None:
        sql, result = engine_preview
        columns = [PreviewColumn.model_validate(item) for item in result["columns"]]
    else:
        try:
            catalog = preview_catalog(env, target.nessie_ref)
            relation = quote_table(catalog, matches[0].relation.replace(".", "/"))
            sql = f"SELECT * FROM {relation}{where} LIMIT {limit + 1}"
            result = await execute_preview(
                sql,
                catalog=catalog,
                disconnected=request.is_disconnected,
                limit=limit,
            )
            columns = [PreviewColumn.model_validate(item) for item in result["columns"]]
        except PreviewLimitExceeded as exc:
            raise BackendUnavailableError(str(exc)) from exc
        except PreviewUnavailable as exc:
            raise BackendUnavailableError(str(exc)) from exc
        except (TypeError, ValueError, KeyError) as exc:
            raise BadGatewayError("Trino returned invalid preview data.") from exc
    try:
        preview = AssetPreview(
            env=env,
            asset_id=asset_id,
            nessie_ref=target.nessie_ref,
            columns=columns,
            rows=result["rows"],
            has_more=result["has_more"],
            sql=sql,
        )
    except (TypeError, ValueError, KeyError) as exc:
        raise BadGatewayError("Trino returned invalid preview data.") from exc
    from phlo_api.api.operation_controls import audit_operation

    principal = get_request_principal(request)
    assert principal is not None  # The v1 security manifest authenticated this request.
    try:
        await asyncio.to_thread(
            audit_operation,
            operation="v1_asset_preview",
            target=f"{env}:{asset_id}@{target.nessie_ref}",
            dry_run=False,
            auth={"subject": principal.subject, "scopes": []},
            payload={"env": env, "asset_id": asset_id, "nessie_ref": target.nessie_ref},
            result={"returned_row_count": len(preview.rows), "has_more": preview.has_more},
            seal=False,
        )
    except (OSError, ValueError, TypeError, KeyError) as exc:
        raise BackendUnavailableError("Preview access could not be recorded.") from exc
    return preview


@router.post(
    "/assets/{asset_id:path}/audits", response_model=AssetAuditProposalView, status_code=202
)
async def v1_asset_audit_proposal(
    request: Request,
    asset_id: str,
    payload: AssetAuditProposalRequest,
    env: Environment = Query(),
) -> AssetAuditProposalView:
    """Propose a new quality check as a change to review. Nothing is installed."""
    from phlo_api.api.operation_controls import (
        IdempotencyConflict,
        NothingChanged,
        audit_operation,
        enforce_rate_limit,
        idempotency_key_target,
        project_root,
        replay_or_execute_async,
        require_scope,
    )
    from phlo_api.observatory_api.run_action_contract import require_idempotency_key

    auth = require_scope(request, "project:write")
    enforce_rate_limit(auth["subject"], "create_asset_audit_proposal")
    require_idempotency_key(payload.idempotency_key)
    target = _target(request, env)
    asset_id = asset_id.strip("/")
    assets = await _assets(request, env)
    matches = [asset for asset in assets if asset.id == asset_id]
    if not matches:
        raise NotFoundError("Asset was not found.")
    detail = await v1_asset_detail(request, asset_id, env)
    columns = {column.name for column in detail.columns}
    if not columns:
        raise BackendUnavailableError("Asset schema evidence is required to propose a check.")
    unknown_columns = sorted({rule.column for rule in payload.rules} - columns)
    if unknown_columns:
        raise HTTPException(
            status_code=422,
            detail={"error": "unknown_asset_columns", "columns": unknown_columns},
        )
    require_fitting_rules(payload.rules, {column.name: column.type for column in detail.columns})
    try:
        file_path, source = generate_check_file(
            matches[0].key,
            payload.check_name,
            payload.rules,
            failure_policy=payload.failure_policy,
            table_relation=detail.relation,
            domain=detail.domain,
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc

    previous_source = None
    if payload.previous_source_digest is not None:
        root = project_root().resolve()
        path = (root / file_path).resolve()
        if not path.is_relative_to(root):
            raise HTTPException(422, "The existing contract path leaves the project.")
        try:
            previous_source = path.read_text(encoding="utf-8")
        except (OSError, UnicodeError) as exc:
            raise HTTPException(409, "The existing contract source is unavailable.") from exc
        if hashlib.sha256(previous_source.encode()).hexdigest() != payload.previous_source_digest:
            raise HTTPException(409, "The existing contract source changed; reload and retry.")

    schema_digest = audit_schema_digest([(column.name, column.type) for column in detail.columns])
    source_digest = hashlib.sha256(source.encode("utf-8")).hexdigest()
    action_target = (
        f"{env}:{asset_id}@{target.nessie_ref}:audit-proposal:{source_digest}:{schema_digest}"
    )
    if payload.previous_source_digest is not None:
        action_target += f":replaces:{payload.previous_source_digest}"
    settings = get_deployment_settings()
    idempotency_store_ready = settings.actions_single_replica and settings.actions_single_process
    if not idempotency_store_ready:
        raise BackendUnavailableError(
            "Audit proposal creation requires the verified single-replica idempotency store."
        )
    bound_target = idempotency_key_target(payload.idempotency_key, "v1_create_asset_audit_proposal")
    if bound_target is not None and bound_target != action_target:
        raise IdempotencyConflict({"error": "idempotency_key_conflict"})

    async def execute() -> dict[str, Any]:
        try:
            proposal = create_audit_proposal(
                project_root=project_root(),
                env=env,
                asset_id=asset_id,
                nessie_ref=target.nessie_ref,
                check_name=payload.check_name,
                file_path=file_path,
                source=source,
                rules=payload.rules,
                failure_policy=payload.failure_policy,
                schema_digest=schema_digest,
                table_relation=detail.relation,
                domain=detail.domain,
                previous_source=previous_source,
            )
        except (OSError, RuntimeError, TypeError, ValueError) as exc:
            # The proposal is stored by its own content, so storing it again is safe.
            raise NothingChanged(
                BackendUnavailableError("Audit proposal storage is unavailable.")
            ) from exc
        return proposal.model_dump(mode="json")

    outcome = await replay_or_execute_async(
        idempotency_key=payload.idempotency_key,
        operation="v1_create_asset_audit_proposal",
        target=action_target,
        execute=execute,
        audit=lambda outcome: audit_operation(
            operation="v1_create_asset_audit_proposal",
            target=action_target,
            dry_run=True,
            auth=auth,
            payload={
                "check_name": payload.check_name,
                "rules": [rule.model_dump(mode="json") for rule in payload.rules],
                "failure_policy": payload.failure_policy,
                "schema_digest": schema_digest,
            },
            result={
                "proposal_id": outcome.get("proposal_id"),
                "status": outcome.get("status"),
                "file_path": outcome.get("file_path"),
                "source_digest": outcome.get("source_digest"),
            },
        ),
    )
    try:
        return _proposal_view(AssetAuditProposal.model_validate_json(json.dumps(outcome)))
    except (TypeError, ValueError) as exc:
        raise BackendUnavailableError("Persisted audit proposal is invalid.") from exc


@router.get("/assets/{asset_id:path}/audits/{proposal_id}", response_model=AssetAuditProposalView)
async def v1_asset_audit_proposal_detail(
    request: Request,
    asset_id: str,
    proposal_id: str,
    env: Environment = Query(),
) -> AssetAuditProposalView:
    """Read a proposed quality check."""
    from phlo_api.api.operation_controls import project_root, require_scope

    require_scope(request, "project:write")
    target = _target(request, env)
    try:
        proposal = get_audit_proposal(project_root(), proposal_id)
    except (OSError, RuntimeError, TypeError, ValueError) as exc:
        raise BackendUnavailableError("Audit proposal storage is unavailable.") from exc
    if (
        proposal is None
        or proposal.env != env
        or proposal.asset_id != asset_id.strip("/")
        or proposal.nessie_ref != target.nessie_ref
    ):
        raise NotFoundError("Audit proposal was not found.")
    return _proposal_view(proposal)


def _proposal_view(proposal: AssetAuditProposal) -> AssetAuditProposalView:
    """With the ways to get it into the project: at once, by a pull request, or neither."""
    from phlo_api.api.operation_controls import project_root

    try:
        project_git_review_config()
        pull_requests = True
    except GitReviewUnavailable:
        pull_requests = False
    reviewed = load_project_model(project_root()).changes.review == "required"
    return AssetAuditProposalView(
        **proposal.model_dump(),
        # A check that takes the place of another one is signed for.
        can_save=not reviewed and bool(proposal.rules) and proposal.previous_source is None,
        can_open_pull_request=pull_requests,
    )


async def _require_current_audit_schema(
    request: Request, proposal: AssetAuditProposal, env: Environment
) -> None:
    if proposal.schema_digest is None:
        raise HTTPException(status_code=409, detail={"error": "audit_proposal_needs_regeneration"})
    detail = await v1_asset_detail(request, proposal.asset_id, env)
    digest = audit_schema_digest([(column.name, column.type) for column in detail.columns])
    if digest != proposal.schema_digest or detail.relation != proposal.table_relation:
        raise HTTPException(status_code=409, detail={"error": "audit_proposal_schema_changed"})


@router.post(
    "/assets/{asset_id:path}/audits/{proposal_id}/test", response_model=AssetAuditTestResult
)
async def v1_asset_audit_proposal_test(
    request: Request,
    asset_id: str,
    proposal_id: str,
    env: Environment = Query(),
) -> AssetAuditTestResult:
    """Try a proposed quality check on at most 100 real rows."""
    from phlo_api.api.operation_controls import audit_operation, enforce_rate_limit, require_scope

    auth = require_scope(request, "project:write")
    enforce_rate_limit(auth["subject"], "test_asset_audit_proposal")
    proposal = await v1_asset_audit_proposal_detail(request, asset_id, proposal_id, env)
    await _require_current_audit_schema(request, proposal, env)
    if not proposal.rules:
        raise HTTPException(status_code=409, detail={"error": "audit_proposal_needs_regeneration"})
    await enforce_http_operation(
        request, HTTP_ROUTE_MANIFEST["v1_asset_preview"], {"env": env, "asset_id": asset_id}
    )
    preview = await v1_asset_preview(request, asset_id, env, limit=100)
    try:
        results = await asyncio.to_thread(
            evaluate_audit_rules,
            proposal.rules,
            preview.rows,
            {column.name: column.type for column in preview.columns},
        )
    except (TypeError, ValueError) as exc:
        raise UnprocessableInputError("This check does not fit what the column holds.") from exc
    except (ImportError, KeyError) as exc:
        raise BackendUnavailableError("The validated audit rule runtime is unavailable.") from exc
    result = AssetAuditTestResult(
        proposal_id=proposal.proposal_id,
        source_digest=proposal.source_digest,
        env=env,
        nessie_ref=preview.nessie_ref,
        executed_at=datetime.now(UTC),
        rows_checked=len(preview.rows),
        sampled=preview.has_more,
        passed=all(item.passed for item in results),
        results=results,
    )
    try:
        await asyncio.to_thread(
            audit_operation,
            operation="v1_test_asset_audit_proposal",
            target=f"{env}:{asset_id}@{preview.nessie_ref}",
            dry_run=True,
            auth=auth,
            payload={"proposal_id": proposal_id, "source_digest": proposal.source_digest},
            result=result.model_dump(mode="json"),
        )
    except (OSError, TypeError, ValueError, KeyError) as exc:
        raise BackendUnavailableError("Audit execution evidence could not be recorded.") from exc
    return result


async def _publish_audit_draft(
    config: GitReviewConfig,
    proposal: AssetAuditProposal,
    authorize: Callable[[], None] | None,
) -> AssetAuditDraftPullRequest:
    """Open the draft pull request, and tell a failed look apart from a failed write."""
    from phlo_api.api.operation_controls import MutationRejected, NothingChanged

    writing = False

    def before_write() -> None:
        nonlocal writing
        if authorize is not None:
            authorize()
        writing = True

    try:
        async with project_git_review_client(config) as client:
            return await publish_project_draft_pr(
                client, config, proposal, before_write=before_write
            )
    except GitReviewConflict as exc:
        # The publisher reports these conflicts before any signature or Git write.
        raise MutationRejected(
            status_code=409, detail={"error": "audit_proposal_branch_conflict"}
        ) from exc
    except (GitReviewUnavailable, httpx.HTTPError) as exc:
        error = BackendUnavailableError("Project Git review is unavailable.")
        raise (error if writing else NothingChanged(error)) from exc


@router.post(
    "/assets/{asset_id:path}/audits/{proposal_id}/pull-request",
    response_model=AssetAuditDraftPullRequest,
    status_code=202,
)
async def v1_asset_audit_proposal_pull_request(
    request: Request,
    asset_id: str,
    proposal_id: str,
    payload: AssetAuditPublishRequest,
    env: Environment = Query(),
) -> AssetAuditDraftPullRequest:
    """Open a draft pull request for a proposed quality check."""
    from phlo_api.api.operation_controls import (
        IdempotencyConflict,
        audit_operation,
        enforce_rate_limit,
        idempotency_key_target,
        project_root,
        replay_or_execute_async,
        require_scope,
    )
    from phlo_api.observatory_api.run_action_contract import require_idempotency_key

    auth = require_scope(request, "project:write")
    enforce_rate_limit(auth["subject"], "publish_asset_audit_proposal")
    require_idempotency_key(payload.idempotency_key)
    settings = get_deployment_settings()
    if not settings.actions_single_replica or not settings.actions_single_process:
        raise BackendUnavailableError(
            "Project Git publishing requires the verified single-replica idempotency store."
        )
    target = _target(request, env)
    asset_id = asset_id.strip("/")
    try:
        proposal = get_audit_proposal(project_root(), proposal_id)
    except (OSError, RuntimeError, TypeError, ValueError) as exc:
        raise BackendUnavailableError("Audit proposal storage is unavailable.") from exc
    if (
        proposal is None
        or proposal.env != env
        or proposal.asset_id != asset_id
        or proposal.nessie_ref != target.nessie_ref
    ):
        raise NotFoundError("Audit proposal was not found.")
    if (
        payload.expected_source_digest is not None
        and payload.expected_source_digest != proposal.source_digest
    ):
        raise HTTPException(status_code=409, detail={"error": "audit_proposal_source_changed"})
    await _require_current_audit_schema(request, proposal, env)
    try:
        config = project_git_review_config()
    except GitReviewUnavailable as exc:
        raise BackendUnavailableError("Project Git review is not configured.") from exc

    action_target = (
        f"{env}:{asset_id}@{target.nessie_ref}:audit-draft-pr:{proposal.source_digest}:"
        f"{config.repository}:{config.base_branch}"
    )
    if proposal.previous_source_digest is not None and (
        payload.signature_id is None or get_request_principal(request) is None
    ):
        raise HTTPException(422, "Replacement requires an authenticated principal and signature.")
    action_target += (
        f":replaces:{proposal.previous_source_digest}"
        if proposal.previous_source_digest is not None
        else ""
    )
    bound_target = idempotency_key_target(
        payload.idempotency_key,
        "v1_publish_asset_audit_proposal",
    )
    if bound_target is not None and bound_target != action_target:
        raise IdempotencyConflict({"error": "idempotency_key_conflict"})

    def authorize_write() -> None:
        from phlo_api.api import v1_admin_identity

        assert payload.signature_id is not None  # Validated before claiming idempotency.
        v1_admin_identity._consume_signature(
            v1_admin_identity._authority(),
            payload.signature_id,
            v1_admin_identity._expected_signature(
                actor=auth["subject"],
                action="asset.audit.publish",
                target_type="asset_contract",
                target_id=f"{env}:{asset_id}:{proposal.file_path}",
                target_version=f"{proposal.previous_source_digest}:{proposal.source_digest}",
            ),
            mutation_not_started=True,
        )

    async def execute() -> dict[str, Any]:
        result = await _publish_audit_draft(
            config,
            proposal,
            authorize_write if proposal.previous_source_digest is not None else None,
        )
        if proposal.previous_source_digest is not None:
            from phlo_api.api import v1_admin_identity

            principal = get_request_principal(request)
            assert principal is not None and payload.signature_id is not None
            v1_admin_identity._action_audit(
                actor=principal,
                action="asset.audit.publish",
                target_type="asset_contract",
                target_id=f"{env}:{asset_id}:{proposal.file_path}",
                signature_id=payload.signature_id,
                target_version=f"{proposal.previous_source_digest}:{proposal.source_digest}",
            )
        return result.model_dump(mode="json")

    try:
        outcome = await replay_or_execute_async(
            idempotency_key=payload.idempotency_key,
            operation="v1_publish_asset_audit_proposal",
            target=action_target,
            execute=execute,
            audit=lambda result: audit_operation(
                operation="v1_publish_asset_audit_proposal",
                target=action_target,
                dry_run=False,
                auth=auth,
                payload={"proposal_id": proposal_id, "source_digest": proposal.source_digest},
                result={
                    "status": result.get("status"),
                    "repository": result.get("repository"),
                    "pull_request_number": result.get("pull_request_number"),
                    "pull_request_url": result.get("pull_request_url"),
                },
            ),
        )
    except ValueError as exc:
        raise BackendUnavailableError(
            "Project Git review operation could not be completed."
        ) from exc
    try:
        return AssetAuditDraftPullRequest.model_validate(outcome)
    except (TypeError, ValueError) as exc:
        raise BackendUnavailableError("Stored project Git review result is invalid.") from exc


async def _action_context(
    request: Request,
    env: Environment,
    asset_id: str,
    *,
    allowed_query: frozenset[str] = frozenset({"env"}),
) -> tuple[EnvironmentTarget, str, list[str]]:
    """Where an asset runs, and in which jobs. One that is turned off is refused."""
    settings = get_deployment_settings()
    if (
        shared_operation_controls() is None
        and (not settings.actions_single_replica or not settings.actions_single_process)
    ) or not settings.actions_ref_tag_contract:
        raise BackendUnavailableError("Environment-pinned actions are not enabled.")
    target = _target(request, env, allowed_query=allowed_query)
    definitions = [
        node
        for node in await _asset_nodes(request, env, allowed_query=allowed_query)
        if node.get("assetKey", {}).get("path") == asset_id.split("/")
    ]
    if len(definitions) != 1:
        raise NotFoundError("Asset has no unique definition in this environment.")
    node = definitions[0]
    refuse_turned_off(turned_off_assets([node]))
    repository = node.get("repository")
    if not isinstance(repository, dict):
        raise NotFoundError("Asset was not found.")
    location = repository.get("location")
    repository_name = repository.get("name")
    job_names = node.get("jobNames")
    if (
        not isinstance(location, dict)
        or location.get("name") != target.dagster_location
        or not isinstance(repository_name, str)
        or not isinstance(job_names, list)
        or any(not isinstance(name, str) for name in job_names)
    ):
        raise NotFoundError("Asset was not found.")
    return target, repository_name, job_names


async def _latest_asset_partition(
    asset_id: str, repository_location: str, repository_name: str
) -> str:
    node = await _scoped_operation_node(asset_id, repository_location, repository_name)
    connection = node.get("partitionKeyConnection")
    if connection is None:
        raise BackendUnavailableError("Asset has no partition-key connection.")
    if not isinstance(connection, dict):
        raise BadGatewayError("Dagster returned invalid asset partition keys.")
    keys = connection.get("results")
    if (
        not isinstance(keys, list)
        or any(not isinstance(key, str) for key in keys)
        or not isinstance(connection.get("cursor"), str)
        or not isinstance(connection.get("hasMore"), bool)
    ):
        raise BadGatewayError("Dagster returned invalid asset partition keys.")
    if not keys:
        raise BackendUnavailableError("No latest asset partition is available.")
    if len(keys) != 1 or not keys[0].strip():
        raise BadGatewayError("Dagster returned invalid latest asset partition.")
    return keys[0]


async def _backfill_partition_set(
    job_name: str, repository_location: str, repository_name: str
) -> str:
    """The name Dagster gives the partitions of a job, once it says the job has them."""
    partition_set_name = f"{job_name}_partition_set"
    result = await _graphql(
        BACKFILL_PARTITION_SET_QUERY,
        {
            "repositorySelector": {
                "repositoryLocationName": repository_location,
                "repositoryName": repository_name,
            },
            "partitionSetName": partition_set_name,
        },
    )
    partition_set = _response_field(result, "partitionSetOrError")
    origin = partition_set.get("repositoryOrigin")
    if (
        partition_set.get("__typename") != "PartitionSet"
        or partition_set.get("pipelineName") != job_name
        or not isinstance(origin, dict)
        or origin.get("repositoryLocationName") != repository_location
        or origin.get("repositoryName") != repository_name
    ):
        raise NotFoundError("This job has no days or parts to choose from.")
    return partition_set_name


def _action_result(result: Any) -> dict[str, Any]:
    if isinstance(result, dict):
        return result
    if hasattr(result, "model_dump"):
        return result.model_dump(mode="json")
    raise BadGatewayError("Dagster returned an invalid action response.")


_OPERATION_NODE_QUERY = """query AssetOperationNode($selector: RepositorySelector!, $limit: Int!, $cursor: String) {
  repositoryOrError(repositorySelector: $selector) {
    __typename
    ... on Repository {
      name location { name }
      assetNodes {
        assetKey { path } jobNames isPartitioned hasMaterializePermission kinds opVersion
        tags { key value }
        repository { name location { name } }
        partitionDefinition { type fmt }
        partitionKeyConnection(limit: $limit, ascending: false, cursor: $cursor) { results cursor hasMore }
      }
    }
  }
}"""
_OPERATION_JOB_QUERY = """query AssetOperationJob($selector: PipelineSelector!) {
  pipelineOrError(params: $selector) {
    __typename
    ... on Pipeline { pipelineSnapshotId hasLaunchExecutionPermission }
  }
}"""
_OPERATION_PARTITION_QUERY = """query AssetOperationPartition($selector: PipelineSelector!, $partition: String!, $assets: [AssetKeyInput!]) {
  pipelineOrError(params: $selector) {
    __typename
    ... on Pipeline {
      partition(partitionName: $partition, selectedAssetKeys: $assets) {
        runConfigOrError { __typename ... on PartitionRunConfig { yaml } }
      }
    }
  }
}"""


_PARTITIONS_AT_ONCE = 10_000


async def _scoped_operation_node(
    asset_id: str,
    repository_location: str,
    repository_name: str,
    *,
    every_partition: bool = False,
) -> dict[str, Any]:
    """The action view of one asset, with its newest partition or all of them."""
    model = active_read_model()
    if model is not None:
        return await _read_model_operation_node(
            model, asset_id, repository_location, None if every_partition else 1
        )
    if not every_partition:
        return await _repository_node(asset_id, repository_location, repository_name, 1)
    node = await _repository_node(
        asset_id, repository_location, repository_name, _PARTITIONS_AT_ONCE
    )
    first = node.get("partitionKeyConnection")
    if not isinstance(first, dict):
        return node
    page = first
    while page.get("hasMore"):
        cursor = page.get("cursor")
        following = await _repository_node(
            asset_id, repository_location, repository_name, _PARTITIONS_AT_ONCE, cursor
        )
        page = following.get("partitionKeyConnection")
        if (
            not isinstance(page, dict)
            or not isinstance(page.get("results"), list)
            or page.get("cursor") == cursor
        ):
            raise BadGatewayError("Dagster returned no partition keys.")
        first["results"] = [*first["results"], *page["results"]]
    return node


async def _repository_node(
    asset_id: str,
    repository_location: str,
    repository_name: str,
    limit: int,
    cursor: str | None = None,
) -> dict[str, Any]:
    repository = _response_field(
        await _graphql(
            _OPERATION_NODE_QUERY,
            {
                "selector": {
                    "repositoryLocationName": repository_location,
                    "repositoryName": repository_name,
                },
                "limit": limit,
                "cursor": cursor,
            },
        ),
        "repositoryOrError",
    )
    if (
        repository.get("__typename") != "Repository"
        or repository.get("name") != repository_name
        or repository.get("location", {}).get("name") != repository_location
    ):
        raise NotFoundError("Asset repository was not found in this environment.")
    nodes = repository.get("assetNodes")
    if not isinstance(nodes, list):
        raise BadGatewayError("Dagster returned invalid action definitions.")
    matches = [
        node for node in nodes if node.get("assetKey", {}).get("path") == asset_id.split("/")
    ]
    if len(matches) != 1:
        raise NotFoundError("Asset has no unique definition in this repository.")
    node = matches[0]
    origin = node.get("repository", {})
    if (
        origin.get("name") != repository_name
        or origin.get("location", {}).get("name") != repository_location
    ):
        raise NotFoundError("Asset was not found in this repository.")
    return node


async def _read_model_operation_node(
    model: Any, asset_id: str, repository_location: str, limit: int | None
) -> dict[str, Any]:
    """The action view of one asset from the orchestrator's read model."""
    nodes, _ = await read_model_asset_nodes(model, limit_per_asset=0)
    matches = [
        node
        for node in nodes
        if node["assetKey"]["path"] == asset_id.split("/")
        and _repository_location(node) == repository_location
    ]
    if len(matches) != 1:
        raise NotFoundError("Asset has no unique definition in this repository.")
    node = dict(matches[0])
    if node.get("isPartitioned"):
        require_orchestrator_feature(model, FEATURE_PARTITIONS, "partitioned assets")
        keys = await orchestrator_call(model.list_partitions(tuple(node["assetKey"]["path"])))
        node["partitionKeyConnection"] = {
            "results": keys[:limit],
            "cursor": keys[:limit][-1] if keys else "",
            "hasMore": limit is not None and len(keys) > limit,
        }
    else:
        node["partitionKeyConnection"] = None
    node["opVersion"] = None
    return node


def _wap_launches_queued() -> bool:
    """Whether materializations are write-audit-publish launches (``wap.enabled``)."""
    from phlo.infrastructure import load_wap_config

    return load_wap_config().enabled


# Run tags that say who asked and what for; routing tags come from the launch.
_WAP_REQUEST_TAGS = (
    "phlo/actor",
    "phlo/materialize_mode",
    "phlo/full_refresh_asset",
    "phlo/plan",
    *BACKFILL_TAGS,
)


async def _start_queued(model: Any, queue: Any, logical_run_id: str) -> None:
    """Ask the orchestrator to start a queued launch.

    Only a refusal proves nothing will start it, so only then does it leave
    the line. On any other failure (a lost response, a timeout) the
    orchestrator may have started it, and the run it started needs the record.
    """
    try:
        await model.start_queued_launch(logical_run_id)
    except OrchestratorActionRefused:
        queue.dequeue(logical_run_id)
        raise


async def _start_wap_launches(
    model: Any, wap: bool, dry_run: bool, results: list[dict[str, Any]]
) -> None:
    """Start the WAP launches a plan queued, a few at a time (see ``_start_queued_all``)."""
    if not wap or dry_run or model is None or FEATURE_WAP_QUEUE not in model.features:
        return
    queued = [str(item["logical_run_id"]) for item in results if item.get("logical_run_id")]
    if queued:
        await _start_queued_all(model, queued)


def _withdraw_queued(logical_run_ids: list[str]) -> None:
    """Take back launches queued for a request that then failed part way.

    The caller is told nothing was launched, so none of its queued launches may
    start later and publish part of what it asked for. One the orchestrator
    already took over keeps going: its record is held or already gone.
    """
    from phlo.config.process import get_process_settings
    from phlo.orchestrators.wap.serial import WapLaunchQueue

    queue = WapLaunchQueue(Path(get_process_settings().get("PHLO_PROJECT_PATH", ".")))
    for logical_run_id in logical_run_ids:
        queued = queue.get(logical_run_id)
        if queued is not None and not queued.held:
            queue.dequeue(logical_run_id)


_START_CONCURRENCY = 16


async def _start_queued_all(model: Any, logical_run_ids: list[str]) -> None:
    """Start many queued launches, at most ``_START_CONCURRENCY`` at once."""
    import asyncio

    from phlo.config.process import get_process_settings
    from phlo.orchestrators.wap.serial import WapLaunchQueue

    queue = WapLaunchQueue(Path(get_process_settings().get("PHLO_PROJECT_PATH", ".")))
    gate = asyncio.Semaphore(_START_CONCURRENCY)

    async def start(logical_run_id: str) -> None:
        async with gate:
            await _start_queued(model, queue, logical_run_id)

    try:
        await orchestrator_call(_gather(start(logical) for logical in logical_run_ids))
    except BaseException:
        # Told it failed, so none of them may start later from the queue. A
        # run already taking one over holds its record and keeps it; one
        # started but still waiting gives its request a failed outcome.
        _withdraw_queued(logical_run_ids)
        raise


async def _gather(awaitables: Any) -> None:
    import asyncio

    results = await asyncio.gather(*awaitables, return_exceptions=True)
    for result in results:
        if isinstance(result, BaseException):
            raise result


async def _queue_wap_launch(
    model: Any, asset_id: str, request: dict[str, Any], *, start: bool = True
) -> dict[str, Any]:
    """Ask the orchestrator for a write-audit-publish launch of one planned run.

    The API cannot prepare a WAP launch itself: it neither writes WAP reports
    nor sees the catalogue routes the run will. A run it started directly would
    have no staging branch and be refused, so it queues the launch, and the
    orchestrator prepares and starts it (``phlo.orchestrators.wap.serial``),
    after any earlier run of the same assets has settled. An orchestrator
    whose read model has the ``wap_queue`` feature is told to start it now;
    others pick queued launches up on their own (Dagster's queued-launch
    sensor).
    """
    from phlo.config.process import get_process_settings
    from phlo.orchestrators.wap.serial import WapLaunchQueue, request_launch

    tags = {str(k): str(v) for k, v in (request.get("tags") or {}).items() if v}
    actor = tags.get("phlo/actor") or "observatory"
    assets = [str(key) for key in request.get("asset_selection") or [asset_id]]
    partition = request.get("partition_key")
    queue = WapLaunchQueue(Path(get_process_settings().get("PHLO_PROJECT_PATH", ".")))
    try:
        queued = request_launch(
            queue,
            assets=assets,
            requested_by=actor,
            request_id=str(request["idempotency_key"]),
            partition_key=partition,
            # The run refuses a table that builds another part than is written here.
            partitioned_keys=request.get("partitioned_assets", assets) if partition else (),
            tags={key: tags[key] for key in _WAP_REQUEST_TAGS if key in tags},
            environment=request.get("environment"),
        )
    except OSError as exc:
        raise BackendUnavailableError(
            "The write-audit-publish launch queue is not writable; nothing was launched."
        ) from exc
    if start and model is not None and FEATURE_WAP_QUEUE in model.features:
        await orchestrator_call(_start_queued(model, queue, queued.logical_run_id))
    return {
        "operation": "run_asset",
        "asset_key_path": asset_id,
        "partition_key": partition,
        "dry_run": False,
        "accepted": True,
        "run_id": None,
        "status": "QUEUED",
        "logical_run_id": queued.logical_run_id,
        "message": f"Queued as write-audit-publish run {queued.logical_run_id}. The "
        "orchestrator starts it once no earlier run of these assets is still going, and "
        "phlo publishes it after its checks pass.",
    }


async def _require_partition(model: Any, asset_id: str, partition: str) -> None:
    """Refuse a partition that the asset does not have, as far as the orchestrator lists them."""
    from phlo_api.api.operation_controls import MutationDeferred

    if FEATURE_PARTITIONS not in model.features:
        return
    try:
        keys = await model.list_partitions(tuple(asset_id.split("/")))
    except OrchestratorActionRefused:
        return
    if keys and partition not in keys:
        raise MutationDeferred(status_code=422, detail=f"{asset_id} has no partition {partition}.")


async def _read_model_launch(model: Any, asset_id: str, request: dict[str, Any]) -> dict[str, Any]:
    """Start (or validate) one materialization run through the orchestrator's read model."""
    from phlo_api.api.operation_controls import MutationDeferred

    require_orchestrator_feature(model, FEATURE_LAUNCH, "launching runs")
    if request.get("run_config"):
        raise MutationDeferred(
            status_code=422, detail="Run configuration is not supported by this orchestrator."
        )
    job_name = request.get("job_name")
    if not isinstance(job_name, str) or not job_name:
        raise MutationDeferred(status_code=422, detail="Name the job that runs this asset.")
    partition = request.get("partition_key")
    base = {
        "operation": "run_asset",
        "asset_key_path": asset_id,
        "partition_key": partition,
        "dry_run": bool(request.get("dry_run")),
    }
    if request.get("dry_run"):
        return {
            **base,
            "accepted": True,
            "run_id": None,
            "status": "DRY_RUN",
            "message": "Materialization request is valid.",
        }
    selection = request.get("asset_selection") or [asset_id]
    tags = {str(k): str(v) for k, v in (request.get("tags") or {}).items() if v is not None}
    run = await orchestrator_call(
        model.launch(
            job_name,
            assets=[tuple(item.split("/")) for item in selection],
            partition=partition,
            tags=tags,
        )
    )
    return {
        **base,
        "accepted": True,
        "run_id": run.run_id,
        "status": run.status,
        "message": f"Started {job_name}.",
    }


def _plan_hash(plan: dict[str, Any]) -> str:
    return hashlib.sha256(
        json.dumps(plan, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()


def _time_range_keys(keys: list[str], fmt: str, start: str | None, end: str | None) -> list[str]:
    """The keys in a range, out of all of them, newest first. Hourly or daily is never assumed."""
    try:
        first = datetime.fromisoformat(start or "")
        last = datetime.fromisoformat(end or "")
        if first.tzinfo is None or last.tzinfo is None or first >= last:
            raise ValueError("invalid range")
    except (ValueError, TypeError) as exc:
        raise HTTPException(
            status_code=422, detail="Choose a start and an end, with the end after the start."
        ) from exc
    try:
        times = sorted(
            [(key, datetime.strptime(key, fmt).replace(tzinfo=UTC)) for key in keys],
            key=lambda item: item[1],
        )
        boundaries = [time for _, time in times]
        if fmt == "%Y-%m-%d":
            step = timedelta(days=1)
        elif len(boundaries) > 1:
            step = min(b - a for a, b in zip(boundaries, boundaries[1:], strict=False))
        else:
            raise ValueError("partition interval unavailable")
        chosen = [key for key, timestamp in times if first <= timestamp < last]
        # Reject a truncated range and partial partition boundaries rather than silently widening it.
        if (
            not chosen
            or first not in boundaries
            or last not in [*boundaries, boundaries[-1] + step]
            or last > datetime.now(UTC)
        ):
            raise ValueError("outside available partition boundaries")
        return chosen
    except (ValueError, TypeError) as exc:
        raise HTTPException(
            status_code=422,
            detail=(
                f"This table has parts from {keys[-1]} up to and including {keys[0]}, in UTC. "
                "Start where one of them starts, and end where one of them ends."
            ),
        ) from exc


async def _materialization_nodes(
    request: Request,
    env: Environment,
    asset_id: str,
    payload: MaterializeAssetAction,
    target: EnvironmentTarget,
    repository: str,
    *,
    allowed_query: frozenset[str],
) -> tuple[list[str], list[dict[str, Any]]]:
    """Resolve bounded downstream selection and authorize every scoped definition."""
    inventory = await _assets(request, env, allowed_query=allowed_query)
    selected = {asset_id}
    if payload.rebuild_downstream:
        while True:
            added = {
                asset.id
                for asset in inventory
                if any("/".join(dep) in selected for dep in asset.dependencies)
            } - selected
            if not added:
                break
            selected.update(added)
            if len(selected) > 50:
                raise HTTPException(
                    status_code=422, detail="Downstream rebuild exceeds the 50-asset action limit."
                )
        selected -= {asset.id for asset in inventory if asset.turned_off}
    nodes: list[dict[str, Any]] = []
    for key in sorted(selected):
        if key != asset_id:
            # The root route authorization does not authorize its descendants.
            await enforce_http_operation(
                request=request,
                spec=HTTP_ROUTE_MANIFEST["v1_asset_run"],
                path_params={"asset_id": key},
            )
        node = await _scoped_operation_node(
            key,
            target.dagster_location,
            repository,
            # The days asked for can be any there are; only how many run is limited.
            every_partition=payload.mode == "backfill" and key == asset_id,
        )
        origin = node.get("repository", {})
        if (
            (payload.job_name is not None and payload.job_name not in node.get("jobNames", []))
            or origin.get("name") != repository
            or origin.get("location", {}).get("name") != target.dagster_location
        ):
            raise HTTPException(
                status_code=422,
                detail="Every selected downstream asset must belong to the same scoped job and repository.",
            )
        if node.get("hasMaterializePermission") is not True:
            raise HTTPException(
                status_code=403, detail="Dagster denies materialization of a selected asset."
            )
        nodes.append(node)
    return sorted(selected), nodes


def _materialization_partition_keys(
    root: dict[str, Any], nodes: list[dict[str, Any]], payload: MaterializeAssetAction
) -> list[str | None]:
    """Select actual partition boundaries or one unpartitioned/full-refresh run."""
    keys: list[str | None] = [None]
    if payload.mode == "full":
        # Assets declare whole-table replacement (phlo.capabilities.asset_roles);
        # the engine that built them is never checked.
        if not all(
            tag_list_declares(node.get("tags"), FULL_REFRESH_TAG, SUPPORTED) for node in nodes
        ):
            raise HTTPException(
                status_code=422,
                detail="Full refresh requires assets that declare whole-table replacement support.",
            )
    elif root.get("isPartitioned") is True:
        connection = root.get("partitionKeyConnection")
        if not isinstance(connection, dict) or not isinstance(connection.get("results"), list):
            raise BadGatewayError("Dagster returned no partition keys.")
        available = connection["results"]
        if not available or any(not isinstance(key, str) or not key for key in available):
            raise HTTPException(status_code=422, detail="No available partitions for this asset.")
        if payload.mode == "backfill":
            definition = root.get("partitionDefinition") or {}
            if definition.get("type") != "TIME_WINDOW" or not isinstance(
                definition.get("fmt"), str
            ):
                raise HTTPException(
                    status_code=422,
                    detail="Time-range backfill requires a time-window partition definition.",
                )
            keys = []
            keys.extend(
                _time_range_keys(available, definition["fmt"], payload.from_time, payload.to_time)
            )
            if len(keys) > 500:
                raise HTTPException(
                    status_code=422,
                    detail=f"That is {len(keys)} parts. phlo loads at most 500 at once.",
                )
        else:
            keys = [available[0]]
    elif payload.mode == "backfill":
        raise HTTPException(
            status_code=422, detail="Time-range backfill requires a partitioned asset."
        )
    if payload.mode != "backfill" and (
        payload.from_time is not None or payload.to_time is not None
    ):
        raise HTTPException(status_code=422, detail="Time ranges are only valid in backfill mode.")
    # A table without parts is built whole after the part it reads, whichever part that is.
    # One with other parts has none that belongs to the part asked for.
    if any(
        node.get("partitionDefinition") not in (None, root.get("partitionDefinition"))
        for node in nodes
    ):
        raise HTTPException(
            status_code=422,
            detail="A table built from this one is loaded in other parts. Update it on its own.",
        )
    return keys


async def _materialization_runs(
    selector: dict[str, str], selected: list[str], keys: list[str | None]
) -> list[dict[str, Any]]:
    """Read the owning job's partition configuration without caller overrides."""
    import yaml
    from phlo.yaml_reader import load_yaml

    runs: list[dict[str, Any]] = []
    for key in keys:
        config = {}
        if key is not None:
            result = _response_field(
                await _graphql(
                    _OPERATION_PARTITION_QUERY,
                    {
                        "selector": selector,
                        "partition": key,
                        "assets": [{"path": item.split("/")} for item in selected],
                    },
                ),
                "pipelineOrError",
            )
            value = (result.get("partition") or {}).get("runConfigOrError") or {}
            if value.get("__typename") != "PartitionRunConfig" or not isinstance(
                value.get("yaml"), str
            ):
                raise BackendUnavailableError("Dagster partition run configuration is unavailable.")
            try:
                config = load_yaml(value["yaml"]) or {}
            except yaml.YAMLError as exc:
                raise BadGatewayError(
                    "Dagster returned invalid partition run configuration."
                ) from exc
            if not isinstance(config, dict):
                raise BadGatewayError("Dagster returned invalid partition run configuration.")
        runs.append({"partition_key": key, "run_config": config})
    return runs


async def _write_target(
    name: str, env: Environment, target: EnvironmentTarget, *, full: bool
) -> tuple[str, str | None]:
    """The ref a launch writes to and its head, or a refusal."""
    from phlo.security import is_regulated

    from phlo_api.api.v1_branches import _scoped_reference
    from phlo_api.table_branches import tables_have_branches

    if not tables_have_branches():
        if name != target.nessie_ref:
            raise HTTPException(
                status_code=422,
                detail=f"This project's table store has no branches: write to {target.nessie_ref}.",
            )
        if full or is_regulated():
            raise HTTPException(
                status_code=403,
                detail="This write needs a work branch, and this project's table store has none.",
            )
        return name, None
    ref = await _scoped_reference(name, env, target, branch_only=True)
    if ref.protected and (full or is_regulated()):
        raise HTTPException(
            status_code=403,
            detail="Use an environment-scoped work branch and the signed merge for this write.",
        )
    return ref.name, ref.hash


def _automatic_job(jobs: list[str], *, best_first: bool) -> str:
    """The job to use when nobody named one."""
    implicit = jobs[:1] if best_first else [job for job in jobs if job.startswith("__ASSET_JOB")]
    if len(implicit) != 1:
        raise HTTPException(
            status_code=422,
            detail="No unique automatic asset job covers this selection. Select a named job explicitly.",
        )
    return implicit[0]


async def _materialization_plan(
    request: Request,
    env: Environment,
    asset_id: str,
    payload: MaterializeAssetAction,
    *,
    allowed_query: frozenset[str] = frozenset({"env"}),
) -> dict[str, Any]:
    target, repository, jobs = await _action_context(
        request, env, asset_id, allowed_query=allowed_query
    )
    if payload.job_name is not None and payload.job_name not in jobs:
        raise NotFoundError("Job was not found for this asset.")
    if payload.partition_key is not None or payload.run_config is not None:
        raise HTTPException(
            status_code=422,
            detail="Mode-based operations use Dagster's partition config, not caller overrides.",
        )
    write_ref, ref_hash = await _write_target(
        payload.write_ref or target.nessie_ref, env, target, full=payload.mode == "full"
    )
    selected, nodes = await _materialization_nodes(
        request, env, asset_id, payload, target, repository, allowed_query=allowed_query
    )
    root = next(node for node in nodes if node["assetKey"]["path"] == asset_id.split("/"))
    job_name = payload.job_name
    model = active_read_model()
    if job_name is None:
        # Dagster's native materialization uses a discovered implicit job, subset by asset keys;
        # an orchestrator read model lists an asset's jobs best first, so the first one
        # that runs every selected asset is the one.
        common = set(jobs).intersection(*(set(node.get("jobNames", [])) for node in nodes))
        job_name = _automatic_job(
            [name for name in root.get("jobNames", []) if name in common],
            best_first=model is not None,
        )
    selector = {
        "pipelineName": job_name,
        "repositoryName": repository,
        "repositoryLocationName": target.dagster_location,
    }
    if model is not None:
        require_orchestrator_feature(model, FEATURE_LAUNCH, "launching runs")
        # The orchestrator's job has no separate revision: the plan's selection,
        # ref and partitions bind the estimate to the launch.
        job = {
            "__typename": "Pipeline",
            "pipelineSnapshotId": job_name,
            "hasLaunchExecutionPermission": True,
        }
    else:
        job = _response_field(
            await _graphql(_OPERATION_JOB_QUERY, {"selector": selector}), "pipelineOrError"
        )
    if job.get("__typename") != "Pipeline" or not isinstance(job.get("pipelineSnapshotId"), str):
        raise BadGatewayError("Dagster returned no job revision.")
    if job.get("hasLaunchExecutionPermission") is not True:
        raise HTTPException(status_code=403, detail="Dagster denies launching this job.")
    keys = _materialization_partition_keys(root, nodes, payload)
    runs = (
        [{"partition_key": key, "run_config": {}} for key in keys]
        if model is not None
        else await _materialization_runs(selector, selected, keys)
    )
    return {
        "write_ref": write_ref,
        "ref_hash": ref_hash,
        "selected_assets": selected,
        "partitioned_assets": [
            "/".join(node["assetKey"]["path"])
            for node in nodes
            if node.get("partitionDefinition") is not None
        ],
        "job_name": job_name,
        "job_snapshot_id": job["pipelineSnapshotId"],
        "op_versions": [node.get("opVersion") for node in nodes],
        "mode": payload.mode,
        "runs": runs,
        "repository": repository,
        "location": target.dagster_location,
    }


def _require_proof_for_full_refresh(request: Request) -> None:
    from phlo.capabilities import AuthenticatedSession
    from phlo.compliance.signatures.step_up import project_challenge

    from phlo_api.api.authentication import authenticate_request

    auth = authenticate_request(request)
    if not isinstance(auth.session, AuthenticatedSession):
        raise HTTPException(status_code=403, detail="Verified authentication session is required.")
    proof = project_challenge().challenge(auth.session)
    if not proof.success:
        raise HTTPException(status_code=403, detail=f"{proof.message}.")


async def _launch_plan_runs(
    launch: Any,
    plan: dict[str, Any],
    payload: Any,
    *,
    subject: str,
    asset_id: str,
    tags: dict[str, str],
) -> list[dict[str, Any]]:
    """Launch (or, under WAP, queue) each run of a materialization plan in order."""
    results = []
    try:
        for index, run in enumerate(plan["runs"]):
            child_key = hashlib.sha256(
                f"{subject}:{payload.idempotency_key}:{index}".encode()
            ).hexdigest()
            result = await launch(
                {
                    "job_name": plan["job_name"],
                    "dry_run": payload.dry_run,
                    "partition_key": run["partition_key"],
                    "run_config": run["run_config"],
                    "asset_selection": plan["selected_assets"],
                    "partitioned_assets": plan["partitioned_assets"],
                    "repository_location_name": plan["location"],
                    "repository_name": plan["repository"],
                    "idempotency_key": child_key,
                    "tags": {
                        **tags,
                        "phlo/materialize_mode": payload.mode,
                        "phlo/full_refresh_asset": asset_id if payload.mode == "full" else "",
                        "phlo/plan": payload.plan_hash,
                        **({"phlo/ref_hash": plan["ref_hash"]} if plan["ref_hash"] else {}),
                        "phlo/job_snapshot_id": plan["job_snapshot_id"],
                    },
                },
            )
            results.append(result)
            if result.get("accepted") is not True:
                break
    except BaseException:
        # Told nothing ran: none of the plan's queued runs may start later.
        _withdraw_queued([str(i["logical_run_id"]) for i in results if i.get("logical_run_id")])
        raise
    return results


@router.post("/assets/{asset_id:path}/run", response_model=MaterializationResponse)
async def v1_asset_run(
    request: Request,
    asset_id: str,
    payload: MaterializeAssetAction,
    env: Environment = Query(),
) -> AssetActionResponse:
    """Start a run that builds one asset."""
    from phlo_api.api.operation_controls import (
        MutationDeferred,
        audit_operation,
        before_change,
        enforce_rate_limit,
        replay_or_execute_async,
        require_scope,
    )
    from phlo_api.observatory_api.orchestrator_operations import resolve_orchestrator_operations
    from phlo_api.observatory_api.run_action_contract import require_idempotency_key

    asset_id = asset_id.strip("/")
    target, repository_name, job_names = await _action_context(request, env, asset_id)
    auth = require_scope(request, "lakehouse:operate")
    if payload.mode is None and payload.job_name is None:
        automatic = _automatic_job(job_names, best_first=active_read_model() is not None)
        payload = payload.model_copy(update={"job_name": automatic})
    if payload.job_name is not None and payload.job_name not in job_names:
        raise NotFoundError("Job was not found for this asset.")
    enforce_rate_limit(auth["subject"], "run_asset")
    require_idempotency_key(payload.idempotency_key)
    model = active_read_model()
    provider = resolve_orchestrator_operations() if model is None else None

    wap = _wap_launches_queued()
    if wap and (
        payload.write_ref not in {None, target.nessie_ref} or payload.run_config is not None
    ):
        # A WAP run stages on a branch of its own and publishes to the
        # environment's ref; it takes no other ref and no caller run config.
        raise HTTPException(
            status_code=422,
            detail="write-audit-publish is on: runs write to a private copy of their own and go live "
            f"on {target.nessie_ref} after their checks pass, so choose {target.nessie_ref} "
            "as the write ref and no run config.",
        )

    async def launch(request: dict[str, Any]) -> dict[str, Any]:
        if model is not None and request.get("partition_key"):
            await _require_partition(model, asset_id, request["partition_key"])
        if wap and not request.get("dry_run"):
            # Queued now, started together once every run is in line (below).
            return await _queue_wap_launch(
                model, asset_id, {**request, "environment": env}, start=False
            )
        if model is not None:
            return await _read_model_launch(model, asset_id, request)
        assert provider is not None  # Checked before the first run starts.
        return _action_result(await provider.run_asset(asset_id, request))

    write_ref = payload.write_ref or target.nessie_ref
    if payload.mode is None and (
        payload.write_ref is not None
        or payload.rebuild_downstream
        or payload.plan_hash is not None
        or payload.from_time is not None
        or payload.to_time is not None
    ):
        raise HTTPException(
            status_code=422,
            detail="Operation controls require an explicit mode and estimated plan.",
        )
    if payload.mode is not None and not payload.dry_run and not payload.confirmed:
        raise HTTPException(status_code=422, detail="Confirm the materialization before executing.")
    if payload.mode == "full" and not payload.dry_run:
        _require_proof_for_full_refresh(request)
    principal = get_request_principal(request)
    tags = {
        "environment": env,
        "phlo/ref": write_ref,
        "phlo/actor": principal.subject if principal else auth["subject"],
    }

    async def execute() -> dict[str, Any]:
        with before_change():
            if not wap and model is None and provider is None:
                raise BackendUnavailableError("The orchestrator is unavailable.")
        if payload.mode is not None:
            with before_change():
                plan = await _materialization_plan(request, env, asset_id, payload)
                if payload.plan_hash != _plan_hash(plan):
                    # Refused before any run starts: the caller may refresh and retry.
                    raise MutationDeferred(
                        status_code=409,
                        detail="The ref, job revision, selection or partition config changed. Refresh the estimate.",
                    )
            results = await _launch_plan_runs(
                launch, plan, payload, subject=auth["subject"], asset_id=asset_id, tags=tags
            )
            await _start_wap_launches(model, wap, payload.dry_run, results)
            return {
                "accepted": len(results) == len(plan["runs"])
                and all(item.get("accepted") is True for item in results),
                "run_ids": [item["run_id"] for item in results if item.get("run_id")],
                "runs": results,
                "job_name": plan["job_name"],
                "plan_hash": payload.plan_hash,
                "dry_run": payload.dry_run,
            }
        result = await launch(
            {
                **payload.model_dump(),
                "repository_location_name": target.dagster_location,
                "repository_name": repository_name,
                "tags": tags,
            },
        )
        await _start_wap_launches(model, wap, payload.dry_run, [result])
        return result

    intent = payload.model_dump(exclude={"idempotency_key"})
    intent_digest = hashlib.sha256(
        json.dumps(intent, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()
    action_target = f"{auth['subject']}:{env}:{asset_id}@{write_ref}:materialize:{intent_digest}"
    result = await replay_or_execute_async(
        idempotency_key=payload.idempotency_key,
        operation="v1_run_asset",
        target=action_target,
        exclusion_target=f"{env}:{asset_id}@{target.nessie_ref}",
        execute=execute,
        audit=lambda value: audit_operation(
            operation="v1_run_asset",
            target=action_target,
            dry_run=payload.dry_run,
            auth=auth,
            payload=payload.model_dump(exclude={"idempotency_key", "run_config"}),
            result=value,
        ),
    )
    return AssetActionResponse(env=env, asset_id=asset_id, nessie_ref=write_ref, result=result)


@router.post("/assets/{asset_id:path}/backfill", response_model=BackfillResponse)
async def v1_asset_backfill(
    request: Request,
    asset_id: str,
    payload: BackfillAssetAction,
    env: Environment = Query(),
) -> BackfillResponse:
    """Start runs for past partitions of one asset."""
    from phlo_api.api.operation_controls import (
        audit_operation,
        before_change,
        enforce_rate_limit,
        replay_or_execute_async,
        require_scope,
    )
    from phlo_api.observatory_api.orchestrator_operations import resolve_orchestrator_operations
    from phlo_api.observatory_api.run_action_contract import require_idempotency_key

    asset_id = asset_id.strip("/")
    if not payload.dry_run and not payload.confirmed:
        raise HTTPException(status_code=422, detail="Confirm the backfill before executing.")
    target, repository_name, job_names = await _action_context(request, env, asset_id)
    auth = require_scope(request, "lakehouse:operate")
    if payload.job_name not in job_names:
        raise NotFoundError("Job was not found for this asset.")
    if payload.selection == "explicit" and (
        not payload.partitions
        or any(not key.strip() for key in payload.partitions)
        or len(set(payload.partitions)) != len(payload.partitions)
    ):
        raise HTTPException(
            status_code=422,
            detail="Explicit backfill requires unique, non-empty partition keys.",
        )
    if payload.selection != "explicit" and payload.partitions:
        raise HTTPException(
            status_code=422,
            detail="Partition keys are only accepted for explicit backfill selection.",
        )
    model = active_read_model()
    partition_set_name = None
    if model is None:
        partition_set_name = await _backfill_partition_set(
            payload.job_name, target.dagster_location, repository_name
        )
    else:
        require_orchestrator_feature(model, FEATURE_BACKFILL, "backfills")
    partition_keys = (
        [await _latest_asset_partition(asset_id, target.dagster_location, repository_name)]
        if payload.selection == "latest"
        else payload.partitions
    )
    enforce_rate_limit(auth["subject"], "backfill_asset")
    require_idempotency_key(payload.idempotency_key)
    provider = resolve_orchestrator_operations() if model is None else None
    tags = {
        "environment": env,
        "phlo/ref": target.nessie_ref,
        "phlo/job": payload.job_name,
        "phlo/actor": auth["subject"],
        "phlo/selection": payload.selection,
    }

    wap = _wap_launches_queued()

    async def execute() -> dict[str, Any]:
        if wap and not payload.dry_run:
            if payload.selection == "all":
                with before_change():
                    keys = await _all_partition_keys(model, provider, asset_id)
            else:
                keys = partition_keys
            return await _queue_wap_backfill(
                model,
                asset_id,
                keys,
                actor=auth["subject"],
                idempotency_key=payload.idempotency_key,
                environment=env,
            )
        if model is not None:
            return await _read_model_backfill(
                model,
                asset_id,
                payload.job_name,
                partition_keys,
                all_partitions=payload.selection == "all",
                dry_run=payload.dry_run,
                tags=tags,
            )
        with before_change():
            if provider is None:
                raise BackendUnavailableError("The orchestrator is unavailable.")
        result = await provider.backfill_asset(
            asset_id,
            {
                **payload.model_dump(exclude={"selection", "confirmed"}),
                "partition_set_name": partition_set_name,
                "partitions": partition_keys,
                "all_partitions": payload.selection == "all",
                "repository_location_name": target.dagster_location,
                "repository_name": repository_name,
                "tags": tags,
            },
        )
        return _action_result(result)

    intent = json.dumps(
        {
            "job_name": payload.job_name,
            "selection": payload.selection,
            "partitions": payload.partitions if payload.selection == "explicit" else [],
            "dry_run": payload.dry_run,
        },
        sort_keys=True,
        separators=(",", ":"),
    ).encode()
    intent_digest = hashlib.sha256(intent).hexdigest()
    action_target = f"{env}:{asset_id}@{target.nessie_ref}:backfill:{intent_digest}"
    result = await replay_or_execute_async(
        idempotency_key=payload.idempotency_key,
        operation="v1_backfill_asset",
        target=action_target,
        exclusion_target=f"{env}:{asset_id}@{target.nessie_ref}",
        execute=execute,
        audit=lambda value: audit_operation(
            operation="v1_backfill_asset",
            target=action_target,
            dry_run=payload.dry_run,
            auth=auth,
            payload={
                "job_name": payload.job_name,
                "selection": payload.selection,
                "partitions": partition_keys,
                "all_partitions": payload.selection == "all",
            },
            result=value,
        ),
    )
    return BackfillResponse(
        env=env,
        asset_id=asset_id,
        nessie_ref=target.nessie_ref,
        result=BackfillResult.model_validate(result),
    )


async def _all_partition_keys(model: Any, provider: Any, asset_id: str) -> list[str]:
    """Every partition key of an asset, from the orchestrator that runs it."""
    if model is not None:
        return list(await orchestrator_call(model.list_partitions(tuple(asset_id.split("/")))))
    if provider is None:
        raise BackendUnavailableError("The orchestrator is unavailable.")
    listed = await provider.list_partitions(asset_id)
    if isinstance(listed, dict):
        raise BackendUnavailableError("The orchestrator did not list this asset's partitions.")
    return [
        str(item["partition_key"] if isinstance(item, dict) else item.partition_key)
        for item in listed
    ]


async def _queue_wap_backfill(
    model: Any,
    asset_id: str,
    partitions: list[str],
    *,
    actor: str,
    idempotency_key: str,
    environment: str,
) -> dict[str, Any]:
    """A write-audit-publish backfill: one queued launch per partition, oldest first."""
    from phlo_api.api.operation_controls import before_change

    keys = sorted(dict.fromkeys(partitions))
    with before_change():
        if not keys:
            raise HTTPException(status_code=422, detail="No partitions were selected.")
        if len(keys) > 500:
            raise HTTPException(status_code=422, detail="Backfill exceeds the 500-partition limit.")
    queued: list[str] = []
    together = backfill_tags(keys)
    # Queue every partition first, in order (their place in line), then ask
    # the orchestrator to start them a few at a time, so a large backfill
    # answers in seconds rather than one round trip after another.
    try:
        for key in keys:
            result = await _queue_wap_launch(
                model,
                asset_id,
                {
                    "asset_selection": [asset_id],
                    "partition_key": key,
                    "idempotency_key": hashlib.sha256(
                        f"{actor}:{idempotency_key}:{key}".encode()
                    ).hexdigest(),
                    "tags": {"phlo/actor": actor, **together},
                    "environment": environment,
                },
                start=False,
            )
            queued.append(result["logical_run_id"])
    except BaseException:
        _withdraw_queued(queued)
        raise
    if model is not None and FEATURE_WAP_QUEUE in model.features:
        await _start_queued_all(model, queued)
    return {
        "operation": "backfill_asset",
        "asset_key_path": asset_id,
        "dry_run": False,
        "accepted": True,
        "run_id": None,
        "status": "QUEUED",
        "message": f"Queued {len(queued)} write-audit-publish runs, one per partition. The "
        "orchestrator starts each once the run before it has settled; phlo publishes each "
        "after its checks pass.",
        "details": {"partitions": keys, "partition_count": len(keys), "logical_run_ids": queued},
    }


async def _read_model_backfill(
    model: Any,
    asset_id: str,
    job_name: str,
    partitions: list[str],
    *,
    all_partitions: bool,
    dry_run: bool,
    tags: dict[str, str],
) -> dict[str, Any]:
    """One run per partition, oldest first; the orchestrator runs them one at a time."""
    from phlo_api.api.operation_controls import before_change

    with before_change():
        if all_partitions:
            partitions = await orchestrator_call(model.list_partitions(tuple(asset_id.split("/"))))
        keys = sorted(dict.fromkeys(partitions))
        if not keys:
            raise HTTPException(status_code=422, detail="No partitions were selected.")
        if len(keys) > 500:
            raise HTTPException(status_code=422, detail="Backfill exceeds the 500-partition limit.")
    base = {"operation": "backfill_asset", "asset_key_path": asset_id, "dry_run": dry_run}
    if dry_run:
        return {
            **base,
            "accepted": True,
            "status": "DRY_RUN",
            "message": "Backfill request is valid.",
            "details": {"partitions": keys, "partition_count": len(keys)},
        }
    run_ids = []
    together = backfill_tags(keys)
    for key in keys:
        run = await orchestrator_call(
            model.launch(
                job_name,
                assets=[tuple(asset_id.split("/"))],
                partition=key,
                tags={**tags, **together},
            )
        )
        run_ids.append(run.run_id)
    return {
        **base,
        "accepted": True,
        "run_id": run_ids[0],
        "status": "SUBMITTED",
        "message": f"Started {len(run_ids)} runs, one per partition.",
        "details": {"partitions": keys, "partition_count": len(keys), "run_ids": run_ids},
    }


@router.get("/transform", response_model=TransformWorkspaceView)
async def v1_transform(request: Request, env: Environment = Query()) -> TransformWorkspaceView:
    """List the SQL models, their tests and their sources."""
    target = _target(request, env)
    nodes = await _asset_nodes(request, env)
    models: list[TransformModelView] = []
    workspaces: set[str] = set()
    engines: set[str] = set()
    tests: set[str] = set()
    sources: set[str] = set()
    for node in nodes:
        view = _asset_view(node, target.nessie_ref)
        transform = view.transform
        if transform is None:
            continue
        models.append(
            TransformModelView(
                asset_id=view.id,
                key=view.key,
                model=transform.model,
                target=transform.target,
                materialization=transform.materialization,
                version=transform.version,
                path=transform.path,
                workspace=transform.workspace,
                tags=transform.tags,
                dependencies=view.dependencies,
                sources=transform.sources,
                source_assets=transform.source_assets,
                tests=transform.tests,
                last_run=transform.last_run,
            )
        )
        if transform.workspace:
            workspaces.add(transform.workspace)
        engines.add(transform.engine)
        tests.update(transform.tests)
        sources.update(transform.sources)
    if not models:
        return TransformWorkspaceView(
            env=env,
            status="unavailable",
            reason=(
                "If the project does have models, restart its services so that phlo finds them."
            ),
        )
    workspace = next(iter(workspaces)) if len(workspaces) == 1 else ", ".join(sorted(workspaces))
    engine = next(iter(engines)) if len(engines) == 1 else "mixed"
    return TransformWorkspaceView(
        env=env,
        status="available",
        engine=engine,
        workspace=workspace or None,
        model_count=len(models),
        test_count=len(tests),
        source_count=len(sources),
        models=sorted(models, key=lambda item: item.model),
    )


@router.get("/assets", response_model=AssetPage)
async def v1_assets(
    request: Request, env: Environment = Query(), limit: Limit = 100, cursor: str | None = None
) -> AssetPage:
    """List the assets: tables, files and models that phlo builds."""
    assets = await _assets(request, env, allowed_query=frozenset({"env", "limit", "cursor"}))
    return await _described_page(request, env, _page(env, "assets", assets, limit, cursor))


async def _described_page(request: Request, env: Environment, page: AssetPage) -> AssetPage:
    """Add each table's size and freshness to a page of assets."""
    target = _target(request, env, allowed_query=frozenset({"env", "limit", "cursor"}))
    page = await _asset_page_with_table_stats(page, target.nessie_ref)
    defaults = _freshness_defaults()
    now = datetime.now(UTC)
    return page.model_copy(
        update={"items": [_apply_asset_freshness(item, defaults, now) for item in page.items]}
    )


@router.get("/assets/{asset_id:path}/runs", response_model=AssetRuns)
async def v1_asset_runs(
    request: Request,
    asset_id: str,
    env: Environment = Query(),
    limit: Limit = 100,
    cursor: str | None = None,
) -> AssetRuns:
    """List the runs that built one asset, newest first."""
    asset_id = asset_id.strip("/")
    matches = [
        item
        for item in await _assets(request, env, allowed_query=frozenset({"env", "limit", "cursor"}))
        if item.id == asset_id
    ]
    if not matches:
        raise NotFoundError("Asset was not found.")
    target = _target(request, env, allowed_query=frozenset({"env", "limit", "cursor"}))
    dagster_cursor = _decode_asset_run_cursor(cursor, env, asset_id)
    model = active_read_model()
    if model is not None:
        jobs = matches[0].job_names
        page = await orchestrator_call(
            model.list_runs(
                limit=limit, cursor=dagster_cursor, job_id=jobs[0] if len(jobs) == 1 else None
            )
        )
        rows = [orchestrator_run_row(run) for run in page.runs]
        has_more = page.next_cursor is not None
        next_dagster_cursor = page.next_cursor or ""
        feed = {"__typename": "RunsFeedConnection"}
    else:
        result = await _graphql(ASSET_RUNS_QUERY, {"limit": limit, "cursor": dagster_cursor})
        feed = _response_field(result, "runsFeedOrError")
        rows = feed.get("results")
        next_dagster_cursor = feed.get("cursor")
        has_more = feed.get("hasMore")
    if (
        feed.get("__typename") != "RunsFeedConnection"
        or not isinstance(rows, list)
        or not isinstance(next_dagster_cursor, str)
        or not isinstance(has_more, bool)
        or (has_more and next_dagster_cursor == dagster_cursor)
    ):
        raise BadGatewayError("Dagster returned invalid asset run history.")
    try:
        items = [
            item
            for row in rows
            if (
                item := _asset_run_view(row, matches[0], target.dagster_location, target.nessie_ref)
            )
            is not None
        ]
    except (KeyError, TypeError, ValueError, OSError) as exc:
        raise BadGatewayError("Dagster returned invalid asset run history.") from exc
    return AssetRuns(
        env=env,
        asset_id=asset_id,
        items=items,
        next_cursor=_asset_run_cursor(env, asset_id, next_dagster_cursor) if has_more else None,
    )


@router.get("/assets/{asset_id:path}/query-usage", response_model=QueryUsagePage)
async def v1_asset_query_usage(
    request: Request,
    asset_id: str,
    env: Environment = Query(),
    limit: Limit = 100,
    cursor: str | None = None,
) -> QueryUsagePage:
    """List the Trino queries that read one table. Queries that Trino did not report are missing."""
    target = _target(request, env, allowed_query=frozenset({"env", "limit", "cursor"}))
    asset_id = asset_id.strip("/")
    assets = await _assets(request, env, allowed_query=frozenset({"env", "limit", "cursor"}))
    matches = [asset for asset in assets if asset.id == asset_id]
    if not matches:
        raise NotFoundError("Asset was not found.")
    if not matches[0].relation:
        if cursor is not None:
            raise HTTPException(status_code=400, detail="Asset relation changed; cursor is stale.")
        return QueryUsagePage(
            env=env,
            asset_id=asset_id,
            table_name=None,
            nessie_ref=target.nessie_ref,
            status="unavailable",
            reason="no_asset_relation",
            items=[],
            next_cursor=None,
        )
    relation = matches[0].relation
    await enforce_http_operation(
        request, HTTP_ROUTE_MANIFEST["v1_table_snapshots"], {"table_name": relation}
    )
    return await asyncio.to_thread(
        read_query_usage,
        env,
        target.nessie_ref,
        asset_id,
        relation.replace(".", "/"),
        limit,
        cursor,
    )


@router.get("/assets/{asset_id:path}/usage", response_model=AssetUsage)
async def v1_asset_usage(
    request: Request,
    asset_id: str,
    env: Environment = Query(),
    limit: Limit = 100,
    cursor: str | None = None,
) -> AssetUsage:
    """List the times that this API showed rows of one asset."""
    from phlo_api.api.operation_controls import read_operation_audit

    target = _target(request, env, allowed_query=frozenset({"env", "limit", "cursor"}))
    asset_id = asset_id.strip("/")
    assets = await _assets(request, env, allowed_query=frozenset({"env", "limit", "cursor"}))
    if not any(asset.id == asset_id for asset in assets):
        raise NotFoundError("Asset was not found.")
    try:
        records = await asyncio.to_thread(read_operation_audit, "v1_asset_preview")
        if any(
            record.get("surface") != "phlo-api"
            or not isinstance(record.get("payload"), dict)
            or not all(
                isinstance(record["payload"].get(field), str) and record["payload"][field]
                for field in ("env", "asset_id", "nessie_ref")
            )
            or record.get("target")
            != f"{record['payload']['env']}:{record['payload']['asset_id']}@{record['payload']['nessie_ref']}"
            for record in records
        ):
            raise ValueError("Preview access record has no resource identity.")
        items = [
            PreviewAccess.model_validate_json(
                json.dumps({"observed_at": record["timestamp"], **record["result"]})
            )
            for record in records
            if record["payload"].get("env") == env
            and record["payload"].get("asset_id") == asset_id
            and record["payload"].get("nessie_ref") == target.nessie_ref
        ]
    except (OSError, ValueError, TypeError, KeyError) as exc:
        raise BackendUnavailableError("Preview access history is unavailable.") from exc
    items.reverse()
    identity = f"usage:{asset_id}@{target.nessie_ref}"
    digest = hashlib.sha256(
        json.dumps([item.model_dump(mode="json") for item in items], separators=(",", ":")).encode()
    ).hexdigest()[:16]
    kind = f"{identity}:{digest}"
    offset = _offset(cursor, env, kind)
    if cursor is not None and offset >= len(items):
        raise HTTPException(status_code=400, detail="Invalid or stale usage cursor.")
    return AssetUsage(
        env=env,
        asset_id=asset_id,
        nessie_ref=target.nessie_ref,
        status="partial" if items else "unavailable",
        reason=None if items else "no_retained_preview_evidence",
        items=items[offset : offset + limit],
        next_cursor=_cursor(env, kind, offset + limit) if offset + limit < len(items) else None,
    )


def _check_timestamp(value: Any) -> datetime:
    try:
        timestamp = float(value)
        if timestamp > 1_000_000_000_000:
            timestamp /= 1000
        return datetime.fromtimestamp(timestamp, UTC)
    except (TypeError, ValueError, OSError) as exc:
        raise BadGatewayError("Dagster returned an invalid asset-check timestamp.") from exc


def _check_metadata_value(
    entry: dict[str, Any],
) -> str | int | float | bool | dict[str, Any] | None:
    field_by_type = {
        "TextMetadataEntry": "text",
        "IntMetadataEntry": "intValue",
        "FloatMetadataEntry": "floatValue",
        "BoolMetadataEntry": "boolValue",
        "JsonMetadataEntry": "jsonString",
    }
    typename = entry.get("__typename")
    if not isinstance(typename, str):
        return None
    field = field_by_type.get(typename)
    if field is None:
        return None
    value = entry.get(field)
    if typename == "JsonMetadataEntry" and isinstance(value, str):
        try:
            decoded = json.loads(value)
        except json.JSONDecodeError as exc:
            raise BadGatewayError("Dagster returned invalid JSON check metadata.") from exc
        if isinstance(decoded, dict):
            return decoded
        return {"value": decoded} if decoded is not None else None
    if typename == "TextMetadataEntry" and isinstance(value, str):
        return value
    if typename == "IntMetadataEntry" and type(value) is int:
        return value
    if typename == "FloatMetadataEntry" and isinstance(value, (int, float)):
        return float(value)
    if typename == "BoolMetadataEntry" and type(value) is bool:
        return value
    raise BadGatewayError("Dagster returned invalid typed asset-check metadata.")


@router.get("/assets/{asset_id:path}/checks", response_model=AssetChecks)
async def v1_asset_checks(
    request: Request, asset_id: str, env: Environment = Query(), limit: CheckLimit = 100
) -> AssetChecks:
    """List the quality checks of one asset, with their latest results."""
    target = _target(request, env, allowed_query=frozenset({"env", "limit"}))
    asset_id = asset_id.strip("/")
    key = asset_id.split("/")
    matches = [
        asset
        for asset in await _assets(request, env, allowed_query=frozenset({"env", "limit"}))
        if asset.id == asset_id
    ]
    if not matches:
        raise NotFoundError("Asset was not found.")
    definitions = await _asset_check_definitions(
        key,
        target.dagster_location,
        matches[0].repository_name,
        allow_legacy=matches[0].check_definition_scope == "unique",
    )
    executions, unverifiable_checks = await _asset_check_executions(
        key,
        [definition.name for definition in definitions],
        target.dagster_location,
        matches[0].repository_name,
        target.nessie_ref,
        limit,
    )
    return AssetChecks(
        env=env,
        asset_id=asset_id,
        definitions=definitions,
        executions=for_caller(request, env, matches[0].relation, executions),
        history=CheckHistoryEvidence(
            status="partial" if unverifiable_checks else "complete",
            unverifiable_checks=sorted(unverifiable_checks),
        ),
    )


def for_caller(
    request: Request, env: Environment, relation: str | None, executions: list[CheckExecution]
) -> list[CheckExecution]:
    """The results of checks, without values from rows that the caller could not read."""
    if not any(execution.metadata for execution in executions) or may_see_rows(
        request, env, relation
    ):
        return executions
    return [
        execution.model_copy(update={"metadata": without_values(execution.metadata)})
        for execution in executions
    ]


async def _asset_check_definitions(
    key: list[str],
    repository_location: str,
    repository_name: str | None,
    *,
    allow_legacy: bool = True,
) -> list[CheckDefinition]:
    nodes = await _asset_check_inventory(
        repository_location, repository_name, include_legacy=allow_legacy
    )
    return _check_definitions(nodes, key, allow_legacy=allow_legacy)


async def _asset_check_inventory(
    repository_location: str, repository_name: str | None, *, include_legacy: bool
) -> list[dict[str, Any]]:
    if not repository_name:
        raise BackendUnavailableError("Dagster asset-check repository identity is unavailable.")
    model = active_read_model()
    if model is not None:
        nodes, _ = await read_model_asset_nodes(model, limit_per_asset=0)
        return [node for node in nodes if _repository_location(node) == repository_location]
    result = await _graphql(
        ASSET_CHECKS_QUERY,
        {
            "repositorySelector": {
                "repositoryLocationName": repository_location,
                "repositoryName": repository_name,
            },
            "limit": _CHECK_DEFINITION_LIMIT + 1,
            "includeLegacy": include_legacy,
        },
    )
    data = result.get("data")
    repositories = data.get("repositoriesOrError") if isinstance(data, dict) else None
    nodes = (
        repositories.get("nodes")
        if isinstance(repositories, dict)
        and repositories.get("__typename") == "RepositoryConnection"
        else None
    )
    if result.get("errors") or not isinstance(nodes, list):
        raise BadGatewayError("Dagster returned invalid asset-check definitions.")
    return _check_nodes_for_location(nodes, repository_location, repository_name)


def _check_definitions(
    nodes: list[dict[str, Any]], key: list[str], *, allow_legacy: bool
) -> list[CheckDefinition]:
    scoped_nodes = [node for node in nodes if _key_path(node.get("assetKey")) == key]
    if len(scoped_nodes) != 1:
        raise BackendUnavailableError("Dagster asset-check definitions are not uniquely scoped.")
    node = scoped_nodes[0]
    export = _local_check_export(node, key)
    if export is not None:
        return export
    if not allow_legacy:
        raise BackendUnavailableError("Repository-local asset-check export is unavailable.")
    response = node.get("assetChecksOrError")
    if not isinstance(response, dict) or response.get("__typename") != "AssetChecks":
        raise BackendUnavailableError("Dagster asset-check definitions are unavailable.")
    raw_checks = response.get("checks")
    if not isinstance(raw_checks, list):
        raise BadGatewayError("Dagster returned invalid asset-check definitions.")
    if len(raw_checks) > _CHECK_DEFINITION_LIMIT:
        raise BackendUnavailableError("Asset-check definitions exceed the supported bound.")
    try:
        return [CheckDefinition.model_validate(item) for item in raw_checks]
    except (TypeError, ValueError) as exc:
        raise BadGatewayError("Dagster returned invalid asset-check definitions.") from exc


def _local_check_export(node: dict[str, Any], key: list[str]) -> list[CheckDefinition] | None:
    if "metadataEntries" not in node:
        return None
    entries = node.get("metadataEntries")
    if not isinstance(entries, list):
        raise BadGatewayError("Dagster returned invalid asset-check export metadata.")
    matches = [
        entry
        for entry in entries
        if isinstance(entry, dict) and entry.get("label") == _CHECK_INVENTORY_METADATA_KEY
    ]
    if not matches:
        return None
    if len(matches) != 1 or not isinstance(matches[0].get("jsonString"), str):
        raise BadGatewayError("Dagster returned invalid asset-check export metadata.")
    raw = matches[0]["jsonString"]
    if len(raw.encode()) > _CHECK_INVENTORY_MAX_BYTES:
        raise BackendUnavailableError("Repository-local asset-check export exceeds its bound.")
    try:
        payload = json.loads(raw)
        if (
            not isinstance(payload, dict)
            or type(payload.get("version")) is not int
            or payload["version"] != _CHECK_INVENTORY_VERSION
            or payload.get("asset_key") != key
            or type(payload.get("complete")) is not bool
            or not isinstance(payload.get("checks"), list)
            or not isinstance(payload.get("digest"), str)
        ):
            raise ValueError
        digest = payload.pop("digest")
        canonical = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode()
        if hashlib.sha256(canonical).hexdigest() != digest:
            raise ValueError
        if not payload["complete"]:
            raise BackendUnavailableError("Repository-local asset-check export is incomplete.")
        checks = payload["checks"]
        if len(checks) > _CHECK_DEFINITION_LIMIT:
            raise BackendUnavailableError("Repository-local asset-check export exceeds its bound.")
        definitions = [CheckDefinition.model_validate(item) for item in checks]
        if len({definition.name for definition in definitions}) != len(
            definitions
        ) or definitions != sorted(definitions, key=lambda item: item.name):
            raise ValueError
        return definitions
    except BackendUnavailableError:
        raise
    except (TypeError, ValueError, json.JSONDecodeError) as exc:
        raise BadGatewayError("Dagster returned invalid asset-check export metadata.") from exc


def _has_local_check_export(nodes: list[dict[str, Any]], key: list[str]) -> bool:
    scoped_nodes = [node for node in nodes if _key_path(node.get("assetKey")) == key]
    if len(scoped_nodes) != 1:
        raise BackendUnavailableError("Dagster asset-check definitions are not uniquely scoped.")
    return _local_check_export(scoped_nodes[0], key) is not None


def _check_nodes_for_location(
    repositories: list[Any], repository_location: str, repository_name: str
) -> list[dict[str, Any]]:
    scoped_nodes = []
    for repository in repositories:
        if (
            not isinstance(repository, dict)
            or not isinstance(repository.get("location"), dict)
            or not isinstance(repository["location"].get("name"), str)
            or not isinstance(repository.get("assetNodes"), list)
        ):
            raise BadGatewayError("Dagster returned invalid asset-check definitions.")
        if (
            repository["location"]["name"] != repository_location
            or repository.get("name") != repository_name
        ):
            raise BadGatewayError("Dagster asset-check inventory does not match its selector.")
        for node in repository["assetNodes"]:
            if (
                not isinstance(node, dict)
                or _repository_location(node) != repository_location
                or node["repository"].get("name") != repository_name
            ):
                raise BadGatewayError(
                    "Dagster asset-check definition does not match its repository."
                )
            scoped_nodes.append(node)
    keys = [tuple(_key_path(node.get("assetKey"))) for node in scoped_nodes]
    if len(keys) != len(set(keys)):
        raise BackendUnavailableError("Dagster asset-check definitions are not uniquely scoped.")
    return scoped_nodes


async def _asset_check_executions(
    key: list[str],
    check_names: list[str],
    repository_location: str,
    repository_name: str | None,
    ref: str,
    limit: int,
) -> tuple[list[CheckExecution], set[str]]:
    groups, _, unverifiable_checks = await _asset_check_execution_groups(
        key, check_names, repository_location, repository_name, ref, limit
    )
    executions = [
        item for name, group in groups.items() if name not in unverifiable_checks for item in group
    ]
    executions.sort(key=lambda item: (item.timestamp, item.check_name, item.run_id), reverse=True)
    return executions[:limit], unverifiable_checks


async def _asset_check_execution_groups(
    key: list[str],
    check_names: list[str],
    repository_location: str,
    repository_name: str | None,
    ref: str,
    limit: int,
) -> tuple[dict[str, list[CheckExecution]], dict[str, int], set[str]]:
    semaphore = asyncio.Semaphore(8)
    model = active_read_model()
    if model is not None:
        require_orchestrator_feature(model, FEATURE_CHECK_HISTORY, "asset check history")

    # The orchestrator lists the results of all the checks of an asset together.
    found = (
        await orchestrator_call(
            model.list_check_executions(tuple(key), limit=limit * max(4, len(check_names)))
        )
        if model is not None and check_names
        else []
    )

    async def executions_for_check(
        check_name: str,
    ) -> tuple[str, int, list[CheckExecution], bool]:
        async with semaphore:
            if model is not None:
                result: dict[str, Any] = {
                    "data": {
                        "assetCheckExecutions": [
                            orchestrator_check_execution(item)
                            for item in found
                            if item.check_name == check_name
                        ][:limit]
                    }
                }
            else:
                result = await _graphql(
                    ASSET_CHECK_EXECUTIONS_QUERY,
                    {"assetKey": {"path": key}, "checkName": check_name, "limit": limit},
                )
        data = result.get("data")
        rows = data.get("assetCheckExecutions") if isinstance(data, dict) else None
        if result.get("errors") or not isinstance(rows, list) or len(rows) > limit:
            raise BadGatewayError("Dagster returned invalid asset-check history.")
        executions, history_verified = _normalize_check_executions(
            rows, repository_location, repository_name, ref, check_name
        )
        return (
            check_name,
            len(rows),
            executions,
            history_verified,
        )

    groups = await asyncio.gather(*(executions_for_check(name) for name in check_names))
    return (
        {name: executions for name, _, executions, _ in groups},
        {name: count for name, count, _, _ in groups},
        {name for name, _, _, verified in groups if not verified},
    )


def _normalize_check_executions(
    raw_executions: list[Any],
    repository_location: str,
    repository_name: str | None,
    ref: str,
    check_name: str,
) -> tuple[list[CheckExecution], bool]:
    scoped = []
    history_verified = True
    for raw_execution in raw_executions:
        try:
            execution, verified = _normalize_check_execution(
                raw_execution, repository_location, repository_name, ref, check_name
            )
        except (BadGatewayError, TypeError, ValueError, OverflowError):
            execution, verified = None, False
        if not verified:
            history_verified = False
        if execution is not None:
            scoped.append(execution)
    return scoped, history_verified


def _normalize_check_execution(
    execution: Any,
    repository_location: str,
    repository_name: str | None,
    ref: str,
    check_name: str,
) -> tuple[CheckExecution | None, bool]:
    if not isinstance(execution, dict):
        return None, False
    run_id = execution.get("runId")
    # Runless evaluations have no verifiable repository identity.
    if not isinstance(run_id, str) or not run_id:
        return None, False
    run = execution.get("run")
    matches_target, identity_verified = _check_execution_run_scope(
        run, run_id, repository_location, repository_name, ref
    )
    if not identity_verified:
        return None, False
    if not matches_target:
        return None, True
    evaluation = execution.get("evaluation")
    evaluation = evaluation if isinstance(evaluation, dict) else None
    passed = evaluation.get("success") if evaluation is not None else None
    if passed is not None and type(passed) is not bool:
        raise BadGatewayError("Dagster returned invalid asset-check evaluation status.")
    metadata_entries = evaluation.get("metadataEntries") or [] if evaluation else []
    if evaluation is not None and not isinstance(metadata_entries, list):
        raise BadGatewayError("Dagster returned invalid asset-check metadata.")
    metadata = []
    for entry in metadata_entries:
        if not isinstance(entry, dict) or not isinstance(entry.get("label"), str):
            raise BadGatewayError("Dagster returned invalid asset-check metadata.")
        metadata.append(CheckMetadata(label=entry["label"], value=_check_metadata_value(entry)))
    if not isinstance(execution.get("status"), str):
        raise BadGatewayError("Dagster returned invalid asset-check history.")
    return CheckExecution(
        status=execution["status"],
        run_id=run_id,
        timestamp=_check_timestamp(execution.get("timestamp")),
        check_name=check_name,
        passed=passed,
        severity=evaluation.get("severity") if evaluation is not None else None,
        metadata=metadata,
    ), True


def _check_execution_run_scope(
    run: Any, run_id: str, repository_location: str, repository_name: str | None, ref: str
) -> tuple[bool, bool]:
    if not isinstance(run, dict):
        return False, False
    run_run_id = run.get("runId")
    if not isinstance(run_run_id, str) or not run_run_id or run_run_id != run_id:
        return False, False
    origin = run.get("repositoryOrigin")
    location = origin.get("repositoryLocationName") if isinstance(origin, dict) else None
    origin_repository = origin.get("repositoryName") if isinstance(origin, dict) else None
    if not isinstance(location, str) or not location:
        return False, False
    if location != repository_location:
        return False, True
    if not isinstance(origin_repository, str) or not origin_repository:
        return False, False
    if origin_repository != repository_name:
        return False, True
    tags = run.get("tags")
    ref_values = (
        [tag.get("value") for tag in tags if isinstance(tag, dict) and tag.get("key") == "phlo/ref"]
        if isinstance(tags, list)
        else []
    )
    if (
        not isinstance(tags, list)
        or len(ref_values) != 1
        or not isinstance(ref_values[0], str)
        or not ref_values[0]
    ):
        return False, False
    # Checks on an isolated WAP ref establish a released verdict only after
    # its immutable launch binding and promoted lifecycle are verified.
    return _run_on_ref(run, ref), True


async def _overview_quality_checks(
    assets: list[AssetView], repository_location: str, ref: str
) -> QualityCheckEvidence:
    if len(assets) > _OVERVIEW_CHECK_ASSET_LIMIT:
        return QualityCheckEvidence(status="unknown", counts=None, reason="asset_limit_exceeded")
    definitions_by_asset: list[tuple[list[str], str | None, list[CheckDefinition]]] = []
    inventories: dict[str | None, list[dict[str, Any]]] = {}
    ambiguous_repositories = {
        asset.repository_name for asset in assets if asset.check_definition_scope != "unique"
    }
    definition_count = 0
    for asset in assets:
        key = asset.id.split("/")
        if asset.repository_name not in inventories:
            inventories[asset.repository_name] = await _asset_check_inventory(
                repository_location,
                asset.repository_name,
                include_legacy=asset.repository_name not in ambiguous_repositories,
            )
        if asset.check_definition_scope != "unique" and not _has_local_check_export(
            inventories[asset.repository_name], key
        ):
            return QualityCheckEvidence(
                status="unknown", counts=None, reason="check_definition_scope_unverified"
            )
        definitions = _check_definitions(
            inventories[asset.repository_name],
            key,
            allow_legacy=asset.check_definition_scope == "unique",
        )
        definition_count += len(definitions)
        if definition_count > _OVERVIEW_CHECK_LIMIT:
            return QualityCheckEvidence(
                status="unknown", counts=None, reason="check_limit_exceeded"
            )
        definitions_by_asset.append((key, asset.repository_name, definitions))

    if definition_count == 0:
        return QualityCheckEvidence(status="unknown", counts=None, reason="no_checks_defined")
    passing = 0
    total = definition_count
    unevaluated = 0
    failing_assets: list[str] = []
    for key, repository_name, definitions in definitions_by_asset:
        names = [definition.name for definition in definitions]
        if not names:
            continue
        histories, raw_counts, unverifiable_checks = await _asset_check_execution_groups(
            key,
            names,
            repository_location,
            repository_name,
            ref,
            _CHECK_EXECUTION_SCAN_LIMIT,
        )
        if unverifiable_checks:
            return QualityCheckEvidence(
                status="unknown", counts=None, reason="check_history_scope_unverified"
            )
        for name in names:
            latest_evaluation = max(
                histories[name],
                key=lambda execution: execution.timestamp,
                default=None,
            )
            if (
                latest_evaluation is None
                or latest_evaluation.passed is None
                or latest_evaluation.status not in {"SUCCEEDED", "FAILED"}
            ):
                if raw_counts[name] >= _CHECK_EXECUTION_SCAN_LIMIT:
                    return QualityCheckEvidence(
                        status="unknown", counts=None, reason="check_history_limit_exceeded"
                    )
                unevaluated += 1
                continue
            if latest_evaluation.passed:
                passing += 1
            else:
                asset_id = "/".join(key)
                if asset_id not in failing_assets:
                    failing_assets.append(asset_id)
    return QualityCheckEvidence(
        status="available",
        counts=QualityCheckCounts(passing=passing, total=total, unevaluated=unevaluated),
        failing_assets=failing_assets,
        reason=None,
    )


def _schema_columns(entries: list[Any]) -> list[AssetColumn]:
    for entry in entries:
        schema = entry.get("schema") if isinstance(entry, dict) else None
        if isinstance(schema, dict) and isinstance(schema.get("columns"), list):
            try:
                return [AssetColumn.model_validate(column) for column in schema["columns"]]
            except (TypeError, ValueError) as exc:
                raise BadGatewayError("Dagster returned invalid asset schema metadata.") from exc
    return []


def node_columns(node: dict[str, Any], ref: str) -> tuple[list[AssetColumn], SchemaSource]:
    """An asset's columns as its latest load wrote them, or else as it declares them."""
    latest = _scoped_materialization(node, ref)
    written = _schema_columns((latest.get("metadataEntries") or []) if latest else [])
    if written:
        return _described_columns(node, written), "materialization"
    declared = _schema_columns(node.get("metadataEntries") or [])
    return _described_columns(node, declared), "definition" if declared else "unavailable"


def _column_lineage(entries: list[Any]) -> dict[str, list[ColumnLineageDependency]] | None:
    for entry in entries:
        lineage = entry.get("lineage") if isinstance(entry, dict) else None
        if not isinstance(lineage, list):
            continue
        result: dict[str, list[ColumnLineageDependency]] = {}
        try:
            for item in lineage:
                if not isinstance(item, dict) or not isinstance(item.get("columnDeps"), list):
                    raise ValueError
                dependencies = []
                for dependency in item["columnDeps"]:
                    if not isinstance(dependency, dict) or not isinstance(
                        dependency.get("columnName"), str
                    ):
                        raise ValueError
                    dependencies.append(
                        ColumnLineageDependency(
                            asset_key=_key_path(dependency.get("assetKey")),
                            column_name=dependency["columnName"],
                        )
                    )
                result[item["columnName"]] = dependencies
            return result
        except (KeyError, TypeError, ValueError) as exc:
            raise BadGatewayError("Dagster returned invalid column-lineage metadata.") from exc
    return None


@router.get("/assets/{asset_id:path}", response_model=AssetDetail)
async def v1_asset_detail(
    request: Request, asset_id: str, env: Environment = Query()
) -> AssetDetail:
    """Describe one asset: owner, columns, state and latest run."""
    asset_id = asset_id.strip("/")
    target = _target(request, env)
    nodes = await _asset_nodes(request, env)
    matches = [node for node in nodes if _key_path(node.get("assetKey")) == asset_id.split("/")]
    if not matches:
        raise NotFoundError("Asset was not found.")
    inventory = [_asset_view(node, target.nessie_ref) for node in nodes]
    payload = matches[0]
    detail = _asset_view(payload, target.nessie_ref)
    definition_entries = payload.get("metadataEntries") or []
    materialization = _scoped_materialization(payload, target.nessie_ref)
    materialization_entries = (
        (materialization.get("metadataEntries") or []) if materialization else []
    )

    columns, schema_source = node_columns(payload, target.nessie_ref)
    schema_observed_at = (
        detail.last_materialization_at if schema_source == "materialization" else None
    )
    table_metadata: dict[str, Any] = {}
    table_metadata_error = None
    if detail.relation:
        try:
            table_metadata = await asyncio.wait_for(
                asyncio.to_thread(
                    _iceberg_asset_metadata, _table_name(detail.relation), target.nessie_ref
                ),
                timeout=5,
            )
        except Exception:
            table_metadata_error = (
                "Ref-scoped table metadata is unavailable. Check the catalogue connection."
            )
        if not table_metadata_error:
            table_metadata_error = _table_stats_reason(table_metadata)
        if detail.freshness_source is None:
            detail = detail.model_copy(
                update={
                    "freshness_observed_at": table_metadata.get("freshness_observed_at"),
                    "freshness_source": "iceberg_snapshot"
                    if table_metadata.get("freshness_observed_at") is not None
                    else None,
                    "freshness_reason": table_metadata.get("freshness_reason")
                    or ("catalog_unavailable" if table_metadata_error else "no_observation"),
                }
            )
        # A definition can name only the columns that have checks or descriptions.
        if schema_source != "materialization" and table_metadata.get("columns"):
            columns = _with_declared_words(
                _described_columns(
                    payload,
                    [AssetColumn.model_validate(column) for column in table_metadata["columns"]],
                ),
                columns,
            )
            schema_source = "catalog"
            schema_observed_at = datetime.now(UTC)

    observed_lineage = _column_lineage(materialization_entries) or _column_lineage(
        definition_entries
    )
    reachable = {asset_id}
    downstream = []
    remaining = [item for item in inventory if item.id != asset_id]
    while True:
        next_assets = [
            item
            for item in remaining
            if any("/".join(key) in reachable for key in item.dependencies)
        ]
        if not next_assets:
            break
        downstream.extend(next_assets)
        reachable.update(item.id for item in next_assets)
        remaining = [item for item in remaining if item.id not in reachable]
    detail_payload = detail.model_dump()
    detail_payload.update(
        {
            "columns": columns,
            "schema_observed_at": schema_observed_at,
            "schema_source": schema_source,
            "row_count": table_metadata.get("row_count"),
            "size_bytes": table_metadata.get("size_bytes"),
            "current_snapshot_id": table_metadata.get("snapshot_id"),
            "sort_order": table_metadata.get("sort_order"),
            "table_metadata_error": table_metadata_error,
            "materializations": _asset_write_counts(payload, target.nessie_ref),
            "column_lineage": observed_lineage,
            "downstream": downstream,
        }
    )
    defaults = _freshness_defaults()
    detail = _apply_asset_freshness(
        AssetDetail.model_validate(detail_payload), defaults, datetime.now(UTC)
    )
    return AssetDetail.model_validate(detail.model_dump())


@router.post("/assets/{asset_id:path}/row-count", response_model=AssetExactCount, status_code=202)
async def v1_asset_exact_row_count(
    request: Request, asset_id: str, env: Environment = Query()
) -> AssetExactCount:
    """Count every row of one asset."""
    asset_id = asset_id.strip("/")
    target = _target(request, env)
    nodes = await _asset_nodes(request, env)
    matches = [node for node in nodes if _key_path(node.get("assetKey")) == asset_id.split("/")]
    if not matches:
        raise NotFoundError("Asset was not found.")
    table_name = _declared_relation(matches[0].get("metadataEntries") or [])
    if table_name is None:
        raise BackendUnavailableError("This asset has no declared Iceberg table to count.")
    table_name = _table_name(table_name)
    try:
        snapshot_id = await asyncio.wait_for(
            asyncio.to_thread(_iceberg_current_snapshot_id, table_name, target.nessie_ref),
            timeout=_EXACT_COUNT_SNAPSHOT_LOOKUP_TIMEOUT_SECONDS,
        )
    except Exception as exc:
        raise BackendUnavailableError(
            "The selected-ref Iceberg snapshot identity is unavailable."
        ) from exc
    if snapshot_id is None:
        raise BackendUnavailableError("The selected-ref table has no current snapshot to count.")
    query = start_exact_asset_count(request, env, table_name=table_name, snapshot_id=snapshot_id)
    return AssetExactCount(
        env=env,
        nessie_ref=target.nessie_ref,
        source="trino_count_star",
        observed_at=datetime.now(UTC),
        snapshot_id=snapshot_id,
        query=query,
    )


@router.get("/sources", response_model=AssetPage)
async def v1_sources(
    request: Request, env: Environment = Query(), limit: Limit = 100, cursor: str | None = None
) -> AssetPage:
    """List the assets that bring data in."""
    assets = await _assets(request, env, allowed_query=frozenset({"env", "limit", "cursor"}))
    sources = [asset for asset in assets if asset.is_source or asset.is_ingestion]
    return await _described_page(request, env, _page(env, "sources", sources, limit, cursor))


def _freshness_defaults() -> OperationalSettings | None:
    """After how long tables are late where nothing says so for a table itself."""
    try:
        return get_operational_settings()
    except StorageUnavailableError:
        return None


def _count_freshness(
    assets: list[AssetView],
    defaults: OperationalSettings | None,
    now: datetime,
) -> FreshnessCounts:
    counts = {"fresh": 0, "stale": 0, "unknown": 0}
    for asset in assets:
        status, _ = _freshness_state(asset, defaults, now)
        counts[status] += 1
    return FreshnessCounts(**counts)


def freshness_limit(
    asset: AssetView, defaults: OperationalSettings | None
) -> tuple[float | None, LimitPlace | None]:
    """After how many seconds without a load it is late, and where that is written."""
    if asset.turned_off:
        return None, None
    # The file is the same in every environment, and the place where a page changes it.
    if asset.freshness_from == "descriptions":
        return asset.freshness_sla_seconds, "descriptions"
    if asset.freshness_sla_seconds is not None:
        return asset.freshness_sla_seconds, "code"
    default = None if defaults is None else defaults.freshness_sla_seconds(asset.layer)
    return default, None if default is None else "settings"


def _freshness_state(
    asset: AssetView,
    defaults: OperationalSettings | None,
    now: datetime,
) -> tuple[Literal["fresh", "stale", "unknown"], str | None]:
    sla, _ = freshness_limit(asset, defaults)
    if sla is None:
        return "unknown", "missing_sla"
    observed = asset.freshness_observed_at
    if observed is None:
        return "unknown", asset.freshness_reason or "no_observation"
    if observed > now:
        return "unknown", "future_observation"
    if (now - observed).total_seconds() > sla:
        return "stale", None
    return "fresh", None


def _apply_asset_freshness(
    asset: AssetView,
    defaults: OperationalSettings | None,
    now: datetime,
) -> AssetView:
    status, reason = _freshness_state(asset, defaults, now)
    limit, place = freshness_limit(asset, defaults)
    return asset.model_copy(
        update={
            "freshness_status": status,
            "freshness_reason": reason,
            "freshness_sla_seconds": limit,
            "freshness_from": place,
        }
    )


@router.get("/layers", response_model=LayerPage)
async def v1_layers(
    request: Request, env: Environment = Query(), limit: Limit = 100, cursor: str | None = None
) -> LayerPage:
    """Count the assets in each group and layer, and say how fresh they are."""
    assets = await _assets(request, env, allowed_query=frozenset({"env", "limit", "cursor"}))
    target = _target(request, env, allowed_query=frozenset({"env", "limit", "cursor"}))
    assets = await _assets_with_freshness_evidence(assets, env, target.nessie_ref)
    groups: dict[
        tuple[str | None, Literal["bronze", "silver", "gold"] | None], list[AssetView]
    ] = {}
    for asset in assets:
        groups.setdefault((asset.group_name, asset.layer), []).append(asset)
    defaults = _freshness_defaults()
    now = datetime.now(UTC)
    layers = [
        LayerView(
            group_name=name,
            layer=layer,
            asset_count=len(group),
            materialized_asset_count=sum(
                asset.last_materialization_at is not None for asset in group
            ),
            latest_materialization_at=max(
                (asset.last_materialization_at for asset in group if asset.last_materialization_at),
                default=None,
            ),
            freshness_counts=_count_freshness(group, defaults, now),
        )
        for (name, layer), group in sorted(
            groups.items(), key=lambda item: (item[0][0] or "", item[0][1] or "")
        )
    ]
    offset = _offset(cursor, env, "layers")
    selected = layers[offset : offset + limit]
    next_cursor = _cursor(env, "layers", offset + limit) if offset + limit < len(layers) else None
    return LayerPage(env=env, items=selected, next_cursor=next_cursor)


@router.get("/overview", response_model=OverviewResponse)
async def v1_overview(request: Request, env: Environment = Query()) -> OverviewResponse:
    """Count the assets, runs, checks and open problems of an environment."""
    assets = await _assets(request, env)
    from phlo_api.api.v1 import _runs

    target = _target(request, env)
    assets = await _assets_with_freshness_evidence(assets, env, target.nessie_ref)
    runs = await _runs(target.dagster_location, target.nessie_ref)
    try:
        # The last checks of what someone turned off say nothing about how things are.
        quality_checks = await _overview_quality_checks(
            [asset for asset in assets if not asset.turned_off],
            target.dagster_location,
            target.nessie_ref,
        )
    except (BackendUnavailableError, BadGatewayError, NotFoundError):
        quality_checks = QualityCheckEvidence(
            status="unknown", counts=None, reason="source_unavailable"
        )
    problems = await asyncio.to_thread(open_problems, env)
    defaults = _freshness_defaults()
    freshness = _count_freshness(assets, defaults, datetime.now(UTC))
    latest = max(
        (asset.last_materialization_at for asset in assets if asset.last_materialization_at),
        default=None,
    )
    run_status_counts: dict[str, int] = {}
    for status in runs.values():
        run_status_counts[status] = run_status_counts.get(status, 0) + 1
    return OverviewResponse(
        env=env,
        asset_count=len(assets),
        materialized_asset_count=sum(asset.last_materialization_at is not None for asset in assets),
        latest_materialization_at=latest,
        open_problems=problems,
        freshness_counts=freshness,
        run_status_counts=run_status_counts,
        run_history_truncated=getattr(runs, "scan_limited", len(runs) == 100),
        quality_checks=quality_checks,
    )
