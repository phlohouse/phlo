"""Provider data migrations that ``phlo upgrade apply`` runs on the upgraded stack.

A provider package registers an :class:`UpgradeMigration` under the
``phlo.upgrade_migrations`` entry-point group. Each migration names the Compose
service whose image runs it and the commands to run. They run in one-off
containers of that service (``compose run --rm --no-deps``) while the service
and every writer listed in ``stop`` are stopped, so no writer sees a half-migrated
store. The check command exits 0 when the data is already compatible and 1 when
the migration is required; any other exit is an error. A migration without a
check command is idempotent and always runs. Migrations for services that were
not running are skipped, because that stack holds no data for them.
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
    stop: tuple[str, ...] = ()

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
