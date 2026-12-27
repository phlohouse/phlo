"""How a project remembers that it is shared, and whom its API then believes."""

from __future__ import annotations

import base64
import json
from pathlib import Path

import pytest

from phlo import sharing as shares
from phlo.capabilities import RequestContext
from phlo.capabilities.authentication import SharedAuthenticationProvider
from phlo.capabilities.private_networks import (
    NetworkHere,
    PrivateNetworkError,
)
from phlo.config import sharing as kept
from phlo.config.project import clear_config_cache, get_configured_authentication_provider_name
from phlo.config.sharing import Sharing, SharingUnreadableError
from phlo.infrastructure.sign_in import NO_AUTH_AUTHENTICATION, gateway_auth_headers


@pytest.fixture
def root(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    settings = {"name": "shop", "authentication": NO_AUTH_AUTHENTICATION}
    (tmp_path / "phlo.yaml").write_text(json.dumps(settings), "utf-8")
    monkeypatch.setenv("PHLO_PROJECT_PATH", str(tmp_path))
    monkeypatch.delenv("PHLO_AUTHENTICATION_PROVIDER", raising=False)
    clear_config_cache()
    return tmp_path


def _sharing(address: str = "shop.example.net") -> Sharing:
    return Sharing("fake", address, 443, kept.new_key(), {"socket": "/a"})


def _who(sharing: Sharing, root: Path, token: str) -> str | None:
    asked = RequestContext(headers={"authorization": f"Bearer {token}"})
    principal = SharedAuthenticationProvider(sharing, root).authenticate(asked).principal
    return principal.subject if principal else None


def test_it_is_kept_for_the_owner_only_and_forgotten(root: Path) -> None:
    assert kept.shared(root) is None
    sharing = _sharing()
    shares.keep(root, sharing)
    assert kept.shared(root) == sharing
    assert (root / kept.RECORD).stat().st_mode & 0o077 == 0
    assert sharing.key not in sharing.door
    shares.forget(root)
    shares.forget(root)
    assert kept.shared(root) is None


@pytest.mark.parametrize("content", ["", "[]", "{}", '{"network": "fake"}'])
def test_a_damaged_file_is_not_taken_for_none(root: Path, content: str) -> None:
    (root / ".phlo").mkdir()
    (root / kept.RECORD).write_text(content, "utf-8")
    with pytest.raises(SharingUnreadableError):
        kept.shared(root)
    with pytest.raises(ValueError):
        get_configured_authentication_provider_name(root)


def test_a_key_that_can_be_guessed_is_refused(root: Path) -> None:
    shares.keep(root, Sharing("fake", "shop.example.net", 443, "short"))
    with pytest.raises(SharingUnreadableError, match="no usable key"):
        kept.shared(root)


def test_a_token_is_good_for_one_person_at_one_address_for_a_while(root: Path) -> None:
    sharing = _sharing()
    token = sharing.token_for("ana@example.com", "Ana")
    assert _who(sharing, root, token) == "ana@example.com"
    assert _who(_sharing(), root, token) is None
    elsewhere = Sharing("fake", "other.example.net", 443, sharing.key)
    assert _who(elsewhere, root, token) is None
    head, _claims, signature = token.split(".")
    forged = base64.urlsafe_b64encode(b'{"sub": "eve"}').decode().rstrip("=")
    assert _who(sharing, root, f"{head}.{forged}.{signature}") is None
    old = sharing.token_for("ana@example.com", seconds=-120)
    assert _who(sharing, root, old) is None


def test_the_last_visit_is_that_of_a_person(root: Path) -> None:
    sharing = _sharing()
    assert _who(sharing, root, sharing.token_for("dev_user")) == "dev_user"
    assert kept.last_visit(root) is None
    _who(sharing, root, sharing.token_for("ana@example.com", "Ana"))
    assert kept.last_visit(root) is not None


def test_sharing_takes_the_place_of_no_sign_in_and_of_nothing_else(root: Path) -> None:
    assert get_configured_authentication_provider_name(root) == "static"
    shares.keep(root, _sharing())
    assert get_configured_authentication_provider_name(root) == kept.PROVIDER
    (root / "phlo.yaml").write_text("name: shop\nauthentication: {provider: jwt}\n", "utf-8")
    clear_config_cache()
    with pytest.raises(ValueError, match="phlo share off"):
        get_configured_authentication_provider_name(root)


def test_a_command_here_signs_in_to_the_api_and_to_nothing_else(root: Path) -> None:
    assert gateway_auth_headers("http://127.0.0.1:4000", root) == {}
    sharing = _sharing()
    shares.keep(root, sharing)
    said = gateway_auth_headers("http://127.0.0.1:4000", root)["Authorization"]
    assert _who(sharing, root, said.removeprefix("Bearer ")) == "dev_user"
    for other in ("http://127.0.0.1:3000", "http://example.com:4000"):
        assert gateway_auth_headers(other, root) == {}


class Network:
    """A private network that serves what a test says, or is away."""

    title = "Fake"

    def __init__(self, served: dict[int, dict[str, str]] | None) -> None:
        self.served = served

    def published(self) -> dict[int, dict[str, str]]:
        if self.served is None:
            raise PrivateNetworkError("away")
        return self.served

    def here(self) -> NetworkHere:
        return NetworkHere("shop.example.net")


@pytest.mark.parametrize(
    ("served", "found"),
    [
        ({443: {"/": "http://127.0.0.1:3001", "/phlo-sign-in": "x"}}, ("fake", 443)),
        # The Observatory of another project, and something that phlo did not set up.
        ({443: {"/": "http://127.0.0.1:3002", "/phlo-sign-in": "x"}}, None),
        ({443: {"/": "http://127.0.0.1:3001"}}, None),
        ({}, None),
        (None, None),
    ],
)
def test_an_address_that_still_leads_here_is_found(
    monkeypatch: pytest.MonkeyPatch, served: dict | None, found: tuple[str, int] | None
) -> None:
    monkeypatch.setattr(shares, "networks", lambda: {"fake": Network(served)})
    assert shares.left_open(3001) == found
