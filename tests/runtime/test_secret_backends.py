"""Secrets held by an external secret manager, through the secret_backend capability."""

from __future__ import annotations

import os
import tarfile
from pathlib import Path
from typing import TYPE_CHECKING

import pytest
from click.testing import CliRunner

from phlo.capabilities.secrets import (
    SecretBackend,
    SecretBackendContext,
    SecretBackendError,
    SecretBackendUnavailableError,
)
from phlo.capabilities.specs import SecretBackendSpec
from phlo.config import project_secrets as store
from phlo.config.layout import SHARED_LAYOUT_MARKER

if TYPE_CHECKING:
    from collections.abc import Mapping


class MemoryBackend:
    """A versioned secret manager kept in memory, keyed by the configured path."""

    def __init__(self) -> None:
        self.versions: dict[str, list[dict[str, str]]] = {}
        self.signed_in = True
        self.contexts: list[SecretBackendContext] = []

    def _key(self, context: SecretBackendContext) -> str:
        return str(context.settings.get("path") or f"phlo/{context.project_name}")

    def _check(self) -> None:
        if not self.signed_in:
            raise SecretBackendUnavailableError("no token: sign in with `mem login`")

    def validate(self, context: SecretBackendContext) -> None:
        if "token" in context.settings:
            raise SecretBackendError("secrets.token must not be in phlo.yaml")

    def describe(self, context: SecretBackendContext) -> str:
        return f"memory {self._key(context)}"

    def read(self, context: SecretBackendContext) -> dict[str, str]:
        self._check()
        self.contexts.append(context)
        versions = self.versions.get(self._key(context)) or [{}]
        return dict(versions[-1])

    def write(self, context: SecretBackendContext, values: Mapping[str, str]) -> None:
        self._check()
        self.versions.setdefault(self._key(context), []).append(dict(values))

    def revision(self, context: SecretBackendContext) -> str | None:
        self._check()
        count = len(self.versions.get(self._key(context), []))
        return str(count) if count else None

    def read_revision(self, context: SecretBackendContext, revision: str) -> dict[str, str]:
        self._check()
        versions = self.versions.get(self._key(context), [])
        index = int(revision) - 1
        if not 0 <= index < len(versions):
            raise SecretBackendError(f"no version {revision}")
        return dict(versions[index])


@pytest.fixture
def backend(monkeypatch) -> MemoryBackend:
    instance = MemoryBackend()
    assert isinstance(instance, SecretBackend)
    monkeypatch.setattr(store, "_backends", {})
    monkeypatch.setattr(store, "_provider_cache", {})
    store.register_secret_backend("memory", instance)
    yield instance
    store.unregister_secret_backend("memory")


@pytest.fixture
def phlo_dir(tmp_path, monkeypatch) -> Path:
    phlo_dir = tmp_path / "project" / ".phlo"
    (phlo_dir / "secrets").mkdir(parents=True)
    (phlo_dir / "overrides").mkdir()
    (phlo_dir / ".gitignore").write_text(SHARED_LAYOUT_MARKER + "\n*\n")
    (phlo_dir.parent / "phlo.yaml").write_text("# my lakehouse\nname: demo\n")
    monkeypatch.setenv("SOPS_AGE_KEY_FILE", str(tmp_path / "home" / "keys.txt"))
    monkeypatch.setattr(store, "RUNTIME_SECRETS_PATH", tmp_path / "not-in-a-container.env")
    return phlo_dir


def _use(phlo_dir: Path, *args: str):
    from phlo.cli.commands.secrets import secrets_group

    cwd = Path.cwd()
    os.chdir(phlo_dir.parent)
    try:
        return CliRunner().invoke(secrets_group, list(args))
    finally:
        os.chdir(cwd)


def test_moving_plaintext_secrets_into_a_secret_manager_and_back(backend, phlo_dir):
    (phlo_dir / "secrets" / ".env").write_text("POSTGRES_PASSWORD=pw\nTOKEN=t\n")

    moved = _use(phlo_dir, "use", "memory", "--set", "path=team/demo")

    assert moved.exit_code == 0, moved.output
    assert "Moved the project's secrets into memory: memory team/demo" in moved.output
    assert not (phlo_dir / "secrets" / ".env").exists()
    config = (phlo_dir.parent / "phlo.yaml").read_text()
    assert config.startswith("# my lakehouse\nname: demo\n")
    assert "secrets:\n  provider: memory\n  path: team/demo\n" in config
    assert backend.versions["team/demo"] == [{"POSTGRES_PASSWORD": "pw", "TOKEN": "t"}]
    assert store.secrets_form(phlo_dir) == "provider"
    assert store.is_managed("provider")
    assert store.read_project_secrets(phlo_dir) == {"POSTGRES_PASSWORD": "pw", "TOKEN": "t"}
    assert backend.contexts[-1].project_name == "demo"
    assert "phlo.yaml secrets.provider" in _use(phlo_dir, "status").output

    back = _use(phlo_dir, "use", "file")

    assert back.exit_code == 0, back.output
    assert "secrets:" not in (phlo_dir.parent / "phlo.yaml").read_text()
    assert store.secrets_form(phlo_dir) == "plaintext"
    assert store.read_project_secrets(phlo_dir) == {"POSTGRES_PASSWORD": "pw", "TOKEN": "t"}


def test_encrypted_secrets_move_too_and_the_encrypted_file_goes(backend, phlo_dir):
    store.write_project_secrets(phlo_dir, {"A": "1"}, encrypt=True)
    assert store.secrets_form(phlo_dir) == "encrypted"

    store.move_to_provider(phlo_dir, "memory", {})

    assert not store.encrypted_secrets_path(phlo_dir).exists()
    assert backend.versions["phlo/demo"] == [{"A": "1"}]


def test_writes_go_to_the_manager_and_an_unchanged_set_is_not_written(backend, phlo_dir):
    (phlo_dir / "secrets" / ".env").write_text("A=1\n")
    store.move_to_provider(phlo_dir, "memory", {})

    store.update_project_secrets(phlo_dir, {"B": "2"})
    store.write_project_secrets(phlo_dir, {"A": "1", "B": "2"})

    assert backend.versions["phlo/demo"] == [{"A": "1"}, {"A": "1", "B": "2"}]
    assert store.project_env_values(phlo_dir) == {"A": "1", "B": "2"}


def test_a_location_holding_other_secrets_is_never_overwritten(backend, phlo_dir):
    backend.versions["phlo/demo"] = [{"A": "another project's"}]
    (phlo_dir / "secrets" / ".env").write_text("A=mine\n")

    with pytest.raises(store.ProjectSecretsError, match="phlo will not overwrite them"):
        store.move_to_provider(phlo_dir, "memory", {})

    assert (phlo_dir / "secrets" / ".env").read_text() == "A=mine\n"
    assert "secrets:" not in (phlo_dir.parent / "phlo.yaml").read_text()


def test_an_interrupted_move_refuses_to_run_until_it_is_finished(backend, phlo_dir):
    (phlo_dir / "secrets" / ".env").write_text("A=1\n")
    backend.versions["phlo/demo"] = [{"A": "1"}]
    (phlo_dir.parent / "phlo.yaml").write_text("name: demo\nsecrets:\n  provider: memory\n")

    with pytest.raises(store.ProjectSecretsError, match="`phlo secrets use memory` to finish"):
        store.read_project_secrets(phlo_dir)

    finished = _use(phlo_dir, "use", "memory")
    assert finished.exit_code == 0, finished.output
    assert store.read_project_secrets(phlo_dir) == {"A": "1"}
    assert backend.versions["phlo/demo"] == [{"A": "1"}]


def test_a_backend_that_is_not_installed_fails_closed_and_says_how_to_find_it(backend, phlo_dir):
    (phlo_dir.parent / "phlo.yaml").write_text("name: demo\nsecrets:\n  provider: nowhere\n")

    with pytest.raises(store.ProjectSecretsError, match="no installed package provides") as exc:
        store.read_project_secrets(phlo_dir)
    assert "phlo packages search nowhere" in str(exc.value)
    assert "memory" in str(exc.value)


def test_settings_the_backend_rejects_are_refused_before_anything_moves(backend, phlo_dir):
    (phlo_dir / "secrets" / ".env").write_text("A=1\n")

    result = _use(phlo_dir, "use", "memory", "--set", "token=s3cret")

    assert result.exit_code != 0
    assert "must not be in phlo.yaml" in result.output
    assert (phlo_dir / "secrets" / ".env").exists()
    assert backend.versions == {}


def test_without_a_credential_reads_fail_closed_and_settings_still_load(
    backend, phlo_dir, monkeypatch
):
    from pydantic import Field

    from phlo.config.base import BaseConfig

    class _Settings(BaseConfig):
        postgres_password: str = Field(default="")

    (phlo_dir / "secrets" / ".env").write_text("POSTGRES_PASSWORD=pw\n")
    store.move_to_provider(phlo_dir, "memory", {})
    monkeypatch.delenv("POSTGRES_PASSWORD", raising=False)
    assert _Settings(_project_root=phlo_dir.parent).postgres_password == "pw"

    backend.signed_in = False
    monkeypatch.setattr(store, "_provider_cache", {})

    with pytest.raises(store.SecretsUnavailableError, match="mem login"):
        store.read_project_secrets(phlo_dir)
    assert _Settings(_project_root=phlo_dir.parent).postgres_password == ""
    status = _use(phlo_dir, "status")
    assert status.exit_code == 0
    assert "This machine cannot read them: no token" in status.output

    def unreachable(context):
        raise SecretBackendError("cannot reach the manager")

    monkeypatch.setattr(backend, "read", unreachable)
    status = _use(phlo_dir, "status")
    assert status.exit_code == 0
    assert "This machine cannot read them: cannot reach the manager" in status.output


def test_inside_a_container_the_delivered_file_is_read_not_the_manager(
    backend, phlo_dir, monkeypatch, tmp_path
):
    (phlo_dir / "secrets" / ".env").write_text("A=1\n")
    store.move_to_provider(phlo_dir, "memory", {})
    delivered = tmp_path / "phlo-project-secrets.env"
    delivered.write_text("A=delivered\n")
    monkeypatch.setattr(store, "RUNTIME_SECRETS_PATH", delivered)
    backend.signed_in = False

    assert store.read_project_secrets(phlo_dir) == {"A": "delivered"}


def test_compose_gets_the_managers_secrets_and_a_change_recreates_services(
    backend, phlo_dir, monkeypatch
):
    from phlo.infrastructure import container_backend

    (phlo_dir / "docker-compose.yml").write_text("services: {}\n")
    (phlo_dir / "overrides" / ".env").write_text("PHLO_ENVIRONMENT=development\n")
    (phlo_dir / "secrets" / ".env").write_text("POSTGRES_PASSWORD=pw\n")
    store.move_to_provider(phlo_dir, "memory", {})
    monkeypatch.delenv("POSTGRES_PASSWORD", raising=False)
    monkeypatch.setattr(container_backend, "_exported_secrets", {})
    monkeypatch.setenv("PHLO_PROJECT_SECRETS", "")
    monkeypatch.setenv("PHLO_SECRETS_REVISION", "")

    container_backend._compose_base_cmd(binary="docker", phlo_dir=phlo_dir, project_name="demo")
    assert os.environ["POSTGRES_PASSWORD"] == "pw"
    assert os.environ["PHLO_PROJECT_SECRETS"] == "POSTGRES_PASSWORD=pw\n"
    first = os.environ["PHLO_SECRETS_REVISION"]

    store.update_project_secrets(phlo_dir, {"POSTGRES_PASSWORD": "rotated"})
    container_backend._compose_base_cmd(binary="docker", phlo_dir=phlo_dir, project_name="demo")
    assert os.environ["POSTGRES_PASSWORD"] == "rotated"
    assert os.environ["PHLO_SECRETS_REVISION"] != first
    monkeypatch.delenv("POSTGRES_PASSWORD")


def test_backup_records_the_version_and_restore_puts_it_back(backend, phlo_dir, tmp_path):
    from phlo.backup import project_files

    (phlo_dir / "secrets" / ".env").write_text("A=1\n")
    store.move_to_provider(phlo_dir, "memory", {})
    record = store.secrets_revision(phlo_dir)
    assert record == {"provider": "memory", "location": "memory: memory phlo/demo", "revision": "1"}
    source = tmp_path / "backup"
    source.mkdir()
    with tarfile.open(source / project_files.ARCHIVE_NAME, "w:gz"):
        pass
    evidence = {
        "paths": [{"path": ".phlo/secrets", "kind": "absent"}],
        "secrets_provider": record,
    }
    store.update_project_secrets(phlo_dir, {"A": "rotated"})

    assert project_files.unopenable_secrets(source, evidence, phlo_dir.parent) is None
    project_files.restore(phlo_dir.parent, source, evidence)

    assert store.read_project_secrets(phlo_dir) == {"A": "1"}
    assert backend.versions["phlo/demo"] == [{"A": "1"}, {"A": "rotated"}, {"A": "1"}]

    gone = {**record, "revision": "9"}
    problem = project_files.unopenable_secrets(
        source, {**evidence, "secrets_provider": gone}, phlo_dir.parent
    )
    assert problem is not None and "no version 9" in problem


def test_restore_refuses_a_local_secrets_backup_while_a_manager_holds_them(
    backend, phlo_dir, tmp_path
):
    from phlo.backup import project_files

    (phlo_dir / "secrets" / ".env").write_text("A=1\n")
    store.move_to_provider(phlo_dir, "memory", {})
    evidence = {"paths": [{"path": ".phlo/secrets", "kind": "dir"}]}

    problem = project_files.unopenable_secrets(tmp_path, evidence, phlo_dir.parent)

    assert problem is not None and "`phlo secrets use file` first" in problem


def test_encrypt_is_refused_while_a_manager_holds_the_secrets(backend, phlo_dir):
    (phlo_dir / "secrets" / ".env").write_text("A=1\n")
    store.move_to_provider(phlo_dir, "memory", {})

    with pytest.raises(store.ProjectSecretsError, match="secret manager"):
        store.encrypt_project_secrets(phlo_dir)


def test_entry_point_backends_are_found_by_name(phlo_dir, monkeypatch):

    monkeypatch.setattr(store, "_backends", {})
    instance = MemoryBackend()

    class _EntryPoint:
        def __init__(self, name, value):
            self.name = name
            self.value = value

        def load(self):
            return self.value

    def entry_points(group):
        if group != "phlo.secret_backends":
            return []
        return [
            _EntryPoint("viaentry", lambda: SecretBackendSpec(name="viaentry", provider=instance)),
            _EntryPoint("wrongname", lambda: SecretBackendSpec(name="other", provider=instance)),
            _EntryPoint("notabackend", object()),
        ]

    monkeypatch.setattr("phlo.installed_packages.entry_points", entry_points)
    assert store.secret_backend("viaentry") is instance
    assert store.secret_backend("viaentry") is instance  # remembered
    for name in ("wrongname", "notabackend"):
        with pytest.raises(store.ProjectSecretsError, match="does not give a secret backend"):
            store.secret_backend(name)


def test_an_invalid_secrets_block_is_reported_with_its_field(phlo_dir):
    (phlo_dir.parent / "phlo.yaml").write_text("secrets:\n  provider: Not Valid\n")

    with pytest.raises(store.ProjectSecretsError, match=r"secrets\.provider"):
        store.secrets_form(phlo_dir)


def test_a_changed_secret_reaches_new_containers_and_long_running_processes(
    backend, phlo_dir, monkeypatch
):
    from phlo.infrastructure.container_backend import DockerBackend

    (phlo_dir / "docker-compose.yml").write_text("services: {}\n")
    (phlo_dir / "secrets" / ".env").write_text("OTHER=x\n")
    said = _use(phlo_dir, "use", "memory", "--set", "path=team/demo")
    assert said.exit_code == 0, said.output
    named = _use(phlo_dir, "set", "HUNT_TOKEN", "--stdin")
    assert "Set HUNT_TOKEN in memory: memory team/demo." in named.output, named.output
    assert "HUNT_TOKEN" in store.read_project_secrets(phlo_dir)

    # Another process, such as `phlo services init`, writes to the same place.
    (kept,) = backend.versions.values()
    kept.append({"HUNT_TOKEN": "new"})
    monkeypatch.setenv("HUNT_TOKEN", "x")
    monkeypatch.delenv("HUNT_TOKEN")
    DockerBackend().compose_base_cmd(phlo_dir=phlo_dir, project_name="demo")
    assert os.environ["HUNT_TOKEN"] == "new"

    kept.append({"HUNT_TOKEN": "newer"})
    assert store.read_project_secrets(phlo_dir)["HUNT_TOKEN"] == "new"
    monkeypatch.setattr(store, "_PROVIDER_CACHE_SECONDS", -1.0)
    assert store.read_project_secrets(phlo_dir)["HUNT_TOKEN"] == "newer"
