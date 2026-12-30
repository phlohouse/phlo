"""Tests for rotating the Polaris writer and reader principals."""

from __future__ import annotations

import json
from types import SimpleNamespace
from typing import TYPE_CHECKING

import pytest

from phlo_polaris import rotation

if TYPE_CHECKING:
    from pathlib import Path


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


def test_apply_of_a_secret_polaris_already_has_only_saves_it(
    polaris: FakePolaris, tmp_path: Path
) -> None:
    """Verify undoing an interrupted run succeeds when Polaris already holds the value."""
    polaris.secrets["writer-id"] = "generated-new"
    rotation.apply_principal_secret(_context(tmp_path, "issued-secret", "generated-new"))
    saved = json.loads((tmp_path / ".phlo/polaris-principals.json").read_text())
    assert saved == {"phlo_writer": "writer-id:generated-new"}


def _root(old: str, new: str) -> SimpleNamespace:
    return SimpleNamespace(old=old, new=new)


def test_root_reset_moves_to_the_new_secret(polaris: FakePolaris) -> None:
    """Verify root is reset with the old credentials and only the new ones work after."""
    polaris.names["root"] = "root"
    rotation.apply_root_credentials(_root("root:root-secret", "root:fresh"))
    assert polaris.secrets["root"] == "fresh"
    # Applying again (undoing an interrupted run) changes nothing.
    rotation.apply_root_credentials(_root("root:root-secret", "root:fresh"))


def test_root_reset_needs_the_current_credentials(polaris: FakePolaris) -> None:
    """Verify a root secret Polaris does not accept fails closed."""
    with pytest.raises(RuntimeError, match="current root credentials"):
        rotation.apply_root_credentials(_root("root:wrong", "root:fresh"))


def test_root_verify_fails_while_the_old_secret_works(polaris: FakePolaris) -> None:
    """Verify an old root secret Polaris still accepts is reported."""
    with pytest.raises(RuntimeError, match="still accepts the old root"):
        rotation.verify_root_credentials(_root("root:root-secret", "root:root-secret"))
    with pytest.raises(RuntimeError, match="new root"):
        rotation.verify_root_credentials(_root("root:root-secret", "root:unknown"))


def test_root_credentials_need_an_id_and_secret() -> None:
    """Verify malformed root credentials are rejected before any request."""
    with pytest.raises(ValueError, match="client_id:client_secret"):
        rotation._split("no-separator")


def test_a_refused_reset_fails(polaris: FakePolaris, tmp_path: Path, monkeypatch) -> None:
    """Verify an HTTP refusal of a principal reset is reported."""
    real = polaris.post

    def refuse(url, **kwargs):
        if url.endswith("/reset"):
            return SimpleNamespace(status_code=403)
        return real(url, **kwargs)

    monkeypatch.setattr(rotation.requests, "post", refuse)
    with pytest.raises(RuntimeError, match="refused to reset the phlo_writer"):
        rotation.apply_principal_secret(_context(tmp_path, "a", "b"))
    polaris.names["root"] = "root"
    with pytest.raises(RuntimeError, match="refused to reset the root"):
        rotation.apply_root_credentials(_root("root:root-secret", "root:fresh"))


def test_root_token_falls_back_to_the_replaced_root(
    polaris: FakePolaris, tmp_path: Path, monkeypatch
) -> None:
    """Verify principals are reset even when root was rotated in the same run."""
    from phlo.config.project_secrets import ROTATION_PREVIOUS_PREFIX

    monkeypatch.setattr(
        "phlo.config.project_secrets.read_project_secrets",
        lambda _: {
            "POLARIS_ROOT_CREDENTIALS": "root:not-yet",
            ROTATION_PREVIOUS_PREFIX + "POLARIS_ROOT_CREDENTIALS": "root:root-secret",
        },
    )
    context = _context(tmp_path, "a", "b")
    context.values = {"POLARIS_ROOT_CREDENTIALS": "root:not-yet"}
    rotation.apply_principal_secret(context)
    polaris.secrets["root"] = "gone"
    with pytest.raises(RuntimeError, match="root credentials"):
        rotation.apply_principal_secret(_context(tmp_path, "b", "c"))


def test_missing_or_unknown_principals_fail_closed(polaris: FakePolaris, tmp_path: Path) -> None:
    """Verify an unknown secret, a missing file or a stale file is reported."""
    context = _context(tmp_path, "a", "b")
    context.name = "POLARIS_ROOT_CREDENTIALS"
    with pytest.raises(ValueError, match="not a Polaris principal"):
        rotation.apply_principal_secret(context)
    with pytest.raises(RuntimeError, match="does not hold the new"):
        rotation.verify_principal_secret(_context(tmp_path, "a", "b"))
    (tmp_path / ".phlo/polaris-principals.json").unlink()
    with pytest.raises(RuntimeError, match="is missing"):
        rotation.apply_principal_secret(_context(tmp_path, "a", "b"))


def test_apply_fails_while_the_replaced_issued_secret_works(
    polaris: FakePolaris, tmp_path: Path, monkeypatch
) -> None:
    """Verify the secret Polaris issued must stop working, not just context.old."""
    # Not yet changed; then root, the new secret and the replaced one all work.
    answers = iter([None, "t-root", "t-new", "t-old"])
    monkeypatch.setattr(rotation, "_token", lambda _credentials: next(answers))
    with pytest.raises(RuntimeError, match="still accepts the replaced phlo_writer"):
        rotation.apply_principal_secret(_context(tmp_path, "generated-old", "generated-new"))
