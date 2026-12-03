"""Provider data migrations that ``phlo upgrade apply`` runs on the upgraded stack.

A provider package registers an :class:`UpgradeMigration` under the
``phlo.upgrade_migrations`` entry-point group. Each migration names the Compose
service whose image runs it and the commands to run. They run in one-off
containers of that service (``compose run --rm --no-deps``) after the old stack
is stopped and before the new one starts. Only the stores named in ``requires``
are running then, so no writer sees a half-migrated store. The check command
exits 0 when the data is already compatible and 1 when the migration is
required; any other exit is an error. A migration without a check command is
idempotent and always runs. Migrations for services that were not running are
skipped, because that stack holds no data for them.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from importlib.metadata import entry_points

ENTRY_POINT_GROUP = "phlo.upgrade_migrations"


@dataclass(frozen=True, slots=True)
class UpgradeMigration:
    """One provider-owned, in-container data migration."""

    id: str
    service: str
    description: str
    apply: tuple[str, ...]
    check: tuple[str, ...] | None = None
    # Writers that must not run during the migration. Every writer is stopped
    # while migrations run, so this is documentation kept for providers that
    # still pass it.
    stop: tuple[str, ...] = ()
    requires: tuple[str, ...] = ("postgres",)

    def __post_init__(self) -> None:
        if not self.id or not self.service or not self.apply:
            raise ValueError("an upgrade migration needs an id, a service and an apply command")


def discover_migrations(
    loaded: Iterable[object] | None = None,
) -> tuple[UpgradeMigration, ...]:
    """Return the registered migrations in id order, refusing malformed or duplicate ones."""
    if loaded is None:
        loaded = [entry.load() for entry in entry_points(group=ENTRY_POINT_GROUP)]
    migrations: dict[str, UpgradeMigration] = {}
    for item in loaded:
        for migration in item if isinstance(item, (list, tuple)) else (item,):
            if not isinstance(migration, UpgradeMigration):
                raise TypeError(
                    f"{ENTRY_POINT_GROUP} entry points must provide UpgradeMigration objects, "
                    f"got {type(migration).__name__}"
                )
            if migration.id in migrations:
                raise ValueError(f"duplicate upgrade migration id: {migration.id}")
            migrations[migration.id] = migration
    return tuple(migrations[key] for key in sorted(migrations))


ADOPTION_ENTRY_POINT_GROUP = "phlo.upgrade_adoptions"


@dataclass(frozen=True, slots=True)
class DataAdoption:
    """Data a service kept inside its container, moved onto a named volume.

    An earlier release may have left a service's data in the container's own
    filesystem, where removing the container loses it. When a release mounts a
    named volume there instead, ``phlo upgrade apply`` copies the old
    container's ``path`` into ``volume`` (the Compose volume key) before the
    stack is taken down. It does nothing once the volume exists or when the
    service has no container.
    """

    id: str
    service: str
    path: str
    volume: str
    description: str

    def __post_init__(self) -> None:
        if not (self.id and self.service and self.volume and self.path.startswith("/")):
            raise ValueError(
                "a data adoption needs an id, a service, a volume and an absolute path"
            )


def discover_adoptions(
    loaded: Iterable[object] | None = None,
) -> tuple[DataAdoption, ...]:
    """Return the registered data adoptions in id order, refusing malformed or duplicate ones."""
    if loaded is None:
        loaded = [entry.load() for entry in entry_points(group=ADOPTION_ENTRY_POINT_GROUP)]
    adoptions: dict[str, DataAdoption] = {}
    for item in loaded:
        for adoption in item if isinstance(item, (list, tuple)) else (item,):
            if not isinstance(adoption, DataAdoption):
                raise TypeError(
                    f"{ADOPTION_ENTRY_POINT_GROUP} entry points must provide DataAdoption objects, "
                    f"got {type(adoption).__name__}"
                )
            if adoption.id in adoptions:
                raise ValueError(f"duplicate data adoption id: {adoption.id}")
            adoptions[adoption.id] = adoption
    return tuple(adoptions[key] for key in sorted(adoptions))
