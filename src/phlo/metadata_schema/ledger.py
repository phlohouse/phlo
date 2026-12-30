"""Versioned, forward-only migrations for the tables phlo keeps in Postgres.

phlo's services keep their own state (run evidence, incidents, operation
controls, lineage, settings and so on) in the stack's Postgres database. Each
owner declares that state as a :class:`SchemaComponent`: an ordered list of
numbered SQL :class:`Step` objects. One ledger table,
``phlo.metadata_schema_migrations``, records every step applied to a database
with the checksum of the SQL it ran.

Two kinds of step exist:

- **Online** steps are additive and safe while the stack is serving.
  :func:`ensure_current` applies them when a store first connects, so a fresh
  lakehouse needs no separate migration command. Steps written before the
  ledger existed must stay idempotent, because a database from that time has
  no ledger rows to say they already ran.
- **Offline** steps rewrite data or constraints that running writers rely on.
  They only run through ``python -m phlo.metadata_schema --apply``, which
  ``phlo upgrade apply`` runs while every writer is stopped and after a backup.
  An offline step carries a ``ready`` check. When the schema already
  satisfies it, startup records it without running it. A new database (no
  ledger rows and none of the component's tables) runs it, because it has no
  data or writers to protect. Otherwise startup refuses with
  :class:`MigrationRequired` instead of serving against the old shape.

Everything fails closed: a database migrated by a newer phlo (a version this
code does not know), a step whose recorded checksum differs from the shipped
SQL, or a gap in the recorded versions all raise :class:`SchemaStateError`.
There are no down migrations; going back is ``phlo upgrade rollback``, which
restores the pre-upgrade backup.
"""

from __future__ import annotations

import hashlib
import threading
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Any

from phlo.installed_packages import entry_points

if TYPE_CHECKING:
    from collections.abc import Callable, Iterable, Sequence

ENTRY_POINT_GROUP = "phlo.metadata_schema"
LEDGER = "phlo.metadata_schema_migrations"
_LOCK_KEY = 1126_0071  # one lock for every component: steps may cross tables

_LEDGER_DDL = f"""
CREATE SCHEMA IF NOT EXISTS phlo;
CREATE TABLE IF NOT EXISTS {LEDGER} (
    component TEXT NOT NULL,
    version INTEGER NOT NULL CHECK (version > 0),
    name TEXT NOT NULL,
    checksum TEXT NOT NULL,
    mode TEXT NOT NULL CHECK (mode IN ('applied', 'adopted')),
    applied_by TEXT NOT NULL,
    applied_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (component, version)
);
"""


class SchemaStateError(RuntimeError):
    """The database's recorded schema is not one this code can serve or migrate."""


class MigrationRequired(SchemaStateError):
    """An offline step is pending; it runs only with writers stopped."""

    def __init__(self, component: str, step: Step) -> None:
        super().__init__(
            f"{component} migration {step.version} ({step.name}) must run with writers "
            "stopped. Run `phlo upgrade apply`, or `phlo migrate database apply` when "
            "the packages are already upgraded."
        )
        self.component = component
        self.step = step


@dataclass(frozen=True, slots=True)
class Step:
    """One numbered schema change.

    ``sql`` is the exact text executed; its SHA-256 is recorded and must never
    change once released. ``ready`` (required for offline steps) answers, with
    a cursor inside the migration transaction, whether the database already has
    the shape this step produces.
    """

    version: int
    name: str
    sql: str
    offline: bool = False
    ready: Callable[[Any], bool] | None = field(default=None, compare=False)

    def __post_init__(self) -> None:
        if self.version < 1 or not self.name or not self.sql.strip():
            raise ValueError("a schema step needs a positive version, a name and SQL")
        if self.offline and self.ready is None:
            raise ValueError(f"offline step {self.version} ({self.name}) needs a ready check")

    @property
    def checksum(self) -> str:
        return hashlib.sha256(self.sql.encode("utf-8")).hexdigest()


@dataclass(frozen=True, slots=True)
class SchemaComponent:
    """The ordered steps one owner applies to the metadata database.

    ``existing`` answers whether a database with no ledger rows for this
    component still holds its tables from a release before the ledger. Only a
    database that holds neither is new, and only a new database runs offline
    steps at startup: it has no data or writers to protect.
    """

    name: str
    steps: tuple[Step, ...]
    existing: Callable[[Any], bool] | None = field(default=None, compare=False)

    def __post_init__(self) -> None:
        if not self.name or not self.steps:
            raise ValueError("a schema component needs a name and at least one step")
        versions = [step.version for step in self.steps]
        if versions != list(range(1, len(versions) + 1)):
            raise ValueError(f"{self.name} steps must be numbered 1..n in order, got {versions}")

    @property
    def head(self) -> int:
        return self.steps[-1].version


def tables_exist(*names: str) -> Callable[[Any], bool]:
    """An ``existing`` check: does any of these (schema-qualified) tables exist?"""

    def check(cursor: Any) -> bool:
        cursor.execute(
            "SELECT bool_or(to_regclass(name) IS NOT NULL) FROM unnest(%s) AS name", (list(names),)
        )
        return bool(cursor.fetchone()[0])

    return check


def sql_step(
    package_file: str,
    version: int,
    filename: str,
    *,
    offline: bool = False,
    ready: Callable[[Any], bool] | None = None,
    name: str | None = None,
) -> Step:
    """Build a step from a SQL file in the ``sql`` directory beside ``package_file``."""
    path = Path(package_file).parent / "sql" / filename
    return Step(
        version=version,
        name=name or Path(filename).stem,
        sql=path.read_text(encoding="utf-8"),
        offline=offline,
        ready=ready,
    )


@dataclass(frozen=True, slots=True)
class ComponentStatus:
    """Where one component's recorded schema stands against this code."""

    component: str
    current: int
    head: int
    pending: tuple[int, ...]
    offline_pending: tuple[int, ...]

    @property
    def state(self) -> str:
        if self.offline_pending:
            return "migration-required"
        return "pending" if self.pending else "current"

    def to_dict(self) -> dict[str, Any]:
        return {
            "component": self.component,
            "current": self.current,
            "head": self.head,
            "pending": list(self.pending),
            "offline_pending": list(self.offline_pending),
            "state": self.state,
        }


def overall_state(statuses: Iterable[ComponentStatus | dict[str, Any]]) -> str:
    """One state for many components: the most urgent of their states.

    ``migration-required`` means stores refuse to start until a step runs with
    writers stopped. ``pending`` means only additive steps remain, which each
    store applies itself when it first connects; the lakehouse is usable.
    """
    pending = offline = False
    for item in statuses:
        if isinstance(item, ComponentStatus):
            item = item.to_dict()
        pending = pending or bool(item.get("pending"))
        offline = offline or bool(item.get("offline_pending"))
    if offline:
        return "migration-required"
    return "pending" if pending else "current"


def _phlo_version() -> str:
    try:
        from importlib.metadata import version

        return f"phlo {version('phlo')}"
    except Exception:  # A source checkout without package metadata.
        return "phlo (unknown)"


def _recorded(cursor: Any, component: SchemaComponent) -> dict[int, str]:
    """Return the component's ledger rows, refusing any this code cannot vouch for."""
    cursor.execute(
        f"SELECT version, checksum FROM {LEDGER} WHERE component = %s ORDER BY version",
        (component.name,),
    )
    rows = {int(version): str(checksum) for version, checksum in cursor.fetchall()}
    known = {step.version: step for step in component.steps}
    ahead = sorted(version for version in rows if version not in known)
    if ahead:
        raise SchemaStateError(
            f"{component.name} schema is at version {max(ahead)}, newer than this release "
            f"knows ({component.head}). It was migrated by a newer phlo: upgrade, or roll "
            "back with `phlo upgrade rollback`."
        )
    for version, checksum in rows.items():
        if checksum != known[version].checksum:
            raise SchemaStateError(
                f"{component.name} migration {version} ({known[version].name}) was applied "
                "from different SQL than this release ships. Restore a backup taken by a "
                "matching release, or reconcile the schema by hand."
            )
    if rows and sorted(rows) != list(range(1, max(rows) + 1)):
        raise SchemaStateError(f"{component.name} schema has gaps in its recorded versions")
    return rows


def _status(cursor: Any, component: SchemaComponent, *, recorded: bool) -> ComponentStatus:
    rows = _recorded(cursor, component) if recorded else {}
    pending = tuple(step.version for step in component.steps if step.version not in rows)
    new = not rows and not (component.existing and component.existing(cursor))
    # An offline step whose shape is already in place is recorded, not run, and
    # a new database runs offline steps at startup, so only the steps that
    # would really change existing data count as required.
    offline = tuple(
        step.version
        for step in component.steps
        if step.offline
        and step.version in pending
        and not new
        and not (step.ready and step.ready(cursor))
    )
    return ComponentStatus(
        component=component.name,
        current=max(rows, default=0),
        head=component.head,
        pending=pending,
        offline_pending=offline,
    )


def _record(cursor: Any, component: SchemaComponent, step: Step, mode: str) -> None:
    cursor.execute(
        f"INSERT INTO {LEDGER} (component, version, name, checksum, mode, applied_by) "
        "VALUES (%s, %s, %s, %s, %s, %s)",
        (component.name, step.version, step.name, step.checksum, mode, _phlo_version()),
    )


def _migrate(cursor: Any, component: SchemaComponent, *, offline: bool) -> list[dict[str, Any]]:
    """Apply pending steps in order inside the caller's transaction."""
    rows = _recorded(cursor, component)
    new = not rows and not (component.existing and component.existing(cursor))
    outcomes: list[dict[str, Any]] = []
    for step in component.steps:
        if step.version in rows:
            continue
        if step.offline:
            assert step.ready is not None
            if step.ready(cursor):
                _record(cursor, component, step, "adopted")
                outcomes.append({"version": step.version, "name": step.name, "mode": "adopted"})
                continue
            if not (offline or new):
                raise MigrationRequired(component.name, step)
        cursor.execute(step.sql)
        if step.ready is not None and not step.ready(cursor):
            raise SchemaStateError(
                f"{component.name} migration {step.version} ({step.name}) ran but its "
                "check still fails"
            )
        _record(cursor, component, step, "applied")
        outcomes.append({"version": step.version, "name": step.name, "mode": "applied"})
    return outcomes


class _Transaction:
    """Run on ``connection`` inside one explicit transaction, whatever its mode."""

    def __init__(self, connection: Any) -> None:
        self.connection = connection
        self.autocommit = bool(getattr(connection, "autocommit", False))

    def __enter__(self) -> Any:
        if self.autocommit:
            self.connection.autocommit = False
        return self.connection

    def __exit__(self, exc_type: Any, exc: Any, tb: Any) -> None:
        try:
            if exc_type is None:
                self.connection.commit()
            else:
                self.connection.rollback()
        finally:
            if self.autocommit:
                self.connection.autocommit = True


def _begin(cursor: Any) -> None:
    cursor.execute("SET LOCAL lock_timeout = '30s'")
    cursor.execute("SELECT pg_advisory_xact_lock(%s)", (_LOCK_KEY,))
    cursor.execute(_LEDGER_DDL)


_ensured: set[tuple[tuple[tuple[str, str], ...], str]] = set()
_ensured_lock = threading.Lock()


def _connection_key(connection: Any) -> tuple[tuple[str, str], ...]:
    try:
        parameters = connection.get_dsn_parameters()
    except Exception:
        return (("id", str(id(connection))),)
    return tuple(
        sorted((key, str(value)) for key, value in parameters.items() if key != "password")
    )


def ensure_current(connection: Any, component: SchemaComponent) -> list[dict[str, Any]]:
    """Bring ``component`` up to date before a store serves from ``connection``.

    Applies pending online steps in one transaction and commits it. Raises
    :class:`MigrationRequired` when an offline step is pending and
    :class:`SchemaStateError` when the database is ahead of, or has drifted
    from, this code. Each component is checked once per process and database.
    """
    key = (_connection_key(connection), component.name)
    with _ensured_lock:
        if key in _ensured:
            return []
    with _Transaction(connection), connection.cursor() as cursor:
        _begin(cursor)
        outcomes = _migrate(cursor, component, offline=False)
    with _ensured_lock:
        _ensured.add(key)
    return outcomes


def reset_ensured_cache() -> None:
    """Forget which components this process already checked (tests and restores)."""
    with _ensured_lock:
        _ensured.clear()


def discover_components(loaded: Iterable[object] | None = None) -> tuple[SchemaComponent, ...]:
    """Return every installed component in name order, refusing duplicates."""
    if loaded is None:
        loaded = [entry.load() for entry in entry_points(group=ENTRY_POINT_GROUP)]
    components: dict[str, SchemaComponent] = {}
    for item in loaded:
        for component in item if isinstance(item, (list, tuple)) else (item,):
            if not isinstance(component, SchemaComponent):
                raise TypeError(
                    f"{ENTRY_POINT_GROUP} entry points must provide SchemaComponent objects, "
                    f"got {type(component).__name__}"
                )
            if component.name in components:
                raise ValueError(f"duplicate metadata schema component: {component.name}")
            components[component.name] = component
    return tuple(components[name] for name in sorted(components))


def schema_status(connection: Any, components: Sequence[SchemaComponent]) -> list[ComponentStatus]:
    """Report each component's state without changing anything."""
    try:
        with connection.cursor() as cursor:
            cursor.execute("SELECT to_regclass(%s)", (LEDGER,))
            recorded = cursor.fetchone()[0] is not None
            return [_status(cursor, component, recorded=recorded) for component in components]
    finally:
        connection.rollback()


def apply_pending(
    connection: Any, components: Sequence[SchemaComponent]
) -> dict[str, list[dict[str, Any]]]:
    """Apply every pending step, offline ones included, in one transaction.

    Only for a stack whose writers are stopped and backed up. Either every
    component reaches its head or nothing changes.
    """
    outcomes: dict[str, list[dict[str, Any]]] = {}
    with _Transaction(connection), connection.cursor() as cursor:
        cursor.execute("SET LOCAL statement_timeout = '30min'")
        _begin(cursor)
        for component in components:
            outcomes[component.name] = _migrate(cursor, component, offline=True)
    reset_ensured_cache()
    return outcomes


__all__ = [
    "ENTRY_POINT_GROUP",
    "LEDGER",
    "ComponentStatus",
    "MigrationRequired",
    "SchemaComponent",
    "SchemaStateError",
    "Step",
    "apply_pending",
    "discover_components",
    "ensure_current",
    "reset_ensured_cache",
    "schema_status",
    "sql_step",
    "tables_exist",
]
