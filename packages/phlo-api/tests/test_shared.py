"""The sign-in of ``phlo share``: who gets a cookie, and what everyone else sees."""

from __future__ import annotations

import json
from typing import TYPE_CHECKING, Any

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from phlo import sharing as shares
from phlo.capabilities.private_networks import (
    NotRecognisedError,
    PrivateNetworkError,
    Visitor,
)
from phlo.config.project import clear_config_cache
from phlo.config.sharing import RECORD, Sharing
from phlo.infrastructure.sign_in import NO_AUTH_AUTHENTICATION

from phlo_api import shared as api_shared
from phlo_api.api.page_origin import why_not_from_here
from phlo_api.shared import with_sharing

if TYPE_CHECKING:
    from pathlib import Path

SHARING = Sharing("fake", "shop.example.net", 443, "k" * 43)


class Network:
    """A private network that says whom it is told to."""

    title = "Fake"

    def __init__(self) -> None:
        self.visits: Visitor | Exception = Visitor("ana@example.com", "Ana")
        self.asked: list[tuple[dict[str, str], Any]] = []
        self.served: dict[int, dict[str, str]] = {}
        self.away = False
        self.looked = 0

    def with_options(self, _options: dict[str, str]) -> Network:
        return self

    def published(self) -> dict[int, dict[str, str]]:
        self.looked += 1
        if self.away:
            raise PrivateNetworkError("It is away.")
        return self.served

    def visitor(self, headers: dict[str, str], connection: Any) -> Visitor:
        self.asked.append((headers, connection))
        if isinstance(self.visits, Exception):
            raise self.visits
        return self.visits


@pytest.fixture
def network(monkeypatch: pytest.MonkeyPatch) -> Network:
    network = Network()
    for module in (shares, api_shared):
        monkeypatch.setattr(module, "networks", lambda: {"fake": network})
    return network


@pytest.fixture
def root(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    settings = {"name": "shop", "authentication": NO_AUTH_AUTHENTICATION}
    (tmp_path / "phlo.yaml").write_text(json.dumps(settings), "utf-8")
    access = tmp_path / "access"
    access.mkdir()
    users = {"dev_user": ["admin"], "ana@example.com": ["viewer"], "out@example.com": []}
    (access / "roles.yaml").write_text(json.dumps({"subjects": {"users": users}}), "utf-8")
    (access / "policies.yaml").write_text("policies: []\n", "utf-8")
    monkeypatch.setenv("PHLO_PROJECT_PATH", str(tmp_path))
    clear_config_cache()
    shares.keep(tmp_path, SHARING)
    return tmp_path


def _browser(root: Path) -> TestClient:
    api = FastAPI()
    for path, status in (("/health", 200), ("/open", 200), ("/closed", 401)):
        api.add_api_route(path, lambda: {"ok": True}, status_code=status)
    return TestClient(with_sharing(api, root), follow_redirects=False)


def test_someone_with_a_role_gets_a_cookie_and_goes_back(root: Path, network: Network) -> None:
    answer = _browser(root).get(SHARING.door, params={"to": "/runs?env=prod&open=a%20b#x"})
    assert answer.status_code == 303
    assert answer.headers["location"] == "/runs?env=prod&open=a%20b#x"
    assert answer.headers["cache-control"] == "no-store"
    cookie = answer.headers["set-cookie"]
    assert cookie.startswith("__Host-phlo-session=")
    for part in ("Secure", "HttpOnly", "Path=/", "SameSite=lax", "Max-Age=43200"):
        assert part in cookie
    assert "Domain" not in cookie
    ((headers, connection),) = network.asked
    assert headers["host"] == "testserver" and connection == ("testclient", 50000)


@pytest.mark.parametrize(
    "to",
    [
        "",
        "runs",
        "//evil.example",
        "https://evil.example",
        "/\\evil.example",
        "/a\r\nX: 1",
        "/\t/x",
    ],
)
@pytest.mark.usefixtures("network")
def test_it_goes_nowhere_but_to_a_page_of_this_address(root: Path, to: str) -> None:
    answer = _browser(root).get(SHARING.door, params={"to": to})
    assert answer.status_code == 303 and answer.headers["location"] == "/"


@pytest.mark.parametrize(
    ("visits", "status", "said"),
    [
        (Visitor("eve@example.com"), 403, "signed in as eve@example.com"),
        (Visitor("out@example.com"), 403, "signed in as out@example.com"),
        (Visitor("<b>&"), 403, "signed in as &lt;b&gt;&amp;"),
        (Visitor("dev_user"), 403, "Nobody can sign in as dev_user"),
        (NotRecognisedError("Who?"), 403, "Who?"),
        (PrivateNetworkError("It is away."), 503, "It is away."),
    ],
)
def test_nobody_else_gets_one(
    root: Path, network: Network, visits: Visitor | Exception, status: int, said: str
) -> None:
    network.visits = visits
    answer = _browser(root).get(SHARING.door)
    assert answer.status_code == status and said in answer.text
    assert "set-cookie" not in answer.headers


def test_only_the_network_knows_the_way_in(root: Path, network: Network) -> None:
    browser = _browser(root)
    for path in ("/share", f"{SHARING.door}/", f"/share/{'0' * 64}", "/phlo-sign-in"):
        assert browser.get(path).status_code == 404
    assert browser.post(SHARING.door).status_code == 405
    assert not network.asked


@pytest.mark.usefixtures("network")
def test_a_refusal_says_where_to_sign_in(root: Path) -> None:
    browser = _browser(root)
    at = "https://shop.example.net/phlo-sign-in"
    assert browser.get("/closed").headers["phlo-sign-in"] == at
    assert "phlo-sign-in" not in browser.get("/open").headers
    shares.forget(root)
    assert "phlo-sign-in" not in _browser(root).get("/closed").headers


@pytest.mark.usefixtures("network")
def test_a_change_under_a_running_api_closes_it(root: Path) -> None:
    browser = _browser(root)
    (root / RECORD).unlink()
    assert browser.get("/open").status_code == 503
    assert browser.get("/health").status_code == 200
    (root / RECORD).write_text("{", "utf-8")
    assert "damaged" in browser.get("/open").json()["error"]["message"]
    shares.forget(root)
    alone = _browser(root)
    assert alone.get("/open").status_code == 200
    shares.keep(root, SHARING)
    assert alone.get("/open").status_code == 503


def test_an_address_that_was_left_open_leads_to_nobodys_lakehouse(
    root: Path, network: Network
) -> None:
    shares.forget(root)
    network.served = {443: {"/": "http://127.0.0.1:3001", "/phlo-sign-in": "x"}}
    browser = _browser(root)
    refused = browser.get("/open")
    assert refused.status_code == 503
    assert browser.get("/health").status_code == 200
    assert "phlo share off" in refused.json()["error"]["message"]
    # A project with a sign-in of its own asks for it, wherever people come from.
    (root / "phlo.yaml").write_text("name: shop\nauthentication: {provider: jwt}\n", "utf-8")
    clear_config_cache()
    assert _browser(root).get("/open").status_code == 200


def test_an_address_that_comes_later_is_noticed(
    root: Path, network: Network, monkeypatch: pytest.MonkeyPatch
) -> None:
    shares.forget(root)
    network.away = True
    browser = _browser(root)
    assert browser.get("/open").status_code == 200
    # Tailscale starts after the API, and remembers what it served.
    network.away = False
    network.served = {443: {"/": "http://127.0.0.1:3001"}}
    looked = network.looked
    assert browser.get("/open").status_code == 200 and network.looked == looked
    monkeypatch.setattr(api_shared, "_LOOK_EVERY", 0)
    monkeypatch.setattr(api_shared, "_TIMES_AS_LONG", 0)
    browser = _browser(root)
    assert browser.get("/open").status_code == 503
    network.served = {}
    assert browser.get("/open").status_code == 200


def test_no_page_of_a_shared_lakehouse_counts_as_this_computers(root: Path) -> None:
    from starlette.requests import Request

    request = Request({"type": "http", "headers": [(b"host", b"localhost:4000")]})
    why = why_not_from_here(request, {"subject": "ana@example.com"}, root)
    assert why is not None and "is shared" in why
