"""What each service declares about how its state may be backed up.

Services declare backup capabilities as Compose labels in their service
definitions, so the backup engine reads them from the project's own rendered
Compose files and never names a service or consults installed plugins:

``phlo.backup.online: "true"``
    The service's named volumes and read-write project directories can be
    copied while it runs: it replaces files atomically (write, then rename)
    and only deletes files no committed catalogue state refers to. An object
    store declares this. A service without the label is stopped while its
    state is copied.

``phlo.backup.pitr: postgres-wal`` and ``phlo.backup.pitr.archive: <dir>``
    The service is a PostgreSQL server that archives every WAL segment into
    ``<dir>`` inside its container, so it can be recovered to any moment
    covered by a base backup plus the archive. The PostgreSQL service adds
    these through its ``backup.pitr`` overlay when ``backup.pitr`` is on.

``phlo.backup.state: <dir>[,<dir>...]``
    Project-relative directories the service writes inside a bind mount of
    the whole project (an engine's state store, for example), which the
    mount alone does not make backup state. ``phlo services init`` adds the
    label from the packages' ``phlo.project_state`` entry points.

``phlo.backup.volumes: "false"``
    The service's named volumes hold only what it can download again, such as a
    language model, so no backup has them.

``phlo.backup.tables: "true"``
    The service holds the project's tables, or the list of them: an object
    store, a table catalogue or a database that is a table store. A restore of
    one table starts these from the backup, beside the running project
    (:mod:`phlo.backup.table_copy`). PostgreSQL always comes along.
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import TYPE_CHECKING

from phlo.backup.stack import POSTGRES_SERVICE, ComposeStack, ServiceSpec

if TYPE_CHECKING:
    from collections.abc import Mapping

ONLINE_LABEL = "phlo.backup.online"
PITR_LABEL = "phlo.backup.pitr"
PITR_ARCHIVE_LABEL = "phlo.backup.pitr.archive"
PITR_POSTGRES_WAL = "postgres-wal"
# Written by phlo.plugins.compose (phlo.plugins.base.project_state.STATE_LABEL).
STATE_LABEL = "phlo.backup.state"
TABLES_LABEL = "phlo.backup.tables"
VOLUMES_LABEL = "phlo.backup.volumes"
_TRUE = frozenset({"true", "1", "yes", "on"})


def copies_online(spec: ServiceSpec) -> bool:
    """Return whether ``spec`` declares its state safe to copy while it runs."""
    return spec.labels.get(ONLINE_LABEL, "").strip().lower() in _TRUE


def has_own_volumes(spec: ServiceSpec) -> bool:
    """Whether the volumes of ``spec`` hold something that only they have."""
    return spec.labels.get(VOLUMES_LABEL, "").strip().lower() not in {"false", "0", "no", "off"}


def holds_tables(labels: Mapping[str, str]) -> bool:
    """Whether a service with these labels holds tables, or the list of them."""
    return str(labels.get(TABLES_LABEL, "")).strip().lower() in _TRUE


def declared_state_paths(spec: ServiceSpec) -> list[Path]:
    """Return the project-relative state directories a service declares by label."""
    raw = spec.labels.get(STATE_LABEL, "")
    found = []
    for item in raw.split(","):
        path = Path(os.path.normpath(item.strip())) if item.strip() else None
        if path is None or path.is_absolute() or ".." in path.parts or path == Path():
            continue
        found.append(path)
    return found


def pitr_services(stack: ComposeStack) -> dict[str, str]:
    """Services that archive WAL for point-in-time recovery (name -> archive dir)."""
    found: dict[str, str] = {}
    for name, spec in sorted(stack.model().services.items()):
        if spec.labels.get(PITR_LABEL, "").strip() != PITR_POSTGRES_WAL:
            continue
        archive = spec.labels.get(PITR_ARCHIVE_LABEL, "").strip()
        if not archive.startswith("/"):
            raise RuntimeError(
                f"service {name} declares {PITR_LABEL} but no absolute {PITR_ARCHIVE_LABEL}"
            )
        found[name] = archive
    return found


def _writes(spec: ServiceSpec, volume_keys: set[str], state_paths: list[Path], root: Path) -> bool:
    for mount in spec.mounts:
        if mount.read_only:
            continue
        if mount.type == "volume" and mount.source in volume_keys:
            return True
        if mount.type == "bind":
            source = Path(os.path.normpath(mount.source))
            for path in state_paths:
                absolute = root / path
                if source == absolute or absolute in source.parents or source in absolute.parents:
                    return True
    return False


def services_to_pause(
    stack: ComposeStack, running: list[str], volume_keys: set[str], state_paths: list[Path]
) -> list[str]:
    """Running services an online backup must stop while it copies volumes and files.

    A service that writes copied state without declaring ``phlo.backup.online``
    is stopped, together with every running service that depends on it (they
    would fail against a stopped dependency). PostgreSQL is dumped logically
    and never needs stopping.
    """
    model = stack.model()
    root = stack.project_dir
    live = set(running)
    # Only a running service writes; an exited setup job that once wrote a
    # volume does not make the service that now owns it stop.
    owners = {
        name
        for name, spec in model.services.items()
        if name in live
        and name != POSTGRES_SERVICE
        and not copies_online(spec)
        and _writes(spec, volume_keys, state_paths, root)
    }
    pause = set(owners)
    changed = True
    while changed:
        changed = False
        for name, spec in model.services.items():
            if name not in pause and name != POSTGRES_SERVICE and pause & set(spec.depends_on):
                pause.add(name)
                changed = True
    return sorted(pause & set(running))
