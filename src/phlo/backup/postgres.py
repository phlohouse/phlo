"""Logical PostgreSQL backup and restore of every database in the stack.

Dumps run with the server's own client tools inside the running ``postgres``
container: roles and their password hashes (``pg_dumpall --globals-only``)
plus one custom-format ``pg_dump`` per database. That includes the Nessie
catalogue, Dagster run storage, the API's state and any database a plugin
created. Restore drops and recreates each database from its dump, so it does
not depend on any phlo schema version.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Generator
from contextlib import contextmanager
from typing import TYPE_CHECKING, Any

from phlo.backup.stack import POSTGRES_SERVICE, ComposeStack

if TYPE_CHECKING:
    from pathlib import Path

GLOBALS_FILE = "globals.sql"
_MAINTENANCE_DB = "template1"
_SKIP_DATABASES = frozenset({"template0", "template1"})
_CREATE_ROLE = re.compile(r'^CREATE ROLE ("(?:[^"]|"")+"|[A-Za-z_][A-Za-z0-9_$]*);$')

_ROW_COUNT_SQL = r"""
SELECT format(
  'SELECT %L, count(*) FROM %I.%I',
  schemaname || '.' || tablename, schemaname, tablename
)
FROM pg_tables
WHERE schemaname NOT IN ('pg_catalog', 'information_schema')
ORDER BY schemaname, tablename
\gexec
"""
# One transaction that keeps what it sees at its start, until its session ends.
_SNAPSHOT_SQL = """
SET idle_in_transaction_session_timeout = 0;
SET statement_timeout = 0;
BEGIN ISOLATION LEVEL REPEATABLE READ READ ONLY;
SELECT pg_export_snapshot();
"""
_COUNTED = "phlo: every table is counted"

Progress = Callable[[str], None]


def image_major(image: str | None) -> int | None:
    """The PostgreSQL major version an image reference names, or None if unknown.

    ``postgres:18.4-alpine3.24@sha256:...`` is 18. A reference without a
    numeric tag (``latest``, a digest only) cannot be told apart, so callers
    treat None as "might be a different major".
    """
    if not image:
        return None
    reference = image.split("@", 1)[0]
    name, _, tag = reference.rpartition(":")
    if not name or "/" in tag:
        return None
    match = re.match(r"(\d+)(?:[.\-]|$)", tag)
    return int(match.group(1)) if match else None


def data_volumes(stack: ComposeStack) -> dict[str, str]:
    """PostgreSQL's named data volumes (Compose key -> engine name)."""
    model = stack.model()
    service = model.services.get(POSTGRES_SERVICE)
    keys = {mount.source for mount in (service.mounts if service else ()) if mount.type == "volume"}
    return {key: model.volumes[key] for key in sorted(keys) if key in model.volumes}


def superuser(stack: ComposeStack) -> str:
    """Return the bootstrap superuser Compose resolved for the postgres service."""
    service = stack.model().services.get(POSTGRES_SERVICE)
    if service is None:
        raise RuntimeError("the project's Compose files define no postgres service")
    return service.environment.get("POSTGRES_USER") or "postgres"


def _psql(stack: ComposeStack, database: str, sql: str, *, tuples: bool = True) -> str:
    args = ["psql", "-X", "-v", "ON_ERROR_STOP=1", "-U", superuser(stack), "-d", database]
    if tuples:
        args += ["-A", "-t", "-F", "\t"]
    return stack.exec(POSTGRES_SERVICE, args, stdin=sql.encode()).decode()


def list_databases(stack: ComposeStack) -> list[str]:
    """Return every non-template database, sorted."""
    output = _psql(
        stack,
        _MAINTENANCE_DB,
        "SELECT datname FROM pg_database WHERE datallowconn AND NOT datistemplate "
        "ORDER BY datname;",
    )
    return [name for name in output.splitlines() if name and name not in _SKIP_DATABASES]


def row_counts(stack: ComposeStack, database: str) -> dict[str, int]:
    """Return the exact row count of every user table in ``database``."""
    return _counts(_psql(stack, database, _ROW_COUNT_SQL).splitlines())


@contextmanager
def _snapshot(stack: ComposeStack, database: str) -> Generator[tuple[str, dict[str, int]]]:
    """Hold one moment of ``database``: its snapshot id, and the rows its tables have then.

    Services may write while the backup runs. A dump that is given the id sees
    exactly the counted rows, for as long as this block lasts.
    """
    args = ["psql", "-X", "-q", "-A", "-t", "-F", "\t", "-v", "ON_ERROR_STOP=1"]
    with stack.session(
        POSTGRES_SERVICE, [*args, "-U", superuser(stack), "-d", database]
    ) as session:
        session.send(f"{_SNAPSHOT_SQL}{_ROW_COUNT_SQL}\\echo {_COUNTED}\n")
        snapshot, *lines = session.read_until(_COUNTED)
        yield snapshot, _counts(lines)


def _counts(lines: list[str]) -> dict[str, int]:
    counts: dict[str, int] = {}
    for line in lines:
        if "\t" in line:
            table, count = line.rsplit("\t", 1)
            counts[table] = int(count)
    return dict(sorted(counts.items()))


def server_version(stack: ComposeStack) -> str:
    """Return the server's ``server_version`` setting."""
    return _psql(stack, _MAINTENANCE_DB, "SHOW server_version;").strip()


def dump(stack: ComposeStack, destination: Path, progress: Progress) -> dict[str, Any]:
    """Dump roles and every database into ``destination``; return the evidence."""
    destination.mkdir(parents=True, exist_ok=True)
    user = superuser(stack)
    with (destination / GLOBALS_FILE).open("wb") as handle:
        stack.exec(
            POSTGRES_SERVICE,
            ["pg_dumpall", "-U", user, "--globals-only", "--no-tablespaces"],
            stdout=handle,
        )
    databases: dict[str, dict[str, Any]] = {}
    for database in list_databases(stack):
        progress(f"Dumping database {database}")
        with (
            _snapshot(stack, database) as (snapshot, rows),
            (destination / f"{database}.dump").open("wb") as handle,
        ):
            stack.exec(
                POSTGRES_SERVICE,
                [
                    "pg_dump",
                    "-U",
                    user,
                    "-Fc",
                    "--create",
                    f"--snapshot={snapshot}",
                    "-d",
                    database,
                ],
                stdout=handle,
            )
        databases[database] = {"file": f"{database}.dump", "rows": rows}
    return {
        "server_version": server_version(stack),
        "superuser": user,
        "globals": GLOBALS_FILE,
        "databases": databases,
    }


def _idempotent_globals(sql: str, bootstrap: str) -> str:
    """Make role creation repeatable; ALTER ROLE lines then set exact attributes.

    The bootstrap superuser already exists in every Postgres container, and a
    restore into a non-empty server meets roles that setup jobs created, so a
    plain ``CREATE ROLE`` would abort the replay.
    """
    lines = []
    for line in sql.splitlines():
        match = _CREATE_ROLE.match(line.strip())
        if match:
            role = match.group(1)
            if role.strip('"') == bootstrap:
                continue
            line = (
                "DO $phlo$ BEGIN CREATE ROLE "
                + role
                + "; EXCEPTION WHEN duplicate_object THEN NULL; END $phlo$;"
            )
        lines.append(line)
    return "\n".join(lines) + "\n"


def _quote_ident(name: str) -> str:
    return '"' + name.replace('"', '""') + '"'


def restore(
    stack: ComposeStack,
    source: Path,
    evidence: dict[str, Any],
    progress: Progress,
) -> dict[str, Any]:
    """Make the server hold exactly the backed-up roles' state and databases."""
    user = superuser(stack)
    globals_sql = (source / GLOBALS_FILE).read_text(encoding="utf-8")
    progress("Restoring roles")
    _psql(stack, _MAINTENANCE_DB, _idempotent_globals(globals_sql, user), tuples=False)

    wanted = dict(evidence.get("databases") or {})
    for database in list_databases(stack):
        progress(f"Dropping database {database}")
        _psql(
            stack,
            _MAINTENANCE_DB,
            f"DROP DATABASE IF EXISTS {_quote_ident(database)} WITH (FORCE);",
            tuples=False,
        )
    restored: dict[str, dict[str, int]] = {}
    for database, record in sorted(wanted.items()):
        progress(f"Restoring database {database}")
        dump_path = source / str(record["file"])
        with dump_path.open("rb") as handle:
            stack.exec(
                POSTGRES_SERVICE,
                ["pg_restore", "-U", user, "--create", "--exit-on-error", "-d", _MAINTENANCE_DB],
                stdin=handle,
            )
        restored[database] = row_counts(stack, database)
    return {"databases": restored}


def use_configured_password(stack: ComposeStack) -> None:
    """Give the superuser the password that the service is configured with now.

    Restoring roles brings back the password of the backup. That one is no longer
    configured when the secret manager has a newer one.
    """
    name = superuser(stack)
    script = (
        'if [ -n "${POSTGRES_PASSWORD_FILE:-}" ]; then value=$(cat "$POSTGRES_PASSWORD_FILE"); '
        "else value=$POSTGRES_PASSWORD; fi; "
        'exec psql -X -v ON_ERROR_STOP=1 -v value="$value" -v name="$1" -U "$1" -d "$2"'
    )
    stack.exec(
        POSTGRES_SERVICE,
        ["sh", "-c", script, "sh", name, _MAINTENANCE_DB],
        stdin=b"ALTER ROLE :\"name\" PASSWORD :'value';\n",
    )


def reconcile(evidence: dict[str, Any], restored: dict[str, Any]) -> list[str]:
    """Compare per-table row counts; return human-readable mismatches."""
    problems: list[str] = []
    expected = dict(evidence.get("databases") or {})
    actual = dict(restored.get("databases") or {})
    for database, record in sorted(expected.items()):
        if database not in actual:
            problems.append(f"database {database} was not restored")
            continue
        if dict(record.get("rows") or {}) != actual[database]:
            problems.append(f"database {database} row counts differ from the backup")
    for database in sorted(set(actual) - set(expected)):
        problems.append(f"database {database} exists but is not in the backup")
    return problems
