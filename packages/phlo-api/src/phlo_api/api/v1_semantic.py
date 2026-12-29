"""The project's semantic layer over ``/api/v1/semantic``.

Metrics and dimensions come from the project's ``domains/*/metrics/*.yml``. A query
compiles to the selected (or named) query engine's dialect and runs through
that engine's read-only path, exactly like a query typed into the Query page,
so access policies, masking, budgets and audit apply. Without any
file there the catalogue says the layer is not configured and queries are refused.
"""

from __future__ import annotations

import hashlib
from typing import Any, Literal

from fastapi import APIRouter, Request
from phlo.capabilities.read_only_query import (
    ReadOnlyQueryInvalid,
    ReadOnlyQueryLimitExceeded,
    ReadOnlyQueryRejected,
    ReadOnlyQueryUnavailable,
)
from phlo.capabilities.resolver import resolve_read_only_query
from phlo.semantic.compiler import (
    SemanticCompiler,
    SemanticQuery,
    available_dimensions,
    join_path,
    resolve_dimension,
)
from phlo.semantic.definitions import Entity, SemanticLayer, project_semantic_layer
from phlo.semantic.errors import SemanticError
from phlo.semantic.run import (
    MAX_ROW_LIMIT,
    SemanticEngine,
    run_semantic_query,
)
from phlo.semantic.sql import parse_semantic_sql
from pydantic import Field

from phlo_api.api.authentication import get_request_principal
from phlo_api.api.known_domains import KnownDomains, known_domains, shared_by
from phlo_api.api.operation_controls import audit_operation, project_root
from phlo_api.api.v1 import _target
from phlo_api.errors import BackendUnavailableError, NotFoundError, UnprocessableInputError
from phlo_api.v1_contract import Environment, WireModel

router = APIRouter(tags=["v1 semantic layer"])


class SemanticDimensionView(WireModel):
    name: str
    model: str
    type: Literal["categorical", "time", "entity"]
    label: str | None = None
    description: str | None = None
    time_granularity: str | None = None


class SemanticMetricView(WireModel):
    name: str
    # The domain that it belongs to, or null when its tables are in several.
    domain: str | None = None
    type: Literal["simple", "ratio", "derived"]
    label: str | None = None
    description: str | None = None
    models: list[str]
    dimensions: list[str]


class SemanticMeasureView(WireModel):
    name: str
    label: str | None = None
    description: str | None = None


class SemanticModelView(WireModel):
    name: str
    domain: str | None = None
    table: str
    label: str | None = None
    description: str | None = None
    dimensions: list[str]
    measures: list[SemanticMeasureView]


class SemanticCatalog(WireModel):
    env: Environment
    configured: bool
    files: list[str]
    models: list[SemanticModelView]
    metrics: list[SemanticMetricView]
    dimensions: list[SemanticDimensionView]


class SemanticQueryRequest(WireModel):
    """Metrics by dimensions, or a semantic SELECT in ``sql``."""

    metrics: list[str] = Field(default_factory=list, max_length=50)
    dimensions: list[str] = Field(default_factory=list, max_length=50)
    where: list[str] = Field(default_factory=list, max_length=20)
    having: list[str] = Field(default_factory=list, max_length=20)
    order_by: list[str] = Field(default_factory=list, max_length=20)
    limit: int | None = Field(default=None, ge=0, le=MAX_ROW_LIMIT)
    sql: str | None = Field(default=None, max_length=65536)
    engine: str | None = Field(default=None, max_length=64)


class SemanticColumn(WireModel):
    name: str
    kind: Literal["dimension", "metric"]
    reference: str
    type: str | None = None
    label: str | None = None
    description: str | None = None


class SemanticCompiled(WireModel):
    env: Environment
    engine: str
    dialect: str
    sql: str
    columns: list[SemanticColumn]


class SemanticResult(SemanticCompiled):
    rows: list[dict[str, Any]]
    has_more: bool


def _layer() -> SemanticLayer | None:
    try:
        return project_semantic_layer(project_root())
    except SemanticError as exc:
        raise UnprocessableInputError(f"The semantic layer definition is invalid: {exc}") from exc


def _require_layer() -> SemanticLayer:
    layer = _layer()
    if layer is None:
        raise NotFoundError(
            "This project has no semantic layer. Define semantic models and metrics in domains/*/metrics/*.yml."
        )
    return layer


def _engine(request: Request, env: Environment, name: str | None) -> SemanticEngine:
    target = _target(request, env)
    try:
        engine_name, engine = resolve_read_only_query(name)
        scope = engine.scope(env, target.nessie_ref)
    except ReadOnlyQueryUnavailable as exc:
        raise BackendUnavailableError(str(exc)) from exc
    return SemanticEngine(name=engine_name, engine=engine, scope=scope, env=env)


def _query(layer: SemanticLayer, payload: SemanticQueryRequest, dialect: str) -> SemanticQuery:
    if payload.sql is not None:
        parts = (payload.metrics, payload.dimensions, payload.where, payload.having)
        if any((*parts, payload.order_by)):
            raise UnprocessableInputError("Send either sql or metrics and dimensions, not both.")
        query = parse_semantic_sql(payload.sql, layer, dialect=dialect)
        if query is None:
            raise UnprocessableInputError("sql must be a SELECT that reads FROM semantic.metrics.")
        return query
    return SemanticQuery(
        metrics=tuple(payload.metrics),
        dimensions=tuple(payload.dimensions),
        where=tuple(payload.where),
        having=tuple(payload.having),
        order_by=tuple(payload.order_by),
        limit=payload.limit,
    )


def _audit(
    request: Request, env: Environment, engine: str, payload: SemanticQueryRequest, outcome: str
) -> None:
    principal = get_request_principal(request)
    audit_operation(
        operation="semantic.query",
        target=f"{env}:{engine}",
        dry_run=False,
        auth={"subject": principal.subject if principal else "development:anonymous", "scopes": []},
        payload={
            "request_sha256": hashlib.sha256(payload.model_dump_json().encode()).hexdigest(),
            "metrics": payload.metrics,
            "dimensions": payload.dimensions,
        },
        result={"outcome": outcome},
        seal=False,
    )


@router.get("/semantic", response_model=SemanticCatalog)
async def v1_semantic_catalog(request: Request, env: Environment) -> SemanticCatalog:
    """The project's semantic models, metrics and the dimensions each metric can use."""
    _target(request, env)
    layer = _layer()
    if layer is None:
        return SemanticCatalog(
            env=env, configured=False, files=[], models=[], metrics=[], dimensions=[]
        )
    return catalog_of(layer, env, await known_domains(request, env))


def catalog_of(
    layer: SemanticLayer, env: Environment, known: KnownDomains | None = None
) -> SemanticCatalog:
    """What ``layer`` defines, and what each metric can be counted by."""
    references = available_dimensions(layer)
    resolved = {reference: resolve_dimension(layer, reference) for reference in references}
    dimensions = [
        SemanticDimensionView(
            name=reference,
            model=item.model.name,
            type=(
                "time"
                if item.is_time
                else "entity"
                if isinstance(item.definition, Entity)
                else "categorical"
            ),
            label=getattr(item.definition, "label", None),
            description=item.definition.description,
            time_granularity=item.grain,
        )
        for reference, item in resolved.items()
    ]
    known = known or KnownDomains()
    places = {
        model.name: known.of_file(layer.model_sources.get(model.name, ""), [model.table])
        for model in layer.models
    }
    compiler = SemanticCompiler(layer)
    metrics = []
    for metric in layer.metrics:
        try:
            models = list(compiler.compile(SemanticQuery(metrics=(metric.name,))).models)
        except SemanticError as exc:
            raise UnprocessableInputError(
                f"The semantic layer definition is invalid: metric {metric.name!r}: {exc}"
            ) from exc
        usable = [
            reference
            for reference, item in resolved.items()
            if all(
                join_path(layer, model, item.model) is not None
                for model in (layer.model(name) for name in models)
                if model is not None
            )
        ]
        metrics.append(
            SemanticMetricView(
                name=metric.name,
                domain=known.of_file(layer.metric_sources.get(metric.name, ""), [])
                or shared_by(places.get(model) for model in models),
                type=metric.type,
                label=metric.label,
                description=metric.description,
                models=models,
                dimensions=usable,
            )
        )
    return SemanticCatalog(
        env=env,
        configured=True,
        files=list(layer.sources),
        models=[
            SemanticModelView(
                name=model.name,
                domain=places[model.name],
                table=model.table,
                label=model.label,
                description=model.description,
                dimensions=[dimension.name for dimension in model.dimensions],
                measures=[
                    SemanticMeasureView(
                        name=measure.name, label=measure.label, description=measure.description
                    )
                    for measure in model.measures
                ],
            )
            for model in layer.models
        ],
        metrics=metrics,
        dimensions=dimensions,
    )


def _columns(compiled: Any, result: dict[str, Any] | None) -> list[SemanticColumn]:
    types = {column["name"]: column.get("type") for column in (result or {}).get("columns", [])}
    return [
        SemanticColumn(
            name=column.name,
            kind=column.kind,
            reference=column.reference,
            type=types.get(column.name),
            label=column.label,
            description=column.description,
        )
        for column in compiled.columns
    ]


@router.post("/semantic/compile", response_model=SemanticCompiled)
async def v1_semantic_compile(
    request: Request, env: Environment, payload: SemanticQueryRequest
) -> SemanticCompiled:
    """The SQL a semantic query becomes on the engine, without running it."""
    layer = _require_layer()
    engine = _engine(request, env, payload.engine)
    from phlo.semantic.run import compile_for

    try:
        query = _query(layer, payload, engine.engine.sql_dialect)
        compiled, _ = await compile_for(layer, query, engine)
    except (
        SemanticError,
        ReadOnlyQueryInvalid,
        ReadOnlyQueryRejected,
        ReadOnlyQueryLimitExceeded,
    ) as exc:
        raise UnprocessableInputError(str(exc)) from exc
    except ReadOnlyQueryUnavailable as exc:
        raise BackendUnavailableError("The query engine is unavailable.") from exc
    return SemanticCompiled(
        env=env,
        engine=engine.name,
        dialect=engine.engine.sql_dialect,
        sql=compiled.sql,
        columns=_columns(compiled, None),
    )


@router.post("/semantic/query", response_model=SemanticResult)
async def v1_semantic_query(
    request: Request, env: Environment, payload: SemanticQueryRequest
) -> SemanticResult:
    """Compute metrics by dimensions on the engine's read-only path."""
    layer = _require_layer()
    engine = _engine(request, env, payload.engine)
    _audit(request, env, engine.name, payload, "received")
    try:
        query = _query(layer, payload, engine.engine.sql_dialect)
        compiled, result = await run_semantic_query(
            layer, query, engine, row_limit=payload.limit or None
        )
    except (SemanticError, ReadOnlyQueryInvalid, ReadOnlyQueryRejected) as exc:
        _audit(request, env, engine.name, payload, "rejected")
        raise UnprocessableInputError(str(exc)) from exc
    except ReadOnlyQueryLimitExceeded as exc:
        _audit(request, env, engine.name, payload, "limit_exceeded")
        raise UnprocessableInputError(
            "The query exceeded the row, time or response limit; narrow it or lower its limit."
        ) from exc
    except ReadOnlyQueryUnavailable as exc:
        _audit(request, env, engine.name, payload, "unavailable")
        raise BackendUnavailableError("The query engine is unavailable.") from exc
    _audit(request, env, engine.name, payload, "completed")
    return SemanticResult(
        env=env,
        engine=engine.name,
        dialect=engine.engine.sql_dialect,
        sql=compiled.sql,
        columns=_columns(compiled, result),
        rows=result["rows"],
        has_more=result["has_more"],
    )
