"""OpenBao secret backend against a fake KV v2 API (and a real server when one is given)."""

from __future__ import annotations

import json
import os
import uuid
from typing import TYPE_CHECKING

import httpx
import pytest
from phlo.capabilities.secrets import (
    SecretBackend,
    SecretBackendContext,
    SecretBackendError,
    SecretBackendUnavailableError,
)

from phlo_openbao import OpenBaoSecretBackend, secret_backend_spec
from phlo_openbao.plugin import OpenBaoResourceProvider

if TYPE_CHECKING:
    from pathlib import Path

TOKEN = "s.test-token"


class FakeOpenBao:
    """Enough of the OpenBao HTTP API: KV v2 data, the mounts lookup and AppRole login."""

    def __init__(self, kv_version: str = "2") -> None:
        self.kv_version = kv_version
        self.entries: dict[str, list[dict[str, str] | None]] = {}
        self.requests: list[httpx.Request] = []
        self.tokens = {TOKEN}

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        path = request.url.path
        if path == "/v1/auth/approle/login":
            body = json.loads(request.content)
            if body == {"role_id": "role", "secret_id": "sid"}:
                self.tokens.add("s.approle")
                return httpx.Response(200, json={"auth": {"client_token": "s.approle"}})
            return httpx.Response(400, json={"errors": ["invalid role or secret ID"]})
        if request.headers.get("X-Vault-Token") not in self.tokens:
            return httpx.Response(403, json={"errors": ["permission denied"]})
        if path.startswith("/v1/sys/internal/ui/mounts/"):
            return httpx.Response(
                200, json={"data": {"type": "kv", "options": {"version": self.kv_version}}}
            )
        prefix = "/v1/secret/data/"
        if not path.startswith(prefix):
            return httpx.Response(404, json={"errors": []})
        key = path[len(prefix) :]
        versions = self.entries.get(key, [])
        if request.method == "GET":
            wanted = request.url.params.get("version")
            number = int(wanted) if wanted else len(versions)
            if not versions or not 1 <= number <= len(versions):
                return httpx.Response(404, json={"errors": []})
            data = versions[number - 1]
            metadata = {"version": number}
            if data is None:
                return httpx.Response(404, json={"data": {"data": None, "metadata": metadata}})
            return httpx.Response(200, json={"data": {"data": data, "metadata": metadata}})
        body = json.loads(request.content)
        if body["options"]["cas"] != len(versions):
            return httpx.Response(
                400, json={"errors": ["check-and-set parameter did not match the current version"]}
            )
        self.entries.setdefault(key, []).append(body["data"])
        return httpx.Response(200, json={"data": {"version": len(self.entries[key])}})


@pytest.fixture(autouse=True)
def _clean_env(monkeypatch, tmp_path):
    for name in (
        "BAO_ADDR",
        "VAULT_ADDR",
        "BAO_TOKEN",
        "VAULT_TOKEN",
        "BAO_ROLE_ID",
        "VAULT_ROLE_ID",
        "BAO_SECRET_ID",
        "VAULT_SECRET_ID",
        "BAO_CACERT",
        "VAULT_CACERT",
    ):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("HOME", str(tmp_path / "home"))


@pytest.fixture
def server() -> FakeOpenBao:
    return FakeOpenBao()


def _context(tmp_path: Path, **settings: str) -> SecretBackendContext:
    return SecretBackendContext(
        project_root=tmp_path,
        project_name="demo",
        settings={"address": "http://bao.test:8200", **settings},
    )


def test_it_is_a_secret_backend_registered_as_openbao():
    spec = secret_backend_spec()
    assert spec.name == "openbao"
    assert isinstance(spec.provider, SecretBackend)
    assert [s.name for s in OpenBaoResourceProvider().get_secret_backends()] == ["openbao"]
    assert OpenBaoResourceProvider().get_resources() == []


def test_write_read_and_versions_with_check_and_set(server, tmp_path, monkeypatch):
    monkeypatch.setenv("BAO_TOKEN", TOKEN)
    backend = OpenBaoSecretBackend(transport=httpx.MockTransport(server))
    context = _context(tmp_path)

    assert backend.read(context) == {}
    assert backend.revision(context) is None
    backend.write(context, {"A": "1"})
    backend.write(context, {"A": "1"})  # unchanged: no new version
    backend.write(context, {"A": "2", "B": "x"})

    assert server.entries["phlo/demo"] == [{"A": "1"}, {"A": "2", "B": "x"}]
    assert backend.read(context) == {"A": "2", "B": "x"}
    assert backend.revision(context) == "2"
    assert backend.read_revision(context, "1") == {"A": "1"}
    assert backend.describe(context) == "OpenBao at http://bao.test:8200 (KV v2 secret/phlo/demo)"


def test_a_concurrent_writer_is_never_overwritten(server, tmp_path, monkeypatch):
    monkeypatch.setenv("BAO_TOKEN", TOKEN)
    backend = OpenBaoSecretBackend(transport=httpx.MockTransport(server))
    context = _context(tmp_path)
    backend.write(context, {"A": "1"})
    original = server.__call__

    def racing(request: httpx.Request) -> httpx.Response:
        if request.method == "POST":
            server.entries["phlo/demo"].append({"A": "someone else"})
        return original(request)

    racer = OpenBaoSecretBackend(transport=httpx.MockTransport(racing))
    with pytest.raises(SecretBackendError, match="changed while phlo was writing"):
        racer.write(context, {"A": "mine"})
    assert server.entries["phlo/demo"][-1] == {"A": "someone else"}


def test_a_deleted_latest_version_reads_empty_and_is_written_after(server, tmp_path, monkeypatch):
    monkeypatch.setenv("BAO_TOKEN", TOKEN)
    backend = OpenBaoSecretBackend(transport=httpx.MockTransport(server))
    context = _context(tmp_path)
    server.entries["phlo/demo"] = [{"A": "1"}, None]

    assert backend.read(context) == {}
    backend.write(context, {"A": "3"})
    assert server.entries["phlo/demo"][-1] == {"A": "3"}
    with pytest.raises(SecretBackendError, match="no longer has version 2"):
        backend.read_revision(context, "2")
    with pytest.raises(SecretBackendError, match="not an OpenBao KV version"):
        backend.read_revision(context, "latest")


def test_custom_mount_path_and_namespace(tmp_path, monkeypatch):
    monkeypatch.setenv("BAO_TOKEN", TOKEN)
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(404, json={"errors": []})

    backend = OpenBaoSecretBackend(transport=httpx.MockTransport(handler))
    context = _context(tmp_path, mount="kv", path="/teams/data eng/", namespace="ops")

    assert backend.read(context) == {}
    assert seen[-1].url.raw_path == b"/v1/kv/data/teams/data%20eng"
    assert seen[-1].headers["X-Vault-Namespace"] == "ops"
    assert "namespace ops" in backend.describe(context)


def test_the_token_comes_from_the_environment_or_the_login_file(server, tmp_path, monkeypatch):
    backend = OpenBaoSecretBackend(transport=httpx.MockTransport(server))
    context = _context(tmp_path)

    with pytest.raises(SecretBackendUnavailableError, match="no OpenBao token on this machine"):
        backend.read(context)

    token_file = tmp_path / "home" / ".vault-token"
    token_file.parent.mkdir(parents=True)
    token_file.write_text(TOKEN + "\n")
    assert backend.read(context) == {}

    monkeypatch.setenv("VAULT_TOKEN", "s.wrong")
    with pytest.raises(SecretBackendUnavailableError, match="permission denied"):
        backend.read(context)


def test_approle_sign_in(server, tmp_path, monkeypatch):
    backend = OpenBaoSecretBackend(transport=httpx.MockTransport(server))
    secret_file = tmp_path / "secret-id"
    secret_file.write_text("sid\n")
    context = _context(tmp_path, auth="approle", role_id="role", secret_id_file=str(secret_file))

    backend.write(context, {"A": "1"})
    backend.read(context)

    logins = [r for r in server.requests if r.url.path == "/v1/auth/approle/login"]
    assert len(logins) == 1  # the token is reused
    assert server.requests[-1].headers["X-Vault-Token"] == "s.approle"

    missing = _context(tmp_path, auth="approle", role_id="role")
    with pytest.raises(SecretBackendUnavailableError, match="BAO_SECRET_ID"):
        OpenBaoSecretBackend(transport=httpx.MockTransport(server)).read(missing)
    monkeypatch.setenv("BAO_SECRET_ID", "wrong")
    with pytest.raises(SecretBackendUnavailableError, match="refused the AppRole sign-in"):
        OpenBaoSecretBackend(transport=httpx.MockTransport(server)).read(missing)
    unreadable = _context(tmp_path, auth="approle", role_id="r", secret_id_file="/nonexistent")
    monkeypatch.delenv("BAO_SECRET_ID")
    with pytest.raises(SecretBackendUnavailableError, match="cannot read the AppRole secret id"):
        OpenBaoSecretBackend(transport=httpx.MockTransport(server)).read(unreadable)


def test_a_kv_version_1_mount_is_refused(tmp_path, monkeypatch):
    monkeypatch.setenv("BAO_TOKEN", TOKEN)
    backend = OpenBaoSecretBackend(transport=httpx.MockTransport(FakeOpenBao(kv_version="1")))

    with pytest.raises(SecretBackendError, match="KV version 1 mount"):
        backend.write(_context(tmp_path), {"A": "1"})


@pytest.mark.parametrize(
    ("settings", "message"),
    [
        ({"token": "s.x"}, "must not be in phlo.yaml"),
        ({"secret_id": "x"}, "must not be in phlo.yaml"),
        ({"colour": "blue"}, "not an openbao setting"),
        ({"mount": ""}, "non-empty string"),
        ({"address": "bao.test"}, "http\\(s\\) URL"),
        ({"auth": "ldap"}, "token or approle"),
        ({"path": "///"}, "secrets.path is empty"),
    ],
)
def test_settings_are_validated(tmp_path, settings, message):
    with pytest.raises(SecretBackendError, match=message):
        OpenBaoSecretBackend().validate(_context(tmp_path, **settings))


def test_the_address_is_required_and_may_come_from_the_environment(tmp_path, monkeypatch):
    context = SecretBackendContext(project_root=tmp_path, project_name="demo", settings={})
    with pytest.raises(SecretBackendError, match="OpenBao has no address"):
        OpenBaoSecretBackend().validate(context)
    monkeypatch.setenv("BAO_ADDR", "https://bao.env:8200/")
    OpenBaoSecretBackend().validate(context)
    assert OpenBaoSecretBackend().describe(context).startswith("OpenBao at https://bao.env:8200 (")


def test_an_unreachable_server_or_missing_ca_is_reported(tmp_path, monkeypatch):
    monkeypatch.setenv("BAO_TOKEN", TOKEN)

    def down(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("connection refused", request=request)

    with pytest.raises(SecretBackendError, match="cannot reach OpenBao"):
        OpenBaoSecretBackend(transport=httpx.MockTransport(down)).read(_context(tmp_path))
    with pytest.raises(SecretBackendError, match="CA bundle .* does not exist"):
        OpenBaoSecretBackend().read(_context(tmp_path, ca_cert="certs/ca.pem"))


def test_other_server_errors_are_reported(tmp_path, monkeypatch):
    monkeypatch.setenv("BAO_TOKEN", TOKEN)

    def broken(request: httpx.Request) -> httpx.Response:
        if "mounts" in request.url.path:
            return httpx.Response(404)
        return httpx.Response(500, text="boom")

    backend = OpenBaoSecretBackend(transport=httpx.MockTransport(broken))
    with pytest.raises(SecretBackendError, match="could not read .*HTTP 500"):
        backend.read(_context(tmp_path))


@pytest.mark.skipif(not os.environ.get("PHLO_TEST_OPENBAO_ADDR"), reason="no OpenBao server given")
def test_against_a_real_openbao_server(tmp_path, monkeypatch):
    """Run with PHLO_TEST_OPENBAO_ADDR and PHLO_TEST_OPENBAO_TOKEN pointing at a dev server."""
    monkeypatch.setenv("BAO_TOKEN", os.environ["PHLO_TEST_OPENBAO_TOKEN"])
    backend = OpenBaoSecretBackend()
    context = SecretBackendContext(
        project_root=tmp_path,
        project_name=f"test-{uuid.uuid4().hex[:8]}",
        settings={"address": os.environ["PHLO_TEST_OPENBAO_ADDR"]},
    )
    backend.validate(context)
    assert backend.read(context) == {}
    backend.write(context, {"A": "1"})
    backend.write(context, {"A": "2"})
    assert backend.read(context) == {"A": "2"}
    assert backend.revision(context) == "2"
    assert backend.read_revision(context, "1") == {"A": "1"}


def test_a_change_made_after_the_read_is_not_overwritten(server, tmp_path, monkeypatch):
    monkeypatch.setenv("BAO_TOKEN", TOKEN)
    backend = OpenBaoSecretBackend(transport=httpx.MockTransport(server))
    context = _context(tmp_path)
    backend.write(context, {"A": "1"})
    values = backend.read(context)
    server.entries["phlo/demo"].append({"A": "1", "B": "someone else"})

    with pytest.raises(SecretBackendError, match="changed while phlo was writing"):
        backend.write(context, {**values, "C": "mine"})
    assert backend.write(context, {**backend.read(context), "C": "mine"}) is None
    assert server.entries["phlo/demo"][-1] == {"A": "1", "B": "someone else", "C": "mine"}
