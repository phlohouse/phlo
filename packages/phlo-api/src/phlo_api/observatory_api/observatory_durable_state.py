"""Transactional durable state for project-scoped Observatory collections.

Collections live in durable state namespaced by a hashed project root, so
different projects never share records. A schema_version mismatch or unreadable
state raises StorageCorruptionError instead of degrading to empty data; legacy
JSON files are imported into the store exactly once on first load.
"""

from __future__ import annotations

import json
from collections.abc import Callable, Mapping
from hashlib import sha256
from pathlib import Path
from typing import Any

from phlo.data_product_publish import GROUPS, groups_namespace, groups_namespace_by_folder
from phlo.logging import get_logger
from phlo.plugins.observatory_settings import (
    SettingsScope,
    StorageCorruptionError,
    get_settings_service,
)

from phlo_api.errors import ConflictError

logger = get_logger(__name__)

STATE_SCHEMA_VERSION = 1


def state_namespace(project_root: Path, collection: str) -> str:
    """Return a stable, non-sensitive namespace for one project's collection."""
    if collection == GROUPS:
        # Commands read these too, and find the project by its name.
        return groups_namespace(project_root) or groups_namespace_by_folder(project_root)
    project_id = sha256(str(project_root.resolve()).encode()).hexdigest()
    return f"observatory.{collection}.{project_id}"


def load_collection(
    project_root: Path, collection: str, *, require_known_state: bool = False
) -> list[dict[str, Any]]:
    """Load a collection, importing its legacy JSON file exactly once when needed."""
    record = get_settings_service().get(
        SettingsScope.GLOBAL, state_namespace(project_root, collection)
    )
    if record is not None:
        if require_known_state:
            _require_known_state(record.settings)
        return _items_from_state(record.settings, collection)
    return mutate_collection(
        project_root,
        collection,
        lambda items: items,
        require_known_state=require_known_state,
    )


def mutate_collection(
    project_root: Path,
    collection: str,
    mutation: Callable[[list[dict[str, Any]]], list[dict[str, Any]]],
    *,
    require_known_state: bool = False,
) -> list[dict[str, Any]]:
    """Apply a collection mutation under the durable store's transaction."""
    namespace = state_namespace(project_root, collection)
    result_items: list[dict[str, Any]] = []
    earlier = _kept_by_folder(project_root, collection, namespace)

    def apply(current: dict[str, Any] | None) -> dict[str, Any]:
        """Seed items from the legacy JSON on the first transaction pass, apply the
        mutation, and return the wrapped durable payload.
        """
        nonlocal result_items
        if require_known_state and current is not None:
            _require_known_state(current)
        # current is None only while the namespace has never been persisted; seed
        # from the legacy JSON file on that first pass. Once this transaction
        # commits, every later load finds the durable record and never reads the
        # legacy file again, making the import exactly-once.
        items = (
            _items_from_state(current, collection)
            if current is not None
            else earlier
            if earlier is not None
            else _legacy_items(
                _legacy_path(project_root, collection),
                collection,
                require_known_state=require_known_state,
            )
        )
        result_items = mutation(items)
        return {"schema_version": STATE_SCHEMA_VERSION, "items": result_items}

    get_settings_service().mutate(SettingsScope.GLOBAL, namespace, apply)
    return result_items


def _kept_by_folder(
    project_root: Path, collection: str, namespace: str
) -> list[dict[str, Any]] | None:
    """The data products of a project from before they were kept under its name."""
    by_folder = groups_namespace_by_folder(project_root)
    if collection != GROUPS or namespace == by_folder:
        return None
    store = get_settings_service()
    if store.get(SettingsScope.GLOBAL, namespace) is not None:
        return None
    record = store.get(SettingsScope.GLOBAL, by_folder)
    return _items_from_state(record.settings, collection) if record else None


def _legacy_path(project_root: Path, collection: str) -> Path:
    """Keep historical filenames here rather than in collection callers."""
    match collection:
        case "v1_csv_uploads":
            relative = "csv-uploads.json"
        case "v1_csv_candidates":
            relative = "csv-candidates.json"
        case "v1_owned_candidates":
            relative = "candidate-bindings.json"
        case "v1_data_products":
            relative = "data-products.json"
        case "v1_metric_models":
            relative = "metric-models.json"
        case _:
            relative = f"observatory/{collection}.json"
    return project_root / ".phlo" / relative


def _items_from_state(state: dict[str, Any], collection: str) -> list[dict[str, Any]]:
    if state.get("schema_version") != STATE_SCHEMA_VERSION or not isinstance(
        state.get("items"), list
    ):
        _raise_corruption(collection, "durable_payload")
    items = state["items"]
    if not all(isinstance(item, dict) for item in items):
        _raise_corruption(collection, "durable_items")
    return items


def _require_known_state(state: Mapping[str, Any]) -> None:
    if set(state) - {"schema_version", "items"}:
        raise ConflictError(
            "Unknown collection metadata or mutation evidence prevents safe reclamation."
        )


def _legacy_items(
    path: Path, collection: str, *, require_known_state: bool = False
) -> list[dict[str, Any]]:
    if not path.exists():
        return []
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError):
        _raise_corruption(collection, "legacy_json")
    if not isinstance(payload, Mapping) or not isinstance(payload.get("items"), list):
        _raise_corruption(collection, "legacy_shape")
    if require_known_state:
        _require_known_state(payload)
    items = payload["items"]
    if not all(isinstance(item, dict) for item in items):
        _raise_corruption(collection, "legacy_items")
    return items


def _raise_corruption(collection: str, location: str) -> None:
    logger.error("observatory_durable_state_corrupt", collection=collection, location=location)
    raise StorageCorruptionError("Observatory durable state is unavailable")
