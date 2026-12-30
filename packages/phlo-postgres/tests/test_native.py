"""PostgreSQL as an ordinary process (``python -m phlo_postgres.native``).

The tests that start a real server need the ``native`` extra, which the workspace does
not install; the ``phlo-dbos`` live test runs the same thing in a whole project.
"""

from __future__ import annotations

import importlib.util
import os
import subprocess
import sys
import time
from contextlib import contextmanager
from pathlib import Path
from types import SimpleNamespace
from typing import TYPE_CHECKING

import psycopg2
import pytest
from phlo_testing.live import free_port

from phlo_postgres import native

if TYPE_CHECKING:
    from collections.abc import Iterator

needs_server = pytest.mark.skipif(
    importlib.util.find_spec("pixeltable_pgserver") is None,
    reason="needs the phlo-postgres[native] extra",
)


@contextmanager
def _served(folder: Path, password: str, port: int) -> Iterator[None]:
    environment = {
        **os.environ,
        "POSTGRES_USER": "phlo",
        "POSTGRES_PASSWORD": password,
        "POSTGRES_DB": "phlo",
        "POSTGRES_PORT": str(port),
    }
    server = subprocess.Popen(
        [sys.executable, "-m", "phlo_postgres.native"],
        cwd=folder,
        env=environment,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    try:
        yield
    finally:
        server.terminate()
        assert server.wait(30) == 0


def _connect(password: str, port: int):
    deadline = time.monotonic() + 30
    while True:
        try:
            return psycopg2.connect(
                host="127.0.0.1", port=port, user="phlo", password=password, dbname="phlo"
            )
        except psycopg2.OperationalError as exc:
            if "authentication" in str(exc) or time.monotonic() > deadline:
                raise
            time.sleep(0.2)


@pytest.fixture
def folder(tmp_path: Path) -> Path:
    """A project folder that others may open: PostgreSQL does not run as root."""
    for path in (tmp_path, *tmp_path.parents):
        mode = path.stat().st_mode
        if mode & 0o001:  # The system's own temporary folder is open already.
            break
        path.chmod(mode | 0o011)
    return tmp_path


@needs_server
def test_data_outlives_the_server_and_a_new_password_replaces_the_old_one(folder: Path) -> None:
    port = free_port()
    with _served(folder, "first'one", port):
        connection = _connect("first'one", port)
        with connection, connection.cursor() as cursor:
            cursor.execute("create table kept as select 42 as value")
        connection.close()
    with _served(folder, "second", port):
        connection = _connect("second", port)
        with connection.cursor() as cursor:
            cursor.execute("select value from kept")
            assert cursor.fetchone() == (42,)
            # systemd empties a person's /dev/shm when they sign out of a server.
            cursor.execute("show dynamic_shared_memory_type")
            assert cursor.fetchone() == ("mmap",)
        connection.close()
        # By this a tool in a container reaches the server.
        assert (folder / ".phlo" / native.SOCKET_DIRECTORY / f".s.PGSQL.{port}").exists()
        with pytest.raises(psycopg2.OperationalError, match="authentication"):
            _connect("first'one", port)


@needs_server
@pytest.mark.skipif(
    os.name == "nt" or os.geteuid() != 0, reason="only root runs it as another user"
)
def test_a_restored_folder_of_root_is_given_to_the_server_again(folder: Path) -> None:
    port = free_port()
    with _served(folder, "first", port):
        _connect("first", port).close()
    data = folder / native.DATA_DIRECTORY
    for path in (data, *data.rglob("*")):
        os.chown(path, 0, 0)
    with _served(folder, "first", port):
        _connect("first", port).close()


def test_an_empty_password_is_refused(tmp_path: Path) -> None:
    with pytest.raises(native.NativePostgresError, match="POSTGRES_PASSWORD is empty"):
        native.prepare(tmp_path / "postgres", "phlo", "", "phlo")


def test_a_missing_server_says_what_to_install(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(native.importlib.util, "find_spec", lambda _name: None)
    with pytest.raises(native.NativePostgresError, match=r"phlo-postgres\[native\]"):
        native.binary("postgres")


@pytest.mark.skipif(
    os.name == "nt" or os.geteuid() != 0, reason="only root runs it as another user"
)
def test_a_folder_only_root_can_open_is_refused_by_name(tmp_path: Path) -> None:
    private = tmp_path / "private"
    private.mkdir(mode=0o700)
    with pytest.raises(native.NativePostgresError, match="outside root's home folder"):
        native._refuse_unreachable(private, {"user": 65534, "group": 65534})


def test_programs_come_from_the_folder_of_the_images_version(tmp_path, monkeypatch) -> None:
    found = SimpleNamespace(submodule_search_locations=[str(tmp_path)])
    monkeypatch.setattr(native.importlib.util, "find_spec", lambda _name: found)
    with pytest.raises(native.NativePostgresError, match=r"phlo-postgres\[native\]"):
        native.binary("initdb")
    program = tmp_path / f"pginstall{native._MAJOR}" / "bin" / "initdb"
    program.parent.mkdir(parents=True)
    program.touch()
    assert native.binary("initdb") == program


def test_a_program_that_fails_says_what_it_printed() -> None:
    command = [sys.executable, "-c", "print('disk is full'); raise SystemExit(1)"]
    with pytest.raises(native.NativePostgresError, match="failed: disk is full"):
        native._run(command, {})


def test_a_database_that_exists_already_is_no_problem(tmp_path, monkeypatch) -> None:
    said = 'ERROR:  database "phlo" already exists\n'
    asked: list[str] = []

    def run(_command, _identity, *, input):
        asked.append(input)
        return said

    monkeypatch.setattr(native, "binary", lambda name: Path(name))
    monkeypatch.setattr(native, "_run", run)
    native._apply_settings(tmp_path, 'ph"lo', "it's", "phlo", {})
    assert asked == ['ALTER ROLE "ph""lo" PASSWORD \'it\'\'s\'\nCREATE DATABASE "phlo"\n']

    said += 'FATAL:  role "phlo" does not exist\n'
    with pytest.raises(native.NativePostgresError, match='^FATAL:  role "phlo" does not exist$'):
        native._apply_settings(tmp_path, "phlo", "secret", "phlo", {})


def test_a_server_without_a_password_is_refused(tmp_path) -> None:
    with pytest.raises(native.NativePostgresError, match="POSTGRES_PASSWORD is empty"):
        native.prepare(tmp_path / "data", "phlo", "", "phlo")


def test_a_restored_folder_is_closed_to_others_again(tmp_path, monkeypatch) -> None:
    data = tmp_path / "postgres"
    data.mkdir()
    (data / "PG_VERSION").write_text("18")
    monkeypatch.setattr(native, "_unprivileged", dict)
    monkeypatch.setattr(native, "_apply_settings", lambda *_args: None)
    monkeypatch.setattr(native, "binary", lambda name: Path(name))
    for before, after in ((0o755, 0o700), (0o750, 0o750)):
        data.chmod(before)
        native.prepare(data, "phlo", "secret", "phlo")
        assert data.stat().st_mode & 0o777 == after
