"""Which credentials host-side commands use for the project's object store."""

from __future__ import annotations

from typing import Any

import pytest

from phlo.config.secrets import MissingSecretError
from phlo.plugins import object_store


class _Store:
    def __init__(self, connection: dict[str, Any] | Exception) -> None:
        self.connection = connection

    def to_sling_connection(self) -> dict[str, Any]:
        if isinstance(self.connection, Exception):
            raise self.connection
        return self.connection


@pytest.fixture
def cloud_login(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("AWS_ACCESS_KEY_ID", "AKIA-MINE")
    monkeypatch.setattr(object_store, "inside_container", lambda: False)
    store = _Store({"access_key_id": "minio", "secret_access_key": "generated"})
    monkeypatch.setattr(object_store, "_resolved_provider", lambda: store)


@pytest.mark.usefixtures("cloud_login")
def test_a_cloud_login_in_the_shell_is_not_the_projects_key() -> None:
    assert object_store.project_credentials("AKIA-MINE", "mine") == ("minio", "generated")


@pytest.mark.usefixtures("cloud_login")
def test_a_key_set_for_the_project_is_kept() -> None:
    assert object_store.project_credentials("chosen", "secret") == ("chosen", "secret")


@pytest.mark.usefixtures("cloud_login")
def test_a_container_keeps_the_key_the_stack_gave_it(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(object_store, "inside_container", lambda: True)

    assert object_store.project_credentials("AKIA-MINE", "mine") == ("AKIA-MINE", "mine")


@pytest.mark.usefixtures("cloud_login")
@pytest.mark.parametrize("provider", [None, _Store(MissingSecretError("S3_SECRET_ACCESS_KEY"))])
def test_a_store_without_its_own_key_uses_the_login(
    monkeypatch: pytest.MonkeyPatch, provider: _Store | None
) -> None:
    monkeypatch.setattr(object_store, "_resolved_provider", lambda: provider)

    assert object_store.project_credentials("AKIA-MINE", "mine") == ("AKIA-MINE", "mine")
