"""Share backend HTTP connections across requests during the API lifespan."""

from __future__ import annotations

from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager

import httpx

_client: httpx.AsyncClient | None = None


@asynccontextmanager
async def lifespan_client() -> AsyncGenerator[None, None]:
    """Open and close the backend connection pool with the application."""
    global _client
    async with httpx.AsyncClient() as client:
        _client = client
        try:
            yield
        finally:
            _client = None


@asynccontextmanager
async def backend_client() -> AsyncGenerator[httpx.AsyncClient, None]:
    """Borrow the shared client, or create one for standalone helper calls."""
    if _client is not None:
        yield _client
    else:
        async with httpx.AsyncClient() as client:
            yield client
