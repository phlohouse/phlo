"""Polaris' management API, against a server that keeps what it is told.

The server follows Polaris 1.7: a token is needed, a second object of the same name is refused,
and a role can be given only once it exists.
"""

from __future__ import annotations

import json
from types import SimpleNamespace
from typing import Any
from urllib.parse import urlsplit

import pytest
import requests
from click.testing import CliRunner

from phlo_polaris import cli, hooks, resource
from phlo_polaris.catalog_scanner import PolarisTableScanner
from phlo_polaris.resource import PolarisResource
from phlo_polaris.settings import PolarisSettings

API = "/api/management/v1"


class Polaris:
    """Just enough of the server to refuse what the real one refuses."""

    def __init__(self) -> None:
        self.catalogs: dict[str, dict[str, Any]] = {}
        self.principals: list[str] = []
        self.catalog_roles: set[tuple[str, str]] = set()
        self.principal_roles: set[str] = set()
        self.grants: set[tuple[str, str]] = set()
        self.given: set[tuple[str, str]] = set()
        self.token = 0
        self.broken: int | None = None

    def answer(self, status: int, body: Any = None) -> requests.Response:
        response = requests.Response()
        response.status_code = status
        response._content = json.dumps(body or {}).encode()
        return response

    def post(self, url, auth, data, timeout) -> requests.Response:
        assert urlsplit(url).path == "/api/catalog/v1/oauth/tokens" and timeout
        assert data["grant_type"] == "client_credentials"
        if auth != ("root", "pw"):
            return self.answer(401)
        self.token += 1
        return self.answer(200, {"access_token": f"token-{self.token}"})

    def request(self, method, url, headers, json, params, timeout) -> requests.Response:
        assert timeout
        if headers["Authorization"] != f"Bearer token-{self.token}":
            return self.answer(401)
        if self.broken:
            return self.answer(self.broken, {"error": "broken"})
        path = urlsplit(url).path
        assert path.startswith(API)
        parts = path.removeprefix(API).strip("/").split("/")
        return getattr(self, f"{method.lower()}_{len(parts)}_{parts[0].replace('-', '_')}")(
            parts, json
        )

    def get_1_catalogs(self, _parts, _json):
        return self.answer(200, {"catalogs": list(self.catalogs.values())})

    def get_2_catalogs(self, parts, _json):
        found = self.catalogs.get(parts[1])
        return self.answer(200, found) if found else self.answer(404)

    def post_1_catalogs(self, _parts, body):
        catalog = body["catalog"]
        if catalog["name"] in self.catalogs:
            return self.answer(409)
        self.catalogs[catalog["name"]] = catalog
        return self.answer(201, catalog)

    def get_1_principals(self, _parts, _json):
        return self.answer(200, {"principals": [{"name": name} for name in self.principals]})

    def post_1_principals(self, _parts, body):
        name = body["principal"]["name"]
        if name in self.principals:
            return self.answer(409)
        self.principals.append(name)
        credentials = {"clientId": f"id-{name}", "clientSecret": f"secret-{name}"}
        return self.answer(201, {"principal": {"name": name}, "credentials": credentials})

    def post_3_catalogs(self, parts, body):
        role = (parts[1], body["catalogRole"]["name"])
        known = role in self.catalog_roles
        self.catalog_roles.add(role)
        return self.answer(409 if known else 201)

    def put_5_catalogs(self, parts, body):
        if (parts[1], parts[3]) not in self.catalog_roles:
            return self.answer(404)
        self.grants.add((parts[3], body["grant"]["privilege"]))
        return self.answer(201)

    def post_1_principal_roles(self, _parts, body):
        role = body["principalRole"]["name"]
        known = role in self.principal_roles
        self.principal_roles.add(role)
        return self.answer(409 if known else 201)

    def put_4_principal_roles(self, parts, body):
        role = body["catalogRole"]["name"]
        if parts[1] not in self.principal_roles or (parts[3], role) not in self.catalog_roles:
            return self.answer(404)
        self.given.add((parts[1], role))
        return self.answer(201)

    def put_3_principals(self, parts, body):
        role = body["principalRole"]["name"]
        if parts[1] not in self.principals or role not in self.principal_roles:
            return self.answer(404)
        self.given.add((parts[1], role))
        return self.answer(201)


@pytest.fixture
def polaris(monkeypatch) -> Polaris:
    server = Polaris()
    monkeypatch.setattr(resource.requests, "post", server.post)
    monkeypatch.setattr(resource.requests, "request", server.request)
    return server


def _client(credentials: str = "root:pw") -> PolarisResource:
    return PolarisResource(PolarisSettings(polaris_root_credentials=credentials))


def _catalog(client: PolarisResource, name: str = "phlo") -> dict[str, Any]:
    return client.create_catalog(name=name, warehouse="s3://lake/phlo", endpoint="http://store")


def test_a_catalog_is_made_once_and_may_write_only_below_its_warehouse(polaris) -> None:
    client = _client()
    assert client.get_catalog("phlo") is None and client.list_catalogs() == []

    made = _catalog(client)
    assert made["properties"] == {"default-base-location": "s3://lake/phlo"}
    storage = made["storageConfigInfo"]
    # Without the slash, s3://lake/phlo-other would be allowed too.
    assert storage["allowedLocations"] == ["s3://lake/phlo/"]
    assert storage["endpointInternal"] == "http://store" and storage["pathStyleAccess"] is True
    assert client.get_catalog("phlo") == made and client.list_catalogs() == [made]

    with pytest.raises(RuntimeError, match="'phlo': 409"):
        _catalog(client)


def test_the_writer_writes_and_the_reader_does_not(polaris) -> None:
    client = _client()
    _catalog(client)
    writer = client.create_principal(name="phlo_writer")
    client.create_principal(name="phlo_reader")
    assert writer["credentials"]["clientSecret"] == "secret-phlo_writer"

    first = client.bootstrap_grants()
    held, given = set(polaris.grants), set(polaris.given)
    # Again, as every start of the services does.
    assert client.bootstrap_grants() == first
    assert (polaris.grants, polaris.given) == (held, given)

    assert first["phlo_reader"] == ["CATALOG_READ_PROPERTIES"]
    assert "CATALOG_MANAGE_CONTENT" in first["phlo_writer"]
    assert held == {
        (f"{principal}_catalog", privilege)
        for principal, privileges in first.items()
        for privilege in privileges
    }
    assert given == {
        pair
        for name in ("phlo_writer", "phlo_reader")
        for pair in ((name, f"{name}_role"), (f"{name}_role", f"{name}_catalog"))
    }


def test_one_token_serves_until_polaris_refuses_it(polaris) -> None:
    client = _client()
    client.list_catalogs()
    client.list_principals()
    assert polaris.token == 1

    polaris.token += 1  # it ran out
    assert client.list_principals() == []
    assert polaris.token == 3


@pytest.mark.parametrize("credentials", ["", "root", ":pw", "root:"])
def test_half_a_credential_is_refused_before_anything_is_sent(monkeypatch, credentials) -> None:
    monkeypatch.setattr(resource.requests, "post", lambda *_a, **_k: pytest.fail("asked"))
    with pytest.raises(ValueError, match="phlo services init"):
        _client(credentials).list_catalogs()


def test_a_wrong_credential_is_an_error(polaris) -> None:
    with pytest.raises(requests.HTTPError):
        _client("root:wrong").list_catalogs()


@pytest.mark.parametrize(
    "step",
    [
        lambda client: client.get_catalog("phlo"),
        lambda client: client.list_catalogs(),
        lambda client: client.list_principals(),
        _catalog,
        lambda client: client.create_principal(name="a"),
        lambda client: client.ensure_catalog_role(catalog="phlo", role="a"),
        lambda client: client.add_catalog_grant(catalog="phlo", role="a", privilege="b"),
        lambda client: client.ensure_principal_role(role="a"),
        lambda client: client.assign_catalog_role(
            principal_role="a", catalog="phlo", catalog_role="b"
        ),
        lambda client: client.assign_principal_role(principal="a", principal_role="b"),
    ],
)
def test_no_step_goes_on_when_polaris_fails(polaris, step) -> None:
    polaris.broken = 500
    with pytest.raises((requests.HTTPError, RuntimeError), match="500"):
        step(_client())


def test_any_answer_but_a_failure_means_it_is_up(monkeypatch) -> None:
    said: dict[str, Any] = {"status": 404}

    def get(url, timeout):
        if said["status"] is None:
            raise requests.ConnectionError
        return SimpleNamespace(status_code=said["status"])

    monkeypatch.setattr(resource.requests, "get", get)
    client = _client()
    assert client.health_check() is True
    for status in (500, 503, None):
        said["status"] = status
        assert client.health_check() is False


def test_status_lists_the_catalogs_and_hides_nothing(polaris, monkeypatch) -> None:
    monkeypatch.setattr(resource, "get_settings", lambda: _client().settings)
    monkeypatch.setattr(PolarisResource, "health_check", lambda _self: True)
    _catalog(_client())

    def status():
        return CliRunner().invoke(cli.polaris_status_command, [])

    shown = status()
    assert shown.exit_code == 0 and "ok" in shown.output and "- phlo" in shown.output
    polaris.broken = 500
    refused = status()
    assert refused.exit_code == 1 and "Could not list Polaris catalogues" in refused.output
    monkeypatch.setattr(PolarisResource, "health_check", lambda _self: False)
    assert "unavailable" in status().output


def test_a_principal_without_credentials_is_an_error() -> None:
    client = SimpleNamespace(
        list_principals=list, create_principal=lambda name: {"principal": {"name": name}}
    )
    saved: dict[str, str] = {}
    with pytest.raises(ValueError, match="without saying its credentials"):
        hooks.ensure_principal(client, name="phlo_writer", credentials=saved)
    assert saved == {}


# -- the scanner ---------------------------------------------------------------------------


class Tables:
    """A catalogue of two tables, one of which cannot be read."""

    def list_namespaces(self):
        return [("raw",), ("empty",), ()]

    def list_tables(self, namespace):
        return [("raw", "orders"), ("raw", "broken")] if namespace == "raw" else []

    def load_table(self, name):
        if name != "raw.orders":
            raise OSError("no metadata")
        fields = [SimpleNamespace(name="id", field_type="long")]
        return SimpleNamespace(
            schema=lambda: SimpleNamespace(fields=fields),
            location=lambda: "s3://lake/raw/orders",
            current_snapshot=lambda: None,
        )


def test_a_table_that_cannot_be_read_does_not_hide_the_others() -> None:
    found = PolarisTableScanner(Tables).scan_all_tables()
    assert found == {
        "raw": [
            {
                "namespace": "raw",
                "table": "orders",
                "location": "s3://lake/raw/orders",
                "columns": [{"name": "id", "type": "long"}],
                "current_snapshot_id": None,
            }
        ]
    }


def test_a_catalog_that_is_away_has_no_tables() -> None:
    def away():
        raise ConnectionError

    scanner = PolarisTableScanner(away)
    assert scanner.scan_all_tables() == {}
    assert scanner.list_tables_in_namespace("raw") == []
