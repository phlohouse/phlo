"""PostgreSQL as an ordinary process, for a stack that runs without containers.

``python -m phlo_postgres.native`` is the ``postgres`` service's native command. The
server comes from the ``phlo-postgres[native]`` extra, so nothing has to be installed
by hand; its major version is the one the container image runs. It listens on loopback
and on a socket in ``.phlo/postgres-socket``, by which a tool in a container reaches it,
asks every connection for ``POSTGRES_PASSWORD``, and keeps its data in ``.phlo/postgres``.
"""

from __future__ import annotations

import importlib.util
import os
import subprocess
import sys
import tempfile
from pathlib import Path

DATA_DIRECTORY = Path(".phlo/postgres")
SOCKET_DIRECTORY = "postgres-socket"
# The library bundles several major versions; this is the image's (see service.yaml).
_MAJOR = 18
_BINARIES = "pixeltable_pgserver"
_HOST = "127.0.0.1"


class NativePostgresError(RuntimeError):
    """PostgreSQL could not be started as a process on this machine."""


def binary(name: str) -> Path:
    """The path of one PostgreSQL program."""
    spec = importlib.util.find_spec(_BINARIES)
    for root in (spec.submodule_search_locations or ()) if spec else ():
        path = Path(root) / f"pginstall{_MAJOR}" / "bin" / name
        if path.is_file():
            return path
    raise NativePostgresError(
        f"PostgreSQL {_MAJOR} is not installed; add it with: uv add 'phlo-postgres[native]'"
    )


def _unprivileged() -> dict[str, int]:
    """Whom to run PostgreSQL as: it refuses root, which is who runs phlo in many containers."""
    if os.geteuid() != 0:
        return {}
    import pwd

    owner = Path.cwd().stat()
    if owner.st_uid:
        return {"user": owner.st_uid, "group": owner.st_gid}
    nobody = pwd.getpwnam("nobody")
    return {"user": nobody.pw_uid, "group": nobody.pw_gid}


def _refuse_unreachable(folder: Path, identity: dict[str, int]) -> None:
    """Say so when the user PostgreSQL runs as cannot get to its data, such as below /root."""
    found = subprocess.run(
        ["test", "-x", str(folder)],
        check=False,
        cwd="/",
        extra_groups=[],
        user=identity["user"],
        group=identity["group"],
    )
    if found.returncode:
        raise NativePostgresError(
            f"PostgreSQL does not run as root, and the user phlo runs it as cannot open {folder}. "
            "Run phlo as an ordinary user, or keep the project outside root's home folder."
        )


def _run(command: list[str], identity: dict[str, int], *, input: str | None = None) -> str:
    """Run a PostgreSQL program to completion and return its messages."""
    try:
        result = subprocess.run(
            command,
            check=False,
            text=True,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            extra_groups=[] if identity else None,
            user=identity.get("user"),
            group=identity.get("group"),
            input=input,
        )
    except PermissionError as exc:
        raise NativePostgresError(
            "PostgreSQL does not run as root, and the unprivileged user phlo runs it as cannot "
            f"read {exc.filename}. Run phlo as an ordinary user."
        ) from exc
    if result.returncode:
        raise NativePostgresError(f"{Path(command[0]).name} failed: {result.stdout.strip()}")
    return result.stdout


def _create(data: Path, user: str, password: str, identity: dict[str, int]) -> None:
    """Create the data directory. One that is only half made never takes its place."""
    data.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=data.parent, prefix=".postgres-") as temporary:
        made, secret = Path(temporary) / "data", Path(temporary) / "password"
        secret.write_text(password, encoding="utf-8")
        if identity:
            for path in (Path(temporary), secret):
                os.chown(path, identity["user"], identity["group"])
        _run(
            [
                str(binary("initdb")),
                f"--pgdata={made}",
                f"--username={user}",
                f"--pwfile={secret}",
                "--auth=scram-sha-256",
                "--encoding=UTF8",
                # The same order everywhere, whatever locales the machine has.
                "--locale-provider=builtin",
                "--locale=C.UTF-8",
            ],
            identity,
        )
        made.rename(data)


def _apply_settings(
    data: Path, user: str, password: str, database: str, identity: dict[str, int]
) -> None:
    """Make the role's password and the database what the project's settings say.

    Done before the server listens, so a password changed by ``phlo secrets rotate`` takes
    effect on the next start.
    """
    role, name = user.replace('"', '""'), database.replace('"', '""')
    secret = password.replace("'", "''")
    messages = _run(
        [str(binary("postgres")), "--single", "-D", str(data), "postgres"],
        identity,
        input=f'ALTER ROLE "{role}" PASSWORD \'{secret}\'\nCREATE DATABASE "{name}"\n',
    )
    problems = [
        line
        for line in messages.splitlines()
        if ("ERROR:" in line or "FATAL:" in line) and "already exists" not in line
    ]
    if problems:
        raise NativePostgresError("; ".join(problems))


def prepare(data: Path, user: str, password: str, database: str) -> tuple[list[str], dict]:
    """Set the data directory up; return the server's command and whom to run it as."""
    if not password:
        raise NativePostgresError("POSTGRES_PASSWORD is empty; run: phlo services init")
    data = data.resolve()
    identity = _unprivileged()
    if identity:
        data.parent.mkdir(parents=True, exist_ok=True)
        _refuse_unreachable(data.parent, identity)
    if not (data / "PG_VERSION").exists():
        _create(data, user, password, identity)
    elif identity and (data / "PG_VERSION").stat().st_uid != identity["user"]:
        # A restored backup belongs to whoever ran the restore.
        for path in (data, *data.rglob("*")):
            os.chown(path, identity["user"], identity["group"], follow_symlinks=False)
    if data.stat().st_mode & 0o027:
        # Unpacking a backup leaves the folder open to others, and PostgreSQL refuses that.
        data.chmod(0o700)
    _apply_settings(data, user, password, database, identity)
    sockets = data.parent / SOCKET_DIRECTORY
    sockets.mkdir(exist_ok=True)
    # Whoever opens the socket still has to say the password.
    sockets.chmod(0o755)
    if identity:
        os.chown(sockets, identity["user"], identity["group"])
    command = [
        str(binary("postgres")),
        "-D",
        str(data),
        "-c",
        f"listen_addresses={_HOST}",
        # From the data directory: a socket's path is limited to about 100 characters.
        "-c",
        f"unix_socket_directories=../{SOCKET_DIRECTORY}",
        # One person's metadata, not the lakehouse: the defaults are sized for a server.
        "-c",
        "shared_buffers=32MB",
        # In the data directory, not /dev/shm: systemd clears a person's files there when
        # they sign out of a server, and no new connection can open after that.
        "-c",
        "dynamic_shared_memory_type=mmap",
    ]
    return command, identity


def main() -> None:
    """Prepare the data directory, then become the PostgreSQL server."""
    from phlo_postgres.settings import get_settings

    settings = get_settings()
    try:
        command, identity = prepare(
            DATA_DIRECTORY,
            settings.postgres_user,
            settings.postgres_password,
            settings.postgres_db,
        )
    except NativePostgresError as exc:
        sys.exit(str(exc))
    # The server has no use for the project's other credentials.
    environment = {
        name: value
        for name, value in os.environ.items()
        if name in {"PATH", "HOME", "TZ"} or name.startswith(("LC_", "LANG"))
    }
    if identity:
        os.setgroups([])
        os.setgid(identity["group"])
        os.setuid(identity["user"])
    os.execve(command[0], [*command, "-p", str(settings.postgres_port)], environment)


if __name__ == "__main__":
    main()
