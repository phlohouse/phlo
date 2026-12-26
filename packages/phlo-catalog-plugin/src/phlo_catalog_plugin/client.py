"""Thin HTTP client for pushing events and syncing with phlo-catalog."""

from __future__ import annotations

from typing import Any

import httpx
from phlo.config.network import resolve_url
from phlo.config.settings import Settings

from phlo_catalog_plugin.settings import get_catalog_settings


def catalog_base_url() -> str | None:
    """Return configured phlo-catalog base URL, or None when disabled."""
    raw = (Settings().phlo_catalog_url or "").strip()
    return resolve_url(raw, port_env_var="PHLO_CATALOG_PORT").rstrip("/") or None


def default_catalog_url() -> str:
    """Return where the project's own phlo-catalog answers, at the port it publishes."""
    return resolve_url("http://catalog:8085", port_env_var="PHLO_CATALOG_PORT").rstrip("/")


def catalog_ingest_token() -> str | None:
    """Return configured bearer token for catalog.ingest, if any."""
    raw = (get_catalog_settings().phlo_catalog_ingest_token or "").strip()
    return raw or None


class CatalogClient:
    """Synchronous HTTP client for phlo-catalog endpoints."""

    def __init__(
        self,
        base_url: str,
        *,
        token: str | None = None,
        timeout: float = 5.0,
        client: httpx.Client | None = None,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.token = token
        self.timeout = timeout
        self._client = client

    def _headers(self) -> dict[str, str]:
        headers = {"content-type": "application/json"}
        if self.token:
            headers["authorization"] = f"Bearer {self.token}"
        return headers

    def _request(
        self,
        method: str,
        path: str,
        *,
        json_body: dict[str, Any] | None = None,
    ) -> httpx.Response:
        url = f"{self.base_url}{path}"
        if self._client is not None:
            resp = self._client.request(method, url, json=json_body, headers=self._headers())
        else:
            with httpx.Client(timeout=self.timeout) as client:
                resp = client.request(method, url, json=json_body, headers=self._headers())
        resp.raise_for_status()
        return resp

    def healthz(self) -> dict[str, Any]:
        return self._request("GET", "/healthz").json()

    def push_events(self, events: list[dict[str, Any]]) -> dict[str, Any]:
        if not events:
            return {"accepted": 0}
        return self._request("POST", "/api/v1/catalog/events", json_body={"events": events}).json()

    def sync(
        self,
        *,
        assets: list[dict[str, Any]],
        lineage: list[dict[str, Any]] | None = None,
        signals: list[dict[str, Any]] | None = None,
        prune_missing: bool = False,
        prune_prefix: str = "phlo:",
    ) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "assets": assets,
            "lineage": lineage or [],
            "signals": signals or [],
            "prune_missing": prune_missing,
            "prune_prefix": prune_prefix,
        }
        return self._request("POST", "/api/v1/catalog/sync", json_body=payload).json()

    def export_yaml(self) -> str:
        return self._request("GET", "/api/v1/catalog/export/yaml").text
