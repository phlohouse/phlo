"""Reverse proxy forwarding ``/api/v1/catalog/*`` to the phlo-catalog service.

Forwards the caller's ``Authorization`` bearer token verbatim without injecting
trusted identity headers, so ``phlo-catalog`` verifies JWTs directly against the
same JWKS and RBAC authority.
"""

from __future__ import annotations

import os
from typing import Any

import httpx
from fastapi import APIRouter, Request, Response
from fastapi.responses import JSONResponse

router = APIRouter(tags=["v1 catalog"])

_FORWARDED_REQUEST_HEADERS = ("authorization", "content-type", "accept")
_FORWARDED_RESPONSE_HEADERS = ("content-type", "cache-control", "etag")


def _catalog_base_url() -> str | None:
    raw = os.environ.get("PHLO_CATALOG_URL", "").strip()
    return raw.rstrip("/") if raw else None


def _async_client(timeout: float = 15.0) -> httpx.AsyncClient:
    return httpx.AsyncClient(timeout=timeout)


@router.get("/catalog/status")
async def v1_catalog_status() -> dict[str, Any]:
    """Report whether the phlo-catalog service is configured and healthy."""
    base = _catalog_base_url()
    if not base:
        return {"enabled": False, "status": "unconfigured"}
    try:
        async with _async_client(timeout=3.0) as client:
            resp = await client.get(f"{base}/healthz")
        if resp.status_code == 200:
            payload = resp.json()
            return {"enabled": True, "status": "ok", "service": payload}
        return {"enabled": True, "status": "unhealthy", "status_code": resp.status_code}
    except httpx.HTTPError:
        return {"enabled": True, "status": "unavailable"}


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


@router.get("/catalog/{subpath:path}")
async def v1_catalog_proxy_read(request: Request, subpath: str) -> Response:
    """Proxy read requests under ``/api/v1/catalog/*`` to phlo-catalog."""
    return await _proxy(request, subpath)


@router.post("/catalog/{subpath:path}")
async def v1_catalog_proxy_post(request: Request, subpath: str) -> Response:
    """Proxy POST requests under ``/api/v1/catalog/*`` to phlo-catalog."""
    return await _proxy(request, subpath)


@router.patch("/catalog/{subpath:path}")
async def v1_catalog_proxy_patch(request: Request, subpath: str) -> Response:
    """Proxy PATCH requests under ``/api/v1/catalog/*`` to phlo-catalog."""
    return await _proxy(request, subpath)


@router.delete("/catalog/{subpath:path}")
async def v1_catalog_proxy_delete(request: Request, subpath: str) -> Response:
    """Proxy DELETE requests under ``/api/v1/catalog/*`` to phlo-catalog."""
    return await _proxy(request, subpath)
