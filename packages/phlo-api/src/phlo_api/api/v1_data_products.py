"""Data products: what code declares, and named groups of tables, without publication or access effects."""

from __future__ import annotations

import asyncio
import json
from datetime import UTC, datetime
from functools import partial
from hashlib import sha256
from typing import Annotated, Any, Literal, NoReturn
from urllib.parse import urlencode
from uuid import uuid4

from fastapi import APIRouter, HTTPException, Path, Query, Request
from phlo.data_product_projection import DataProductAuthority, build_data_product_authority
from phlo.data_product_publish import Publishing, TableToPublish, look, publish
from phlo.data_product_state import DataProductStoreResolutionError
from phlo.plugins.observatory_settings import StorageUnavailableError
from pydantic import ConfigDict, Field, StringConstraints, ValidationError, model_validator

from phlo_api.api.authentication import get_request_principal
from phlo_api.api.known_domains import KnownDomains, known_domains
from phlo_api.api.operation_controls import (
    audit_operation,
    project_root,
    validate_payload_retention,
)
from phlo_api.api.v1 import _target
from phlo_api.api.v1_assets import _assets
from phlo_api.errors import (
    BackendUnavailableError,
    ConflictError,
    NotFoundError,
    UnprocessableInputError,
)
from phlo_api.observatory_api import observatory
from phlo_api.observatory_api.observatory_durable_state import load_collection, mutate_collection
from phlo_api.security_manifest import HTTP_ROUTE_MANIFEST, may_http_operation
from phlo_api.v1_contract import Environment, WireModel

router = APIRouter(tags=["v1 data products"])
_COLLECTION = "v1_data_products"
ProductId = Annotated[str, StringConstraints(pattern=r"^[a-z][a-z0-9_-]{0,62}$")]
# The address of the data products that code declares.
_DECLARED = "declared"
ShortText = Annotated[str, StringConstraints(min_length=1, max_length=160, strip_whitespace=True)]


class DataProductReadiness(WireModel):
    action: str
    ready: bool
    policy_version: str
    reasons: list[str]
    blockers: list[dict[str, Any]]
    warnings: list[dict[str, Any]]
    missing_evidence: list[dict[str, Any]]


class DataProductProjection(WireModel):
    model_config = ConfigDict(extra="allow")
    product_id: str
    table_id: str
    candidate: bool
    owner: str | None
    classifications: list[str]
    review_state: str | None
    publication_state: str | None
    approval_state: str | None
    declared: bool
    readiness: DataProductReadiness
    allowed_transitions: list[str]


class DeclaredDataProduct(DataProductProjection):
    """A data product declared in code, and what builds its table, when something in the project does."""

    asset_id: str | None
    domain: str | None = None


class DeclaredDataProducts(WireModel):
    env: Environment
    items: list[DeclaredDataProduct]
    truncated: bool


class ProductDefinition(WireModel):
    """Descriptive collection metadata; no member policy or state is changed."""

    product_id: ProductId
    name: ShortText
    purpose: str = Field(min_length=1, max_length=4000)
    owner: ShortText
    classifications: list[ShortText] = Field(min_length=1, max_length=10)
    member_table_ids: list[str] = Field(min_length=1, max_length=50)

    @model_validator(mode="after")
    def unique_members(self) -> ProductDefinition:
        if self.product_id == _DECLARED:
            raise ValueError("Choose another short name. phlo uses this one itself.")
        if len(set(self.member_table_ids)) != len(self.member_table_ids):
            raise ValueError("Each table can be in the data product once.")
        if not self.purpose.strip() or any(not member.strip() for member in self.member_table_ids):
            raise ValueError("The purpose and the names of the tables cannot be empty.")
        return self


class ProductDeclaration(ProductDefinition):
    expected_version: int = Field(ge=0)


class ProductRecord(WireModel):
    product_id: ProductId
    env: Environment
    name: ShortText
    purpose: str = Field(min_length=1, max_length=4000)
    owner: ShortText
    classifications: list[ShortText] = Field(min_length=1, max_length=10)
    member_table_ids: list[str] = Field(min_length=1, max_length=50)
    version: int = Field(ge=1)
    status: Literal["draft", "archived"] = "draft"
    created_at: str
    updated_at: str


class ProductMember(WireModel):
    table_id: str
    canonical: DataProductProjection | None
    reason: str | None


class ProductTombstone(WireModel):
    product_id: ProductId
    env: Environment
    version: int = Field(ge=1)
    status: Literal["reclaimed"] = "reclaimed"
    definition_sha256: str
    created_at: str
    reclaimed_at: str
    reclaimed_by: str
    reason: str


class ProductView(ProductRecord):
    domain: str | None = None
    members: list[ProductMember]
    sharing_status: Literal["unavailable"] = "unavailable"
    sharing_reason: str = (
        "A data product can’t be shared from here yet. It gives nobody access to its tables."
    )


class ProductInventory(WireModel):
    env: Environment
    items: list[ProductView]


class ProductLifecycleWrite(WireModel):
    expected_version: int = Field(ge=1)


class ProductReclaimWrite(ProductLifecycleWrite):
    confirmed: Literal[True]
    reason: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=1000)]


class ProductExport(WireModel):
    format: Literal["phlo.product-draft"] = "phlo.product-draft"
    schema_version: Literal[1] = 1
    env: Environment
    version: int
    status: Literal["draft", "archived"]
    definition: ProductDefinition


class PublishingTable(WireModel):
    table_id: str
    # "review" waits for somebody else to approve it, and "ready" can be published now.
    state: Literal["published", "ready", "review", "blocked"]
    has: list[str]
    lacks: list[str]


class PublishingView(WireModel):
    """How far a data product is, and what each of its tables has and lacks."""

    env: Environment
    product_id: str
    state: Literal["published", "ready", "review", "blocked"]
    review_required: bool
    tables: list[PublishingTable]


class PublishWrite(WireModel):
    # Which version you looked at, for a named data product. Its tables may have changed since.
    expected_version: int | None = Field(default=None, ge=1)


def _authority() -> DataProductAuthority:
    if observatory._load_capability_registry() is None:
        raise BackendUnavailableError("Project declaration registry is unavailable.")
    try:
        return build_data_product_authority(str(project_root()))
    except (DataProductStoreResolutionError, StorageUnavailableError) as exc:
        raise BackendUnavailableError("Core data product authority is unavailable.") from exc


def _view(
    record: ProductRecord,
    authority: DataProductAuthority,
    visible: set[str],
    known: KnownDomains,
    projections: dict[str, DataProductProjection] | None = None,
) -> ProductView:
    members = []
    for member in record.member_table_ids:
        if member in visible:
            if projections is not None:
                canonical = projections.get(member)
                if canonical is None:
                    canonical = DataProductProjection.model_validate(authority.projection(member))
                    projections[member] = canonical
            else:
                canonical = DataProductProjection.model_validate(authority.projection(member))
        else:
            canonical = None
        members.append(
            ProductMember(
                table_id=member,
                canonical=canonical,
                reason=(
                    "This table is not in this environment, or you may not see it."
                    if member not in visible
                    else None
                    if authority.governed_table(member) is not None
                    else "It does not say yet what it promises and who may read it."
                ),
            )
        )
    return ProductView(
        **record.model_dump(),
        domain=known.of_tables(record.member_table_ids),
        members=members,
    )


async def _visible_relations(request: Request, env: Environment) -> set[str]:
    visible: set[str] = set()
    for asset in await _assets(request, env):
        if not asset.relation:
            continue
        if await may_http_operation(
            request=request,
            spec=HTTP_ROUTE_MANIFEST["v1_asset_detail"],
            path_params={"asset_id": asset.id},
        ):
            visible.add(asset.relation)
    return visible


def _stored_records(items: list[dict[str, Any]]) -> list[ProductRecord | ProductTombstone]:
    return [
        ProductTombstone.model_validate(item)
        if item.get("status") == "reclaimed"
        else ProductRecord.model_validate(item)
        for item in items
    ]


def _records(env: Environment) -> list[ProductRecord | ProductTombstone]:
    return [
        record
        for record in _stored_records(
            load_collection(project_root(), _COLLECTION, require_known_state=True)
        )
        if record.env == env
    ]


@router.get("/data-products", response_model=ProductInventory)
async def v1_data_products(
    request: Request, env: Environment = Query(), include_archived: bool = Query(False)
) -> ProductInventory:
    """List the data products. A data product is a named collection of tables."""
    _target(request, env, allowed_query=frozenset({"env", "include_archived"}))
    scoped = Request({**request.scope, "query_string": urlencode({"env": env}).encode()})
    authority = _authority()
    visible = await _visible_relations(scoped, env)
    known = await known_domains(request, env)
    projections: dict[str, DataProductProjection] = {}
    return ProductInventory(
        env=env,
        items=[
            _view(record, authority, visible, known, projections)
            for record in _records(env)
            if isinstance(record, ProductRecord) and (record.status == "draft" or include_archived)
        ],
    )


def _record(request: Request, env: Environment, product_id: str) -> ProductRecord:
    _target(request, env)
    return _kept(env, product_id)


def _kept(env: Environment, product_id: str) -> ProductRecord:
    record = next((item for item in _records(env) if item.product_id == product_id), None)
    if record is None:
        raise NotFoundError("Data product was not found in this environment.")
    if isinstance(record, ProductTombstone):
        raise HTTPException(
            410, "The product draft definition was reclaimed. Its identity is permanently reserved."
        )
    return record


@router.get("/data-products/declared", response_model=DeclaredDataProducts)
async def v1_data_products_declared(
    request: Request, env: Environment = Query(), limit: int = Query(default=500, ge=1, le=500)
) -> DeclaredDataProducts:
    """List the data products that the project's code declares."""
    _target(request, env, allowed_query=frozenset({"env", "limit"}))
    authority = _authority()
    registry = observatory._load_capability_registry()
    if registry is None:
        raise BackendUnavailableError("Project declaration registry is unavailable.")
    tables = sorted(authority.surface.tables)
    writers = registry.table_writers()
    known = await known_domains(request, env)
    return DeclaredDataProducts(
        env=env,
        items=[
            DeclaredDataProduct.model_validate(
                {
                    **authority.projection(table),
                    "asset_id": next(iter(writers.named(table)), None),
                    "domain": known.of_tables([table]),
                }
            )
            for table in tables[:limit]
        ],
        truncated=len(tables) > limit,
    )


@router.get("/data-products/{product_id}", response_model=ProductView)
async def v1_data_product(
    request: Request, product_id: ProductId, env: Environment = Query()
) -> ProductView:
    """Read one data product."""
    record = _record(request, env, product_id)
    return _view(
        record,
        _authority(),
        await _visible_relations(request, env),
        await known_domains(request, env),
    )


async def _write_product(
    request: Request, env: Environment, payload: ProductDeclaration
) -> ProductView:
    _target(request, env)
    if payload.expected_version and _record(request, env, payload.product_id).status == "archived":
        raise ConflictError("Restore the archived product declaration before editing.")
    authority = _authority()
    relations = await _visible_relations(request, env)
    if any(member not in relations for member in payload.member_table_ids):
        raise UnprocessableInputError("Each member must be a table in this environment.")
    principal = get_request_principal(request)
    if principal is None:
        raise HTTPException(401, "Authentication is required.")
    now = datetime.now(UTC).isoformat()
    selected: ProductRecord | None = None

    def change(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
        nonlocal selected
        records = _stored_records(items)
        current = next(
            (item for item in records if item.env == env and item.product_id == payload.product_id),
            None,
        )
        if isinstance(current, ProductTombstone):
            raise ConflictError("The reclaimed product identity is permanently reserved.")
        if current is None and sum(item.status != "reclaimed" for item in records) >= 1000:
            raise UnprocessableInputError(
                "The project has reached its 1000-record retained product limit. "
                "Archiving only frees active slots."
            )
        if current is None and sum(item.status == "draft" for item in records) >= 500:
            raise UnprocessableInputError(
                "The project has reached its 500-active-product declaration limit."
            )
        version = current.version if current else 0
        if current is not None and payload.expected_version == 0:
            raise ConflictError(
                f"There is already a data product called {payload.product_id}. "
                "Choose another short name."
            )
        if payload.expected_version != version:
            raise ConflictError("The product declaration changed. Reload before saving.")
        if current is not None and current.status == "archived":
            raise ConflictError("Restore the archived product declaration before editing.")
        selected = ProductRecord(
            **payload.model_dump(exclude={"expected_version"}),
            env=env,
            version=version + 1,
            created_at=current.created_at if current else now,
            updated_at=now,
        )
        return [
            item.model_dump()
            for item in records
            if not (item.env == env and item.product_id == payload.product_id)
        ] + [selected.model_dump()]

    mutate_collection(project_root(), _COLLECTION, change, require_known_state=True)
    assert selected is not None
    raw_scopes = principal.claims.get("scopes", [])
    scopes = (
        raw_scopes.split()
        if isinstance(raw_scopes, str)
        else list(raw_scopes)
        if isinstance(raw_scopes, (list, tuple))
        else []
    )
    audit_operation(
        operation="data_product.declare",
        target=f"{env}/{selected.product_id}",
        dry_run=False,
        auth={"subject": principal.subject, "scopes": scopes},
        payload=payload.model_dump(),
        result={"version": selected.version, "status": selected.status},
    )
    return _view(selected, authority, relations, await known_domains(request, env))


@router.post("/data-products", response_model=ProductView, status_code=201)
async def v1_data_product_create(
    request: Request, payload: ProductDeclaration, env: Environment = Query()
) -> ProductView:
    """Make a data product: a named collection of tables."""
    if payload.expected_version != 0:
        raise UnprocessableInputError("New product declarations require expected_version zero.")
    return await _write_product(request, env, payload)


@router.put("/data-products/{product_id}", response_model=ProductView)
async def v1_data_product_update(
    request: Request, product_id: ProductId, payload: ProductDeclaration, env: Environment = Query()
) -> ProductView:
    """Change one data product."""
    if product_id != payload.product_id or payload.expected_version < 1:
        raise UnprocessableInputError("Updates require a matching product ID and current version.")
    return await _write_product(request, env, payload)


async def _set_status(
    request: Request,
    env: Environment,
    product_id: str,
    payload: ProductLifecycleWrite,
    status: Literal["draft", "archived"],
) -> ProductView:
    _record(request, env, product_id)
    authority = _authority()
    visible = await _visible_relations(request, env)
    principal = get_request_principal(request)
    if principal is None:
        raise HTTPException(401, "Authentication is required.")
    selected: ProductRecord | None = None

    def change(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
        nonlocal selected
        records = _stored_records(items)
        current = next(item for item in records if (item.env, item.product_id) == (env, product_id))
        if (
            isinstance(current, ProductTombstone)
            or current.version != payload.expected_version
            or current.status == status
        ):
            raise ConflictError(
                "The product declaration changed. Reload before changing its status."
            )
        if status == "draft" and sum(item.status == "draft" for item in records) >= 500:
            raise ConflictError("The project has reached its 500-active-product declaration limit.")
        selected = current.model_copy(
            update={
                "status": status,
                "version": current.version + 1,
                "updated_at": datetime.now(UTC).isoformat(),
            }
        )
        return [
            item.model_dump() if item is not current else selected.model_dump() for item in records
        ]

    mutate_collection(project_root(), _COLLECTION, change, require_known_state=True)
    assert selected is not None
    audit_operation(
        operation="data_product.archive" if status == "archived" else "data_product.restore",
        target=f"{env}/{product_id}",
        dry_run=False,
        auth={"subject": principal.subject, "scopes": []},
        payload=payload.model_dump(),
        result={"version": selected.version, "status": selected.status},
    )
    return _view(selected, authority, visible, await known_domains(request, env))


@router.post("/data-products/{product_id}/archive", response_model=ProductView)
async def v1_data_product_archive(
    request: Request,
    product_id: ProductId,
    payload: ProductLifecycleWrite,
    env: Environment = Query(),
) -> ProductView:
    """Put a data product away. You can restore it."""
    return await _set_status(request, env, product_id, payload, "archived")


@router.post("/data-products/{product_id}/restore", response_model=ProductView)
async def v1_data_product_restore(
    request: Request,
    product_id: ProductId,
    payload: ProductLifecycleWrite,
    env: Environment = Query(),
) -> ProductView:
    """Bring back a data product that was put away."""
    return await _set_status(request, env, product_id, payload, "draft")


@router.post("/data-products/{product_id}/reclaim", response_model=ProductTombstone)
async def v1_data_product_reclaim(
    request: Request,
    product_id: ProductId,
    payload: ProductReclaimWrite,
    env: Environment = Query(),
) -> ProductTombstone:
    """Delete a data product that was put away. Its tables stay."""
    _target(request, env)
    try:
        original = _record(request, env, product_id)
    except ValidationError as exc:
        raise ConflictError("Unknown record fields prevent safe reclamation.") from exc
    if original.version != payload.expected_version or original.status != "archived":
        raise ConflictError("Reclamation requires the current version of an archived product.")
    principal = get_request_principal(request)
    if principal is None:
        raise HTTPException(401, "Authentication is required.")
    selected: ProductTombstone | None = None

    def change(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
        nonlocal selected
        try:
            records = _stored_records(items)
        except ValidationError as exc:
            raise ConflictError("Unknown record fields prevent safe reclamation.") from exc
        current = next(item for item in records if (item.env, item.product_id) == (env, product_id))
        if (
            not isinstance(current, ProductRecord)
            or current.version != payload.expected_version
            or current.status != "archived"
        ):
            raise ConflictError("The product declaration changed. Reload before reclaiming.")
        validate_payload_retention(current.updated_at)
        selected = ProductTombstone(
            product_id=product_id,
            env=env,
            version=current.version + 1,
            created_at=current.created_at,
            definition_sha256=sha256(
                json.dumps(current.model_dump(), sort_keys=True, separators=(",", ":")).encode()
            ).hexdigest(),
            reclaimed_at=datetime.now(UTC).isoformat(),
            reclaimed_by=principal.subject,
            reason=payload.reason,
        )
        return [selected.model_dump() if item is current else item.model_dump() for item in records]

    mutate_collection(project_root(), _COLLECTION, change, require_known_state=True)
    assert selected is not None
    audit_operation(
        operation="data_product.reclaim",
        target=f"{env}/{product_id}",
        dry_run=False,
        auth={"subject": principal.subject, "scopes": []},
        payload=payload.model_dump(),
        result=selected.model_dump(),
    )
    return selected


@router.get("/data-products/{product_id}/export", response_model=ProductExport)
async def v1_data_product_export(
    request: Request, product_id: ProductId, env: Environment = Query()
) -> ProductExport:
    """Download the description of one data product."""
    record = _record(request, env, product_id)
    return ProductExport(
        env=env,
        version=record.version,
        status=record.status,
        definition=ProductDefinition.model_validate(
            {
                key: value
                for key, value in record.model_dump().items()
                if key in ProductDefinition.model_fields
            }
        ),
    )


def _publisher(request: Request) -> str:
    """Whoever asks, under the name that the command line gives them too.

    A review compares it, so one person must not have two.
    """
    principal = get_request_principal(request)
    if principal is None:
        raise HTTPException(401, "Authentication is required.")
    return principal.subject


async def _to_publish(
    request: Request, env: Environment, product_id: str, declared: bool
) -> tuple[DataProductAuthority, list[str], ProductRecord | None]:
    """The tables of a named data product, or the one table that the project's code declares."""
    _target(request, env, allowed_query=frozenset({"env", "declared"}))
    authority = _authority()
    if not declared:
        record = _kept(env, product_id)
        if record.status == "archived":
            raise ConflictError("It was put away. Bring it back before you publish it.")
        return authority, record.member_table_ids, record
    table = authority.governed_table(product_id)
    if table is None:
        raise NotFoundError("The project's code declares no such data product.")
    return authority, [table.table], None


async def _hidden(request: Request, env: Environment, tables: list[str]) -> list[str]:
    visible = await _visible_relations(request, env)
    return [table for table in tables if table not in visible]


def _publishing(
    env: Environment, product_id: str, found: Publishing, hidden: list[str]
) -> dict[str, Any]:
    """What was found, without a word about tables that this person may not see."""
    shown = Publishing(
        tables=tuple(
            TableToPublish(
                table.table_id,
                "blocked",
                lacks=("This table is not in this environment, or you may not see it.",),
            )
            if table.table_id in hidden
            else table
            for table in found.tables
        ),
        review_required=found.review_required,
    )
    return {"env": env, "product_id": product_id, **shown.to_read_model()}


def _refuse(found: dict[str, Any], *, partly: bool = False) -> NoReturn:
    """An answer that nothing changed as asked, so that nobody takes it for published."""
    missing = [
        f"{table['table_id']}: {' '.join(table['lacks'])}"
        for table in found["tables"]
        if table["state"] == "blocked"
    ]
    says = "Only a part of it was published." if partly else "It could not be published."
    raise ConflictError(f"{says} {' '.join(missing)}")


@router.get("/data-products/{product_id}/publishing", response_model=PublishingView)
async def v1_data_product_publishing(
    request: Request,
    product_id: str = Path(min_length=1, max_length=512),
    env: Environment = Query(),
    declared: bool = Query(default=False),
) -> dict[str, Any]:
    """Say what each table of a data product still needs before you can publish it.

    With ``declared``, the ID is a table that the project's code declares.
    """
    authority, tables, record = await _to_publish(request, env, product_id, declared)
    hidden = await _hidden(request, env, tables) if record else []
    found = await asyncio.to_thread(look, authority, tables, _publisher(request))
    return _publishing(env, product_id, found, hidden)


@router.post("/data-products/{product_id}/publish", response_model=PublishingView)
async def v1_data_product_publish(
    request: Request,
    payload: PublishWrite,
    product_id: str = Path(min_length=1, max_length=512),
    env: Environment = Query(),
    declared: bool = Query(default=False),
) -> dict[str, Any]:
    """Publish all tables of a data product, or none when one of them lacks something.

    Where the project asks for a review, the first person to do this puts the tables up for
    review, and somebody else publishes them. With ``declared``, the ID is a table that the
    project's code declares.
    """
    authority, tables, record = await _to_publish(request, env, product_id, declared)
    person = _publisher(request)
    if record is not None:
        if payload.expected_version is None:
            raise UnprocessableInputError("Say which version you looked at.")
        if payload.expected_version != record.version:
            raise ConflictError("The data product changed. Look at it again before you publish it.")
        if hidden := await _hidden(request, env, tables):
            found = await asyncio.to_thread(look, authority, tables, person)
            _refuse(_publishing(env, product_id, found, hidden))
    action_id = f"publish-{uuid4().hex}"
    done = await asyncio.to_thread(
        partial(
            publish,
            authority,
            tables,
            actor=person,
            owner=record.owner if record else None,
            action_id=action_id,
        )
    )
    audit_operation(
        operation="data_product.publish",
        target=f"{env}/{product_id}",
        dry_run=False,
        auth={"subject": person, "scopes": []},
        payload={**payload.model_dump(), "action_id": action_id, "tables": tables},
        result={"state": done.state},
    )
    published = _publishing(env, product_id, done, [])
    if done.state == "blocked":
        _refuse(published, partly=bool(done.published_now))
    return published
