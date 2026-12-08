"""Tests for rotating the Polaris writer and reader principals."""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from phlo_polaris import rotation


class FakePolaris:
    """Polaris's token and reset endpoints, holding each principal's secret."""

    def __init__(self) -> None:
        self.secrets = {"root": "root-secret", "writer-id": "issued-secret"}
        self.names = {"phlo_writer": "writer-id"}

    def post(self, url, *, auth=None, headers=None, json=None, data=None, timeout=None):
        if url.endswith("/oauth/tokens"):
            client_id, secret = auth
            ok = self.secrets.get(client_id) == secret
            return SimpleNamespace(
                status_code=200 if ok else 401, json=lambda: {"access_token": f"t-{client_id}"}
            )
        if headers.get("Authorization") != "Bearer t-root":
            return SimpleNamespace(status_code=403)
        name = url.split("/principals/")[1].removesuffix("/reset")
        assert json["clientId"] == self.names[name]
        self.secrets[json["clientId"]] = json["clientSecret"]
        return SimpleNamespace(status_code=200)


@pytest.fixture
def polaris(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> FakePolaris:
    fake = FakePolaris()
    monkeypatch.setattr(rotation.requests, "post", fake.post)
    settings = SimpleNamespace(
        polaris_writer_client_id="phlo_writer",
        polaris_reader_client_id="phlo_reader",
        polaris_api_uri=lambda: "http://polaris:8181",
        oauth_token_uri=lambda: "http://polaris:8181/api/catalog/v1/oauth/tokens",
    )
    monkeypatch.setattr(rotation, "get_settings", lambda: settings)
    (tmp_path / ".phlo").mkdir()
    (tmp_path / ".phlo/polaris-principals.json").write_text(
        json.dumps({"phlo_writer": "writer-id:issued-secret"})
    )
    monkeypatch.setattr(
        "phlo.config.project_secrets.read_project_secrets",
        lambda _: {"POLARIS_ROOT_CREDENTIALS": "root:root-secret"},
    )
    return fake


def _context(root: Path, old: str, new: str) -> SimpleNamespace:
    return SimpleNamespace(
        name="POLARIS_WRITER_CLIENT_SECRET",
        old=old,
        new=new,
        root=root,
        values={"POLARIS_ROOT_CREDENTIALS": "root:root-secret"},
    )


def test_apply_resets_the_principal_and_saves_it(polaris: FakePolaris, tmp_path: Path) -> None:
    """Verify the principal takes the new secret under its client id, and the file follows."""
    context = _context(tmp_path, "generated-old", "generated-new")
    rotation.apply_principal_secret(context)
    assert polaris.secrets["writer-id"] == "generated-new"
    saved = json.loads((tmp_path / ".phlo/polaris-principals.json").read_text())
    assert saved == {"phlo_writer": "writer-id:generated-new"}
    assert (tmp_path / ".phlo/polaris-principals.json").stat().st_mode & 0o777 == 0o600
    rotation.verify_principal_secret(context)


def test_verify_fails_while_the_old_secret_works(polaris: FakePolaris, tmp_path: Path) -> None:
    """Verify a secret Polaris still accepts is reported, not passed."""
    rotation.apply_principal_secret(_context(tmp_path, "generated-old", "generated-new"))
    with pytest.raises(RuntimeError, match="still accepts the old"):
        rotation.verify_principal_secret(_context(tmp_path, "generated-new", "generated-new"))


def test_apply_needs_the_saved_principal(polaris: FakePolaris, tmp_path: Path) -> None:
    """Verify a principal the bootstrap never saved fails closed."""
    context = _context(tmp_path, "a", "b")
    context.name = "POLARIS_READER_CLIENT_SECRET"
    with pytest.raises(RuntimeError, match="no credentials for phlo_reader"):
        rotation.apply_principal_secret(context)
