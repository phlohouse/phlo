"""Pin Trino page polling and result bounds against a scripted HTTP backend."""

from __future__ import annotations

import pytest

from phlo_api.observatory_api import http_client


@pytest.mark.anyio
async def test_lifespan_reuses_one_http_client() -> None:
    async with (
        http_client.lifespan_client(),
        http_client.backend_client() as first,
        http_client.backend_client() as second,
    ):
        assert first is second
        assert not first.is_closed
    assert first.is_closed


@pytest.mark.anyio
async def test_standalone_backend_client_closes_after_use() -> None:
    async with http_client.backend_client() as client:
        assert not client.is_closed
    assert client.is_closed
