"""Tests for rotating the sign-in client secret."""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from phlo_oauth2_proxy import rotation


def _context(running: list[str]) -> SimpleNamespace:
    return SimpleNamespace(stack=SimpleNamespace(running_services=lambda: running))


def test_local_sign_in_rotates() -> None:
    """Verify the secret rotates when phlo's own Dex issued it."""
    rotation.require_local_sign_in(_context(["dex", "oauth2-proxy"]))


def test_own_identity_provider_refuses() -> None:
    """Verify a secret from the user's own identity provider is not replaced."""
    with pytest.raises(RuntimeError, match="your identity provider"):
        rotation.require_local_sign_in(_context(["oauth2-proxy"]))
