"""
phlo API - Backend service exposing phlo internals to Observatory.

This FastAPI service provides endpoints for Observatory to:
- List installed plugins and services
- Get service status and configuration
- Read phlo.yaml config
- Query data contracts and lineage
- Access maintenance and observability data

The API is organized into multiple router modules under `api/` and
`observatory_api/` directories, auto-discovered and registered at startup.

Environment Variables:
    HOST: API server bind address (default: "0.0.0.0").
    PORT: API server port (default: 4000).
    PHLO_PROJECT_PATH: Path to the phlo project directory (default: "/app/project").

    API server entrypoint: launched via uvicorn as phlo_api.main:app rather than imported directly.
    Wires phlo.capabilities, plugin discovery, registry client, and run evidence into one FastAPI app.
"""

from __future__ import annotations

import asyncio
import importlib
import json
import os
import re
from contextlib import asynccontextmanager, suppress
from functools import partial
from pathlib import Path
from typing import Any
from uuid import uuid4

import yaml
from fastapi import FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, Response
from phlo.application.discovery import discover_capabilities
from phlo.capabilities.asset_roles import (
    is_ingestion,
    is_transform,
    landed_tables,
    promised_columns,
    written_tables,
)
from phlo.config.process import get_process_settings
from phlo.config.project_file import read_project_document
from phlo.logging import bind_context, clear_context, get_logger
from phlo.plugins.observatory_settings import StorageUnavailableError
from phlo.security.reader import reading_as
from phlo.security.validation import require_regulated_validation

from phlo_api.api.operation_controls import initialize_operation_controls
from phlo_api.assistant.tidying import keep_tidy
from phlo_api.assistant.work import cut_all_off
from phlo_api.errors import BackendUnavailableError, PhloApiError, error_envelope
from phlo_api.legacy_routes import move_to_v1
from phlo_api.observatory_api.http_client import lifespan_client
from phlo_api.public_config import public_config
from phlo_api.regulated_surface_adapter import get_adapter
from phlo_api.security_manifest import audit_table_refusal, install_manifest_enforcement
from phlo_api.settings import get_settings as get_api_settings
from phlo_api.sql_access import TABLE_REFUSALS, QueryDeniedError, reader_of

logger = get_logger(__name__, service="phlo-api")


@asynccontextmanager
async def _lifespan(application: FastAPI):
    """Own the durable evidence resource for the API process lifetime."""
    from phlo.run_evidence.store import default_run_evidence_store

    store = default_run_evidence_store()
    scheduler: Any = None
    tidying: asyncio.Task[None] | None = None
    try:
        initialize_operation_controls()
        store.initialize()
        if get_process_settings().api_database_url:
            from phlo_api.database import initialize_database
            from phlo_api.usage import initialize_usage

            initialize_database()
            initialize_usage()
        application.state.run_evidence_store = store
        scheduler = _notebook_scheduler()
        tidying = asyncio.create_task(keep_tidy(), name="assistant-tidy")
        async with lifespan_client():
            try:
                yield
            finally:
                await cut_all_off()
    finally:
        from phlo_api.notebook_kernels import REGISTRY as notebook_kernels

        if tidying is not None:
            tidying.cancel()
        if scheduler is not None:
            await scheduler.stop()
        await notebook_kernels.shutdown_all()
        store.close()
        if hasattr(application.state, "run_evidence_store"):
            del application.state.run_evidence_store


def _notebook_scheduler() -> Any:
    """Start the notebook scheduler when the operator turned schedules and kernels on."""
    from phlo_api.settings import get_deployment_settings

    try:
        deployment = get_deployment_settings()
    except ValueError:
        return None
    if not (
        deployment.notebook_schedules
        and deployment.notebook_kernels
        and deployment.query_single_process
        and deployment.web_concurrency == 1
    ):
        return None
    from phlo_api.api.operation_controls import project_root
    from phlo_api.api.v1 import _targets
    from phlo_api.api.v1_notebooks import _registry, scheduled_sql
    from phlo_api.notebook_runner import NotebookScheduler

    scheduler = NotebookScheduler(
        _registry(deployment),
        project=project_root,
        query=partial(scheduled_sql, deployment),
        timeout=float(deployment.notebook_cell_timeout),
        output_days=deployment.notebook_output_days,
        allow_packages=deployment.notebook_packages,
        envs=lambda: set(_targets()),
        schedule_key=lambda: get_deployment_settings().notebook_schedule_key(),
    )
    scheduler.start()
    return scheduler


app = FastAPI(
    title="phlo API",
    description="Backend API for Observatory",
    version="0.1.0",
    lifespan=_lifespan,
    # One span per request. Its dependencies, endpoint and serialization would be three more.
    telemetry={"operation_spans": False},
)

# Allow CORS for Observatory
_cors_origins = get_api_settings().cors_origins()
app.add_middleware(
    CORSMiddleware,
    allow_origins=_cors_origins,
    allow_origin_regex=r"^https?://(localhost|127\.0\.0\.1):\d+$",
    allow_credentials=_cors_origins != ["*"],  # Browsers reject credentials with a "*" origin.
    allow_methods=["*"],
    allow_headers=["*"],
)

# Auto-discover and register API routers
_ROUTERS = [
    ("phlo_api.api.v1", "/api/v1"),
    ("phlo_api.api.v1_readiness", "/api/v1"),
    ("phlo_api.api.v1_action_availability", "/api/v1"),
    ("phlo_api.api.v1_actions", "/api/v1"),
    ("phlo_api.api.v1_admin_audit", "/api/v1"),
    ("phlo_api.api.v1_admin_identity", "/api/v1"),
    ("phlo_api.api.v1_packages", "/api/v1"),
    ("phlo_api.api.v1_branches", "/api/v1"),
    ("phlo_api.api.v1_wap", "/api/v1"),
    ("phlo_api.api.v1_staging", "/api/v1"),
    ("phlo_api.api.v1_jobs", "/api/v1"),
    ("phlo_api.api.v1_activity", "/api/v1"),
    ("phlo_api.api.v1_activity_logs", "/api/v1"),
    ("phlo_api.api.v1_work", "/api/v1"),
    ("phlo_api.api.v1_upkeep", "/api/v1"),
    ("phlo_api.api.v1_tables", "/api/v1"),
    ("phlo_api.api.v1_run_story", "/api/v1"),
    ("phlo_api.api.v1_backfills", "/api/v1"),
    ("phlo_api.api.v1_query", "/api/v1"),
    ("phlo_api.api.v1_problems", "/api/v1"),
    ("phlo_api.api.v1_issues", "/api/v1"),
    ("phlo_api.notifications", "/api/v1"),
    # Registered before v1_assets: its /assets/{asset_id:path} route would
    # otherwise capture these asset sub-resources.
    ("phlo_api.api.v1_asset_insights", "/api/v1"),
    ("phlo_api.api.v1_assets", "/api/v1"),
    ("phlo_api.api.v1_catalog", "/api/v1"),
    ("phlo_api.api.v1_search", "/api/v1"),
    ("phlo_api.api.v1_operations", "/api/v1"),
    ("phlo_api.api.v1_extensions", "/api/v1"),
    ("phlo_api.api.v1_data_products", "/api/v1"),
    ("phlo_api.api.v1_uploads", "/api/v1"),
    ("phlo_api.api.v1_upload_ingestion", "/api/v1"),
    ("phlo_api.api.v1_file_tables", "/api/v1"),
    ("phlo_api.api.v1_saved_checks", "/api/v1"),
    ("phlo_api.api.v1_dropped_tables", "/api/v1"),
    ("phlo_api.api.v1_loads", "/api/v1"),
    ("phlo_api.api.v1_host_jobs", "/api/v1"),
    ("phlo_api.api.v1_terminals", "/api/v1"),
    ("phlo_api.api.v1_metrics", "/api/v1"),
    ("phlo_api.api.v1_semantic", "/api/v1"),
    ("phlo_api.api.v1_home", "/api/v1"),
    ("phlo_api.api.v1_connect", "/api/v1"),
    ("phlo_api.api.v1_changes", "/api/v1"),
    ("phlo_api.api.v1_descriptions", "/api/v1"),
    ("phlo_api.api.v1_personal_data", "/api/v1"),
    ("phlo_api.api.v1_assistant", "/api/v1"),
    ("phlo_api.api.v1_assistant_acts", "/api/v1"),
    ("phlo_api.api.v1_project_files", "/api/v1"),
    ("phlo_api.api.v1_notebooks", "/api/v1"),
    ("phlo_api.api.v1_reports", "/api/v1"),
    ("phlo_api.api.v1_workbooks", "/api/v1"),
    ("phlo_api.api.v1_authoring", "/api/v1"),
    ("phlo_api.usage", "/api/v1"),
    # Written against their old unversioned prefixes; move_to_v1 serves them
    # under /api/v1 only (phlo_api.legacy_routes).
    ("phlo_api.api.authoring", "/api/authoring"),
    ("phlo_api.api.continuity", "/api/continuity"),
    ("phlo_api.api.maintenance", "/api/maintenance"),
    ("phlo_api.api.observability", "/api/observability"),
    ("phlo_api.observatory_api.logs", "/api/loki"),
    ("phlo_api.observatory_api.run_report", ""),
]

_OBSERVATORY_ROUTERS_NO_PREFIX: list[str] = []


def _register_observatory_routers() -> None:
    """Register Observatory API routers if available.

    Auto-discovers and registers routers from the _ROUTERS and
    _OBSERVATORY_ROUTERS_NO_PREFIX lists. Each module is expected to
    expose a FastAPI `router` object.

    Routers with a prefix are mounted at that path; routers without
    a prefix are mounted at the root.

    Import errors are logged as debug messages to allow graceful
    degradation when optional dependencies are not installed.

    """
    all_routers = [
        *_ROUTERS,
        *((f"phlo_api.observatory_api.{name}", None) for name in _OBSERVATORY_ROUTERS_NO_PREFIX),
    ]

    for module_name, prefix in all_routers:
        try:
            module = importlib.import_module(module_name)
            router = getattr(module, "router", None)
            if router:
                if prefix is not None:
                    app.include_router(router, prefix=prefix)
                else:
                    app.include_router(router)
        except ImportError as e:
            logger.warning(
                "api_router_import_failed",
                module=module_name,
                missing_module=getattr(e, "name", None),
            )


_register_observatory_routers()


@app.exception_handler(PhloApiError)
async def _phlo_api_error_handler(request: Request, exc: PhloApiError) -> JSONResponse:
    """Serialize typed API errors into the shared envelope and status.

    The caller gets a safe message, so the log is the only place that can say
    what a failing backend answered.
    """
    if exc.status_code >= 500 and exc.__cause__ is not None:
        logger.warning(
            "api_backend_failed",
            path=request.url.path,
            message_shown=exc.message,
            error=f"{type(exc.__cause__).__name__}: {exc.__cause__}",
        )
    if isinstance(exc, QueryDeniedError) and exc.code in TABLE_REFUSALS:
        audit_table_refusal(request, exc.code)
    return JSONResponse(status_code=exc.status_code, content=error_envelope(exc))


@app.exception_handler(StorageUnavailableError)
async def _storage_error_handler(request: Request, exc: StorageUnavailableError) -> JSONResponse:
    """Fail closed without exposing database credentials or driver diagnostics."""
    del request, exc
    error = BackendUnavailableError("Durable operation storage is unavailable.")
    return JSONResponse(status_code=error.status_code, content=error_envelope(error))


def _what_is_wrong(exc: RequestValidationError) -> str:
    """Name the fields that are wrong and why, without the values that were sent."""
    said = []
    for error in exc.errors()[:5]:
        where = ".".join(str(part) for part in error["loc"][1:]) or str(error["loc"][0])
        said.append(f"{where}: {error['msg']}")
    return "Invalid request parameters. " + "; ".join(said)


@app.exception_handler(RequestValidationError)
async def _validation_error_handler(request: Request, exc: RequestValidationError) -> JSONResponse:
    if request.url.path.startswith("/api/v1/"):
        return JSONResponse(
            status_code=422,
            content={"error": {"code": "unprocessable_input", "message": _what_is_wrong(exc)}},
        )
    from fastapi.exception_handlers import request_validation_exception_handler

    return await request_validation_exception_handler(request, exc)


_V1_STATUS_CODES = {
    400: "bad_input",
    401: "unauthorized",
    403: "forbidden",
    404: "not_found",
    409: "conflict",
    422: "unprocessable_input",
    501: "unsupported_capability",
    502: "bad_gateway",
    503: "backend_unavailable",
}


def _v1_http_error(exc: HTTPException) -> dict[str, Any]:
    """Map an HTTPException onto the v1 envelope without losing a structured detail.

    A detail such as ``{"error": "conflicting_claim", "reason": ...}`` keeps its
    error as the code and its other fields under ``details``; a string detail is
    the message, and the code follows the status.
    """
    fallback = "internal_error" if exc.status_code >= 500 else "bad_input"
    code = _V1_STATUS_CODES.get(exc.status_code, fallback)
    detail = exc.detail
    if isinstance(detail, dict):
        details = dict(detail)
        error = details.pop("error", None)
        if isinstance(error, str) and error:
            code = error
        message = details.pop("message", None) or details.get("reason") or details.get("detail")
        body: dict[str, Any] = {"code": code, "message": str(message or code)}
        if details:
            body["details"] = details
        return {"error": body}
    return {"error": {"code": code, "message": str(detail)}}


@app.exception_handler(HTTPException)
async def _http_error_handler(request: Request, exc: HTTPException) -> Response:
    if request.url.path.startswith("/api/v1/"):
        return JSONResponse(
            status_code=exc.status_code,
            content=_v1_http_error(exc),
            headers=exc.headers,
        )
    from fastapi.exception_handlers import http_exception_handler

    return await http_exception_handler(request, exc)


@app.middleware("http")
async def bind_request_logging_context(request: Request, call_next: Any) -> Any:
    """Bind per-request correlation fields for structured logging.

    Reuses an inbound x-request-id (generating one when absent) and honors
    traceparent/x-trace-id so logs correlate across the request lifecycle.
    """
    incoming_id = request.headers.get("x-request-id", "")
    request_id = incoming_id if re.fullmatch(r"[A-Za-z0-9_-]{1,64}", incoming_id) else str(uuid4())
    trace_id = request.headers.get("traceparent") or request.headers.get("x-trace-id")
    request.state.request_id = request_id
    bind_context(
        request_id=request_id, trace_id=trace_id, path=request.url.path, method=request.method
    )
    try:
        # Whoever asks decides which columns and rows access_policies hide.
        with reading_as(lambda: reader_of(request)):
            response = await call_next(request)
        response.headers.setdefault("x-request-id", request_id)
        return response
    finally:
        with suppress(Exception):
            clear_context()


def get_project_path() -> Path:
    """Get the phlo project path from environment or default.

    The project path locates configuration files like phlo.yaml and
    contract artifacts.

    Environment Variables:
        PHLO_PROJECT_PATH: Overrides the default path.
    """
    project_path = get_process_settings().get("PHLO_PROJECT_PATH", "/app/project")
    return Path(project_path)


def load_phlo_config() -> dict[str, Any]:
    """Load phlo.yaml configuration from the project directory.

    Returns a fallback configuration when the file is missing; raises a 500
    when the file exists but cannot be read or is not a mapping.
    """
    config_path = get_project_path() / "phlo.yaml"
    logger.debug("phlo_config_load_started", config_path=str(config_path))
    if not config_path.exists():
        fallback_config = {"name": "unknown", "description": ""}
        logger.warning(
            "phlo_config_load_fallback",
            config_path=str(config_path),
            reason="missing_file",
            fallback_name=fallback_config["name"],
        )
        return fallback_config

    try:
        config = read_project_document(config_path.parent)
    except (OSError, yaml.YAMLError) as exc:
        logger.error("phlo_config_load_failed", config_path=str(config_path), error=str(exc))
        raise HTTPException(status_code=500, detail="Failed to read phlo.yaml") from exc

    logger.debug(
        "phlo_config_load_succeeded",
        config_path=str(config_path),
        key_count=len(config),
        has_name=bool(config.get("name")),
    )
    return config


def _default_table_store_name() -> str | None:
    """Resolve the default table store capability name (None when unavailable)."""
    try:
        from phlo.capabilities import resolve_capability

        resolution = resolve_capability("table_store")
        return resolution.name if resolution is not None else None
    except Exception:
        logger.debug("api_default_table_store_unavailable", exc_info=True)
        return None


def _default_schema_migrator_name() -> str | None:
    """Resolve the default schema migrator capability name (None when unavailable)."""
    try:
        from phlo.capabilities import resolve_capability

        resolution = resolve_capability("schema_migrator")
        return resolution.name if resolution is not None else None
    except Exception:
        logger.debug("api_default_schema_migrator_unavailable", exc_info=True)
        return None


def _list_api_backends() -> list[dict[str, Any]]:
    """List capability-backed API backends with their current health status.

    A backend whose describe() or health_check() raises is reported unhealthy
    rather than failing the whole listing.
    """
    try:
        from phlo.application.discovery import discover_capabilities
        from phlo.capabilities import get_capability_registry

        discover_capabilities()
        registry = get_capability_registry()
        specs = registry.list("api_backend")
    except Exception:
        logger.warning("api_backends_discovery_failed", exc_info=True)
        return []

    backends: list[dict[str, Any]] = []
    for spec in specs:
        try:
            description = spec.provider.describe()
            healthy = spec.provider.health_check()
        except Exception:
            description = None
            healthy = False

        backends.append(
            {
                "name": spec.name,
                "healthy": healthy,
                "metadata": spec.metadata,
                "description": description,
            }
        )
    return backends


def _get_api_backend(name: str) -> dict[str, Any] | None:
    """Get one capability-backed API backend by name."""
    for backend in _list_api_backends():
        if backend["name"] == name:
            return backend
    return None


def _parse_quality_contract_tags(tags: dict[str, str]) -> dict[str, Any]:
    """Parse owner, consumers, and SLA from contract_* asset tags.

    An SLA payload that does not parse as a JSON object is treated as absent.
    """
    owner = tags.get("contract_owner")
    consumers_raw = tags.get("contract_consumers", "")
    consumers = [c for c in consumers_raw.split(",") if c]
    sla: dict[str, Any] | None = None

    raw_sla = tags.get("contract_sla")
    if raw_sla:
        try:
            parsed = json.loads(raw_sla)
            if isinstance(parsed, dict):
                sla = parsed
        except json.JSONDecodeError:
            sla = None

    return {"owner": owner, "consumers": consumers, "sla": sla}


def _load_contract_artifacts() -> dict[str, dict[str, Any]]:
    """Load contract artifacts from .phlo/contracts, keyed by table name.

    Malformed files are skipped silently; the API degrades to registry-only
    contract data.
    """
    contracts_dir = get_project_path() / ".phlo" / "contracts"
    if not contracts_dir.exists():
        return {}

    artifacts: dict[str, dict[str, Any]] = {}
    for contract_file in contracts_dir.glob("*.json"):
        try:
            payload = json.loads(contract_file.read_text(encoding="utf-8"))
        except Exception:
            continue
        if not isinstance(payload, dict):
            continue
        table_name = payload.get("table_name")
        if not isinstance(table_name, str) or not table_name:
            continue
        artifacts[table_name] = payload
    return artifacts


def _list_contracts() -> list[dict[str, Any]]:
    """Merge registry-derived table contracts with generated artifacts.

    Registry assets form the base contracts: the tables that are loaded, and the
    models whose columns the project promises. Artifact JSONs enrich matching
    tables with generated schemas and migration plans and contribute tables
    the registry no longer exposes. Output is sorted by table name.
    """
    contracts: dict[str, dict[str, Any]] = {}

    try:
        from phlo.application.discovery import discover_capabilities
        from phlo.capabilities import get_capability_registry

        discover_capabilities()
        registry = get_capability_registry()
        assets = registry.list("asset")
        checks = registry.list("check")
    except Exception:
        assets = []
        checks = []

    table_store = _default_table_store_name()
    schema_migrator = _default_schema_migrator_name()

    quality_checks_by_asset: dict[str, list[dict[str, Any]]] = {}
    for check in checks:
        tags = dict(check.tags)
        quality_checks_by_asset.setdefault(check.asset_key, []).append(
            {
                "name": check.name,
                "severity": check.severity,
                "blocking": check.blocking,
                "description": check.description,
                "tags": tags,
                "owner": _parse_quality_contract_tags(tags).get("owner"),
                "consumers": _parse_quality_contract_tags(tags).get("consumers"),
                "sla": _parse_quality_contract_tags(tags).get("sla"),
            }
        )

    # Engines are never named here: assets declare their stage and landed
    # tables (phlo.capabilities.asset_roles), so every ingestion and transform
    # plugin contributes contracts the same way.
    ingestion_assets = [asset for asset in assets if is_ingestion(asset)]
    transform_assets = [asset for asset in assets if is_transform(asset)]

    for asset in ingestion_assets:
        asset_key = asset.key
        for table_name in landed_tables(asset):
            # Unqualified tables land in the raw schema.
            qualified_table = table_name if "." in table_name else f"raw.{table_name}"
            # The first asset to declare a table owns its contract, as in
            # `phlo migrate schema`.
            if qualified_table in contracts:
                continue
            transform_refs = [
                transform.key
                for transform in transform_assets
                if {asset_key, table_name} & set(transform.deps or [])
            ]
            contracts[qualified_table] = {
                "table_name": qualified_table,
                "asset_key": asset_key,
                "table_store": table_store,
                "schema_migrator": schema_migrator,
                "contract_metadata": {
                    "owner": asset.metadata.get("owner"),
                    "consumers": asset.metadata.get("consumers", []),
                    "sla": asset.metadata.get("sla"),
                },
                "quality_checks": quality_checks_by_asset.get(asset_key, []),
                "transform_refs": sorted(set(transform_refs)),
                "generated_at": None,
                "source": "registry",
            }

    for asset in transform_assets:
        columns = promised_columns(asset)
        if columns is None:
            continue
        table_name = next(iter(written_tables(asset)), asset.key)
        if table_name in contracts:
            continue
        contracts[table_name] = {
            "table_name": table_name,
            "asset_key": asset.key,
            "table_store": table_store,
            "schema_migrator": schema_migrator,
            "contract_metadata": {
                "owner": asset.metadata.get("owner"),
                "consumers": asset.metadata.get("consumers", []),
                "sla": asset.metadata.get("sla"),
            },
            "columns": [{"name": name, "type": kind} for name, kind in columns.items()],
            "quality_checks": quality_checks_by_asset.get(asset.key, []),
            "transform_refs": sorted(
                transform.key
                for transform in transform_assets
                if asset.key in (transform.deps or [])
            ),
            "generated_at": None,
            "source": "model",
        }

    artifacts = _load_contract_artifacts()
    for table_name, artifact in artifacts.items():
        if table_name in contracts:
            contracts[table_name]["generated_at"] = artifact.get("generated_at")
            contracts[table_name]["contract_version"] = artifact.get("contract_version")
            contracts[table_name]["normalized_schema"] = artifact.get("normalized_schema")
            contracts[table_name]["migration_plan"] = artifact.get("migration_plan")
            contracts[table_name]["source"] = "registry+artifact"
            continue

        contracts[table_name] = {
            "table_name": table_name,
            "asset_key": artifact.get("asset_key"),
            "table_store": artifact.get("table_store"),
            "schema_migrator": artifact.get("schema_migrator"),
            "contract_metadata": artifact.get(
                "contract_metadata", {"owner": None, "consumers": [], "sla": None}
            ),
            "quality_checks": artifact.get("quality_checks", []),
            "transform_refs": artifact.get("transform_refs", []),
            "generated_at": artifact.get("generated_at"),
            "contract_version": artifact.get("contract_version"),
            "normalized_schema": artifact.get("normalized_schema"),
            "migration_plan": artifact.get("migration_plan"),
            "source": "artifact",
        }

    return [contracts[key] for key in sorted(contracts.keys())]


def _get_contract_by_table(table_name: str) -> dict[str, Any] | None:
    normalized = table_name.replace("__", ".")
    for contract in _list_contracts():
        candidate = contract.get("table_name")
        if not isinstance(candidate, str):
            continue
        if candidate in (normalized, table_name):
            return contract
    return None


@app.get("/health")
def health() -> dict[str, str]:
    """Say whether the API is running."""
    return {"status": "healthy"}


# The platform metadata routes below are declared at their old unversioned
# paths; move_to_v1 serves them under /api/v1 only (phlo_api.legacy_routes).
@app.get("/api/config")
def get_config() -> dict[str, Any]:
    """Read phlo.yaml. Secrets that are written out in it are hidden."""
    logger.debug("api_config_get_started")
    return public_config(load_phlo_config())


@app.get("/api/plugins")
def get_plugins() -> dict[str, list[str]]:
    """List the installed plugins by type.

    Falls back to an empty per-type mapping when the plugin system cannot be
    imported.
    """
    logger.debug("api_plugins_list_started")
    try:
        from phlo.plugins.discovery import list_plugins

        plugins = list_plugins()
        logger.debug(
            "api_plugins_list_succeeded",
            plugin_type_count=len(plugins),
            plugin_count=sum(len(items) for items in plugins.values()),
        )
        return plugins
    except ImportError as exc:
        logger.warning("api_plugins_list_failed", error=str(exc))
        fallback_plugins = {
            "source_connector": [],
            "quality_check": [],
            "transformation": [],
            "service": [],
        }
        logger.warning(
            "api_plugins_list_fallback",
            plugin_type_count=len(fallback_plugins),
            plugin_count=0,
        )
        return fallback_plugins


@app.get("/api/plugins/{plugin_type}")
def get_plugins_by_type(plugin_type: str) -> list[str]:
    """List plugins of a specific type."""
    logger.debug("api_plugins_type_list_started", plugin_type=plugin_type)
    try:
        from phlo.plugins.discovery import list_plugins

        all_plugins = list_plugins()
        if plugin_type not in all_plugins:
            logger.warning(
                "api_plugins_type_list_failed",
                plugin_type=plugin_type,
                reason="unknown_plugin_type",
            )
            raise HTTPException(status_code=404, detail=f"Unknown plugin type: {plugin_type}")
        plugins = all_plugins[plugin_type]
        logger.debug(
            "api_plugins_type_list_succeeded",
            plugin_type=plugin_type,
            plugin_count=len(plugins),
        )
        return plugins
    except ImportError as exc:
        logger.warning("api_plugins_type_list_failed", plugin_type=plugin_type, error=str(exc))
        logger.warning(
            "api_plugins_type_list_fallback",
            plugin_type=plugin_type,
            plugin_count=0,
        )
        return []


@app.get("/api/plugins/{plugin_type}/{name}")
def get_plugin_info(plugin_type: str, name: str) -> dict[str, Any]:
    """Describe one plugin."""
    logger.debug("api_plugin_get_started", plugin_type=plugin_type, plugin_name=name)
    try:
        from phlo.plugins.discovery import get_plugin_info as _get_plugin_info

        info = _get_plugin_info(plugin_type, name)
        if not info:
            logger.warning(
                "api_plugin_get_failed",
                plugin_type=plugin_type,
                plugin_name=name,
                reason="not_found",
            )
            raise HTTPException(status_code=404, detail=f"Plugin not found: {name}")
        logger.debug(
            "api_plugin_get_succeeded",
            plugin_type=plugin_type,
            plugin_name=name,
            key_count=len(info),
        )
        return info
    except ImportError as e:
        logger.error(
            "api_plugin_get_failed", plugin_type=plugin_type, plugin_name=name, error=str(e)
        )
        raise HTTPException(status_code=500, detail="Plugin system not available") from e
    except ValueError as e:
        logger.warning(
            "api_plugin_get_failed", plugin_type=plugin_type, plugin_name=name, error=str(e)
        )
        raise HTTPException(status_code=404, detail=str(e)) from e


@app.get("/api/services")
def get_services() -> list[dict[str, Any]]:
    """List the services that the installed packages can add.

    Returns an empty list when service discovery is unavailable.
    """
    logger.debug("api_services_list_started")
    try:
        from phlo.plugins.discovery import ServiceDiscovery

        discovery = ServiceDiscovery()
        services = discovery.discover()
        service_list = [
            {
                "name": s.name,
                "description": s.description,
                "category": s.category,
                "default": s.default,
                "profile": s.profile,
                "core": getattr(s, "core", False),
            }
            for s in services.values()
        ]
        logger.debug("api_services_list_succeeded", service_count=len(service_list))
        return service_list
    except ImportError as exc:
        logger.warning("api_services_list_failed", error=str(exc))
        logger.warning("api_services_list_fallback", service_count=0)
        return []


@app.get("/api/services/{name}")
def get_service_info(name: str) -> dict[str, Any]:
    """Describe one service that a package can add."""
    logger.debug("api_service_get_started", service_name=name)
    try:
        from phlo.plugins.discovery import ServiceDiscovery

        discovery = ServiceDiscovery()
        service = discovery.get_service(name)
        if not service:
            logger.warning("api_service_get_failed", service_name=name, reason="not_found")
            raise HTTPException(status_code=404, detail=f"Service not found: {name}")
        service_payload = {
            "name": service.name,
            "description": service.description,
            "category": service.category,
            "default": service.default,
            "profile": service.profile,
            "depends_on": service.depends_on,
            "env_vars": service.env_vars,
            "core": getattr(service, "core", False),
        }
        depends_on = service_payload["depends_on"]
        env_vars = service_payload["env_vars"]
        logger.debug(
            "api_service_get_succeeded",
            service_name=name,
            depends_on_count=len(depends_on) if isinstance(depends_on, list) else 0,
            env_var_count=len(env_vars) if isinstance(env_vars, dict) else 0,
        )
        return service_payload
    except ImportError as e:
        logger.error("api_service_get_failed", service_name=name, error=str(e))
        raise HTTPException(status_code=500, detail="Service discovery not available") from e


@app.get("/api/registry")
def get_registry() -> dict[str, Any]:
    """List the packages that can be installed."""
    try:
        from phlo.plugins.registry_client import get_registry_data

        return get_registry_data()
    except ImportError:
        return {"plugins": {}}


@app.get("/api/backends")
def get_api_backends() -> list[dict[str, Any]]:
    """List the installed packages that offer data through an API."""
    logger.debug("api_backends_list_started")
    backends = _list_api_backends()
    logger.debug("api_backends_list_succeeded", backend_count=len(backends))
    return backends


@app.get("/api/backends/{name}")
def get_api_backend_info(name: str) -> dict[str, Any]:
    """Describe one package that offers data through an API."""
    logger.debug("api_backend_get_started", backend_name=name)
    backend = _get_api_backend(name)
    if backend is None:
        logger.warning("api_backend_get_failed", backend_name=name, reason="not_found")
        raise HTTPException(status_code=404, detail=f"API backend not found: {name}")
    logger.debug("api_backend_get_succeeded", backend_name=name)
    return backend


@app.get("/api/contracts")
def get_contracts() -> list[dict[str, Any]]:
    """List the contracts of the tables, and those that SQL models carry themselves."""
    logger.debug("api_contracts_list_started")
    contracts = _list_contracts()
    logger.debug("api_contracts_list_succeeded", contract_count=len(contracts))
    return contracts


@app.get("/api/contracts/{table_name:path}")
def get_contract(table_name: str) -> dict[str, Any]:
    """Read the contract of one table.

    Raises:
        HTTPException: 404 if the contract is not found.
    """
    logger.debug("api_contract_get_started", table_name=table_name)
    contract = _get_contract_by_table(table_name)
    if contract is None:
        logger.warning("api_contract_get_failed", table_name=table_name, reason="not_found")
        raise HTTPException(status_code=404, detail=f"Contract not found: {table_name}")
    logger.debug("api_contract_get_succeeded", table_name=table_name)
    return contract


# Every unversioned route family is served under /api/v1 only (ADR 0100); the
# unversioned paths were removed in 0.20.0.
move_to_v1(app)

# Register the selected authentication and authorization providers before the
# manifest is installed and regulated validation resolves their exact names.
discover_capabilities()
install_manifest_enforcement(app)
get_adapter().install(app)
require_regulated_validation(runtime=app)


if __name__ == "__main__":
    import uvicorn

    host = os.environ.get("HOST", "0.0.0.0")
    port = int(os.environ.get("PORT", "4000"))
    uvicorn.run(app, host=host, port=port)
