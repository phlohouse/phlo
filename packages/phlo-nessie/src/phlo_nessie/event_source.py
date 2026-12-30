"""Nessie as an event source for the environment feed.

Reports whether the environment's catalogue ref exists, so ``/v1/events`` and the
service snapshots can observe the catalogue without the API naming Nessie.
"""

from __future__ import annotations

from contextlib import asynccontextmanager
from time import monotonic
from typing import TYPE_CHECKING

import httpx
from phlo.capabilities import RefProbe
from phlo.config.env import project_env_value

from phlo_nessie.settings import ref_segment

if TYPE_CHECKING:
    from collections.abc import AsyncGenerator


@asynccontextmanager
async def _http_client() -> AsyncGenerator[httpx.AsyncClient, None]:
    async with httpx.AsyncClient() as client:
        yield client


class NessieRefHealthSource:
    """Probe a Nessie branch or tag through the Nessie trees endpoint."""

    async def probe_ref(self, ref: str) -> RefProbe:
        url = project_env_value("NESSIE_URL")
        if not url:
            return RefProbe(status="unknown", reason="probe_not_configured", observed=False)
        started = monotonic()
        try:
            async with _http_client() as client:
                response = await client.get(
                    f"{url.rstrip('/')}/trees/{ref_segment(ref)}", timeout=5.0
                )
            if response.status_code == 404:
                status = "unhealthy"
            else:
                response.raise_for_status()
                payload = response.json()
                found = payload.get("reference") if isinstance(payload, dict) else None
                status = (
                    "healthy"
                    if isinstance(found, dict)
                    and found.get("name") == ref
                    and found.get("type") in {"BRANCH", "TAG"}
                    else "unavailable"
                )
            return RefProbe(
                status=status,
                reason="scoped_ref_probe",
                response_time_seconds=monotonic() - started,
            )
        except (httpx.HTTPError, ValueError):
            return RefProbe(
                status="unavailable",
                reason="scoped_probe_failed",
                response_time_seconds=monotonic() - started,
            )
