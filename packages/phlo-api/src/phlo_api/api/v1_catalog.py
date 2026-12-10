"""Reverse proxy forwarding ``/api/v1/catalog/*`` to the phlo-catalog service.

Forwards the caller's ``Authorization`` bearer token verbatim without injecting
trusted identity headers, so ``phlo-catalog`` verifies JWTs directly against the
same JWKS and RBAC authority.
"""

from __future__ import annotations

from typing import Any, Literal

import httpx
from fastapi import APIRouter, Request, Response
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from phlo.config.settings import Settings

router = APIRouter(tags=["v1 catalog"])

_FORWARDED_REQUEST_HEADERS = ("authorization", "content-type", "accept")
_FORWARDED_RESPONSE_HEADERS = ("content-type", "cache-control", "etag")


class CatalogStatusResponse(BaseModel):
    enabled: bool
    status: str
    service: dict[str, Any] | None = None
    status_code: int | None = None


class CatalogOwner(BaseModel):
    asset_id: str
    principal: str
    principal_type: Literal["user", "group"]
    role: Literal["owner", "steward", "expert"]
    created_at: str


class CatalogFacetBucket(BaseModel):
    value: str
    count: int


class CatalogFacets(BaseModel):
    kind: list[CatalogFacetBucket] = Field(default_factory=list)
    namespace: list[CatalogFacetBucket] = Field(default_factory=list)
    engine: list[CatalogFacetBucket] = Field(default_factory=list)
    owner: list[CatalogFacetBucket] = Field(default_factory=list)
    tag: list[CatalogFacetBucket] = Field(default_factory=list)
    term: list[CatalogFacetBucket] = Field(default_factory=list)
    classification: list[CatalogFacetBucket] = Field(default_factory=list)
    quality_status: list[CatalogFacetBucket] = Field(default_factory=list)
    freshness: list[CatalogFacetBucket] = Field(default_factory=list)


class CatalogAssetSummary(BaseModel):
    id: str
    urn: str
    kind: str
    name: str
    namespace: str
    engine: str
    store: str
    description: str | None
    human_description: str | None
    technical_description: str | None
    description_source: Literal["human", "technical", "none"]
    schema_version: str | None
    owners: list[CatalogOwner]
    tags: list[str]
    terms: list[str]
    quality_status: str | None
    freshness_status: str | None
    created_at: str
    updated_at: str


class CatalogSearchResponse(BaseModel):
    items: list[CatalogAssetSummary]
    total: int
    facets: CatalogFacets


class CatalogColumn(BaseModel):
    name: str
    data_type: str
    nullable: bool
    ordinal_position: int
    description: str | None
    human_description: str | None
    technical_description: str | None
    description_source: Literal["human", "technical", "none"]
    tags: list[str]
    classification: str | None
    masked_by: str | None


class CatalogTag(BaseModel):
    id: str
    name: str
    category: str
    description: str | None


class CatalogTerm(BaseModel):
    id: str
    name: str
    definition: str
    synonyms: list[str]
    parent_id: str | None


class CatalogSignal(BaseModel):
    asset_id: str
    kind: str
    status: str
    payload: Any
    recorded_at: str


class CatalogAnnotationLink(BaseModel):
    label: str
    url: str


class CatalogAssetDetail(BaseModel):
    id: str
    urn: str
    kind: str
    name: str
    namespace: str
    engine: str
    store: str
    description: str | None
    human_description: str | None
    technical_description: str | None
    description_source: Literal["human", "technical", "none"]
    docs: str | None
    links: list[CatalogAnnotationLink]
    schema_version: str | None
    columns: list[CatalogColumn]
    owners: list[CatalogOwner]
    tags: list[CatalogTag]
    terms: list[CatalogTerm]
    signals: list[CatalogSignal]
    created_at: str
    updated_at: str


class CatalogLineageNode(BaseModel):
    id: str
    urn: str
    kind: str
    name: str
    namespace: str
    depth: int


class CatalogLineageEdge(BaseModel):
    upstream_id: str
    upstream_urn: str
    downstream_id: str
    downstream_urn: str
    source: str
    column_map: dict[str, list[str]] | None = None
    run_id: str | None = None
    recorded_at: str


class CatalogLineageGraph(BaseModel):
    root_id: str
    nodes: list[CatalogLineageNode]
    edges: list[CatalogLineageEdge]


class CatalogChangeRecord(BaseModel):
    id: str
    asset_id: str | None
    entity_type: str
    entity_key: str
    action: str
    who: str
    created_at: str


class CatalogTermTreeNode(BaseModel):
    term: CatalogTerm
    asset_count: int
    children: list[CatalogTermTreeNode]


CatalogTermTreeNode.model_rebuild()


def _catalog_base_url() -> str | None:
    raw = (Settings().phlo_catalog_url or "").strip()
    return raw.rstrip("/") if raw else None


def _async_client(timeout: float = 15.0) -> httpx.AsyncClient:
    return httpx.AsyncClient(timeout=timeout)


@router.get("/catalog/status", response_model=CatalogStatusResponse)
async def v1_catalog_status() -> CatalogStatusResponse:
    """Report whether the phlo-catalog service is configured and healthy."""
    base = _catalog_base_url()
    if not base:
        return CatalogStatusResponse(enabled=False, status="unconfigured")
    try:
        async with _async_client(timeout=3.0) as client:
            resp = await client.get(f"{base}/healthz")
        if resp.status_code == 200:
            payload = resp.json()
            return CatalogStatusResponse(enabled=True, status="ok", service=payload)
        return CatalogStatusResponse(enabled=True, status="unhealthy", status_code=resp.status_code)
    except httpx.HTTPError:
        return CatalogStatusResponse(enabled=True, status="unavailable")


async def _proxy(request: Request, subpath: str) -> Response:
    base = _catalog_base_url()
    if not base:
        return JSONResponse(
            status_code=503,
            content={
                "error": {
                    "code": "catalog_unavailable",
                    "message": "phlo-catalog service is not configured (set PHLO_CATALOG_URL).",
                }
            },
        )

    # Only paths under the catalogue API may be reached: no dot segments.
    if any(segment in {".", ".."} for segment in subpath.replace("\\", "/").split("/")):
        return JSONResponse(
            status_code=400,
            content={
                "error": {
                    "code": "invalid_catalog_path",
                    "message": "Catalogue paths may not contain '.' or '..' segments.",
                }
            },
        )

    target_url = f"{base}/api/v1/catalog/{subpath.lstrip('/')}"
    if request.url.query:
        target_url = f"{target_url}?{request.url.query}"

    headers = {
        key: value
        for key in _FORWARDED_REQUEST_HEADERS
        if (value := request.headers.get(key)) is not None
    }
    body = await request.body()

    try:
        async with _async_client() as client:
            upstream = await client.request(
                method=request.method,
                url=target_url,
                headers=headers,
                content=body if body else None,
            )
    except httpx.HTTPError:
        return JSONResponse(
            status_code=503,
            content={
                "error": {
                    "code": "catalog_unavailable",
                    "message": "phlo-catalog service is unreachable.",
                }
            },
        )

    response_headers = {
        key: value
        for key in _FORWARDED_RESPONSE_HEADERS
        if (value := upstream.headers.get(key)) is not None
    }
    return Response(
        content=upstream.content,
        status_code=upstream.status_code,
        headers=response_headers,
    )


@router.get("/catalog/assets", response_model=CatalogSearchResponse)
async def v1_catalog_search_assets(request: Request) -> Response:
    """Proxy faceted asset search to phlo-catalog."""
    return await _proxy(request, "assets")


@router.get("/catalog/assets/{asset_id}", response_model=CatalogAssetDetail)
async def v1_catalog_get_asset(request: Request, asset_id: str) -> Response:
    """Proxy asset detail lookup to phlo-catalog."""
    return await _proxy(request, f"assets/{asset_id}")


@router.patch("/catalog/assets/{asset_id}", response_model=CatalogAssetDetail)
async def v1_catalog_patch_asset(request: Request, asset_id: str) -> Response:
    """Proxy human metadata edits to phlo-catalog."""
    return await _proxy(request, f"assets/{asset_id}")


@router.get("/catalog/assets/{asset_id}/lineage", response_model=CatalogLineageGraph)
async def v1_catalog_get_lineage(request: Request, asset_id: str) -> Response:
    """Proxy asset lineage traversal to phlo-catalog."""
    return await _proxy(request, f"assets/{asset_id}/lineage")


@router.get("/catalog/changes", response_model=list[CatalogChangeRecord])
async def v1_catalog_list_changes(request: Request) -> Response:
    """Proxy change history lookup to phlo-catalog."""
    return await _proxy(request, "changes")


@router.get("/catalog/terms/tree", response_model=list[CatalogTermTreeNode])
async def v1_catalog_term_tree(request: Request) -> Response:
    """Proxy glossary term tree lookup to phlo-catalog."""
    return await _proxy(request, "terms/tree")


@router.get("/catalog/{subpath:path}", response_model=Any)
async def v1_catalog_proxy_read(request: Request, subpath: str) -> Response:
    """Proxy remaining read requests under ``/api/v1/catalog/*`` to phlo-catalog."""
    return await _proxy(request, subpath)


@router.post("/catalog/{subpath:path}", response_model=Any)
async def v1_catalog_proxy_post(request: Request, subpath: str) -> Response:
    """Proxy POST requests under ``/api/v1/catalog/*`` to phlo-catalog."""
    return await _proxy(request, subpath)


@router.patch("/catalog/{subpath:path}", response_model=Any)
async def v1_catalog_proxy_patch(request: Request, subpath: str) -> Response:
    """Proxy PATCH requests under ``/api/v1/catalog/*`` to phlo-catalog."""
    return await _proxy(request, subpath)


@router.delete("/catalog/{subpath:path}", response_model=Any)
async def v1_catalog_proxy_delete(request: Request, subpath: str) -> Response:
    """Proxy DELETE requests under ``/api/v1/catalog/*`` to phlo-catalog."""
    return await _proxy(request, subpath)
