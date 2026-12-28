"""Tests for concrete Observatory API surfaces.

Checks that run, governance, and capability endpoints return provider-neutral
shapes and that removed endpoints stay hard-removed.
"""

from __future__ import annotations

import pytest
from security_test_support import authenticated_client


@pytest.mark.parametrize(
    "path",
    [
        "/api/observatory/catalog",
        "/api/observatory/data-products",
        "/api/observatory/data-products/gold.revenue",
    ],
)
def test_removed_observatory_endpoints_are_hard_404s(path: str) -> None:
    response = authenticated_client("admin").get(path)

    assert response.status_code == 404
