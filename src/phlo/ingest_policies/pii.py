"""Opt-in PII pseudonymisation, applied by shared code for every ingestion engine.

``pii`` on the ingestion decorator maps column names to an action:

* ``hash``: replace the value with a keyed HMAC-SHA256 hex digest. The same input
  always gives the same digest under the project's key, so the column stays
  joinable, and the value cannot be recovered or brute-forced without the key.
* ``drop``: remove the column.
* ``redact``: replace every non-null value with a fixed marker.

The transform works on dict rows, pandas frames and Arrow tables, so an engine
applies it wherever it sees rows before they reach a queryable table (a map step
for an in-flight engine, the staged Arrow batch for a staging engine). The key
is a generated project secret (``PHLO_PII_HASH_KEY``). ``phlo services`` makes it
for a project whose services are containers; any other project gets it on first
use. A weak key, or one that cannot be made, stops the run before the source is
read, and there is no unkeyed fallback.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import secrets
import time
from collections.abc import Callable, Mapping
from functools import partial
from typing import TYPE_CHECKING, Any, Literal, get_args

from phlo.capabilities.schema import column_annotations
from phlo.config.env import resolve_project_root
from phlo.config.project import runs_without_containers
from phlo.config.project_secrets import (
    ProjectSecretsError,
    read_project_secrets,
    update_project_secrets,
)
from phlo.exceptions import PhloConfigError
from phlo.logging import get_logger
from phlo.process_lock import hold_lock

if TYPE_CHECKING:
    from pathlib import Path

PiiAction = Literal["hash", "drop", "redact"]
PII_ACTIONS: tuple[str, ...] = get_args(PiiAction)
PII_KEY_NAME = "PHLO_PII_HASH_KEY"
REDACTED = "[REDACTED]"
MIN_KEY_LENGTH = 32

_SET_KEY_HINT = f'Set one yourself: phlo secrets set {PII_KEY_NAME} "$(openssl rand -hex 32)"'
_CREATE_KEY_HINTS = [
    f"Run `phlo services start`: it makes {PII_KEY_NAME} for a project that lacks it",
    _SET_KEY_HINT,
]
_KEY_LOCK_SECONDS = 10.0

logger = get_logger(__name__)


def normalize_pii_policy(
    pii: Mapping[str, str] | None,
    *,
    schemas: tuple[Any, ...] = (),
    unique_key: str | list[str] | tuple[str, ...] | None = None,
) -> dict[str, str] | None:
    """Validate the ``pii`` argument and return a plain copy, or ``None`` when off.

    Raises: PhloConfigError for an unknown action, a non-string column, a dropped
    column that the unique key or a declared schema still requires.
    """
    if pii is None:
        return None
    if not isinstance(pii, Mapping) or not pii:
        raise PhloConfigError(
            message="pii must be a non-empty mapping of column name to action",
            suggestions=[
                'Example: pii={"email": "hash", "name": "drop"}',
                "Omit pii to turn it off",
            ],
        )
    policy: dict[str, str] = {}
    for column, action in pii.items():
        if not isinstance(column, str) or not column:
            raise PhloConfigError(
                message=f"pii column names must be non-empty strings, got {column!r}",
                suggestions=['Example: pii={"email": "hash"}'],
            )
        if action not in PII_ACTIONS:
            raise PhloConfigError(
                message=f"Unknown pii action for column {column!r}: {action!r}",
                suggestions=[f"Use one of: {', '.join(PII_ACTIONS)}"],
            )
        policy[column] = action
    keys = [unique_key] if isinstance(unique_key, str) else list(unique_key or ())
    for column, action in policy.items():
        if action != "drop":
            continue
        if column in keys:
            raise PhloConfigError(
                message=f"pii cannot drop unique_key column {column!r}",
                suggestions=[f"Use pii={{{column!r}: 'hash'}} to keep it as a pseudonym"],
            )
        for schema in schemas:
            if schema is not None and column in declared_column_names(schema):
                raise PhloConfigError(
                    message=f"pii drops {column!r}, but {_schema_label(schema)} still declares it",
                    suggestions=[f"Remove {column!r} from {_schema_label(schema)}"],
                )
    return policy


def _schema_label(schema: Any) -> str:
    return getattr(schema, "__name__", None) or type(schema).__name__


def declared_column_names(schema: Any) -> set[str]:
    """Column names a validation model, a pyiceberg/Arrow schema or similar declares.

    A model's inherited columns count too, and an alias stands for its field.
    """
    names: set[str] = set()
    to_schema = getattr(schema, "to_schema", None)
    if callable(to_schema):
        names.update(getattr(to_schema(), "columns", {}))
        if isinstance(schema, type):
            names.update(column_annotations(schema))
    else:
        for owner in reversed(getattr(schema, "__mro__", (schema,))):
            names.update(getattr(owner, "__annotations__", {}))
    for attribute in ("column_names", "names"):
        declared = getattr(schema, attribute, None)
        if isinstance(declared, (list, tuple)) and all(isinstance(n, str) for n in declared):
            names.update(declared)
    fields = getattr(schema, "fields", None)
    if isinstance(fields, (list, tuple)):
        names.update(name for f in fields if isinstance(name := getattr(f, "name", None), str))
    fields = getattr(schema, "model_fields", None) if isinstance(schema, type) else None
    if isinstance(fields, Mapping):
        names.update(fields)
    return names


def _create_key(phlo_dir: Path) -> str:
    """Make and store the key, once however many runs ask for it at the same time."""
    phlo_dir.mkdir(exist_ok=True)
    deadline = time.monotonic() + _KEY_LOCK_SECONDS
    while True:
        with hold_lock(phlo_dir / "pii-key.lock") as held:
            if held:
                if value := read_project_secrets(phlo_dir).get(PII_KEY_NAME, ""):
                    return value
                value = secrets.token_hex(32)
                update_project_secrets(phlo_dir, {PII_KEY_NAME: value})
                logger.info("pii_key_created", name=PII_KEY_NAME)
                return value
        if time.monotonic() >= deadline:
            raise ProjectSecretsError("another run has been making it for too long")
        time.sleep(0.05)


def resolve_pii_key(project_root: Path | str | None = None) -> bytes:
    """Return the project's HMAC key, failing closed when there is none or it is weak.

    It lives in the project's secrets store, which is decrypted in memory when it is
    encrypted (containers receive the same values as a mounted file). A project
    without containers has no step that makes its secrets, so its key is made here.

    Raises: PhloConfigError naming how to create the key.
    """
    root = resolve_project_root(project_root)
    phlo_dir = root / ".phlo"
    makes_its_own = runs_without_containers(root)
    hints = [_SET_KEY_HINT] if makes_its_own else _CREATE_KEY_HINTS
    try:
        value = read_project_secrets(phlo_dir).get(PII_KEY_NAME, "")
        if not value and makes_its_own:
            value = _create_key(phlo_dir)
    except (ProjectSecretsError, OSError) as exc:
        raise PhloConfigError(
            message=f"Cannot read or make {PII_KEY_NAME} for pii hashing: {exc}",
            suggestions=hints,
        ) from exc
    if not value:
        raise PhloConfigError(
            message=f"{PII_KEY_NAME} is not set, so pii hashing cannot run (no unkeyed fallback)",
            suggestions=hints,
        )
    if len(value) < MIN_KEY_LENGTH:
        raise PhloConfigError(
            message=f"{PII_KEY_NAME} is shorter than {MIN_KEY_LENGTH} characters",
            suggestions=[_SET_KEY_HINT],
        )
    return value.encode("utf-8")


def _is_null(value: Any) -> bool:
    """None, a float NaN, or a pandas NA/NaT: every spelling of a missing value."""
    if value is None:
        return True
    if isinstance(value, float):
        return value != value
    return type(value).__name__ in {"NAType", "NaTType"}


def _canonical(value: Any) -> str:
    if isinstance(value, str):
        return value
    if isinstance(value, (dict, list, tuple)):
        return json.dumps(value, sort_keys=True, default=str, separators=(",", ":"))
    return str(value)


def _transformer(action: str, key: bytes) -> Callable[[Any], Any]:
    if action == "hash":

        def hash_value(value: Any) -> Any:
            if _is_null(value):
                return None
            digest = hmac.new(key, _canonical(value).encode("utf-8"), hashlib.sha256)
            return digest.hexdigest()

        return hash_value

    def redact_value(value: Any) -> Any:
        return None if _is_null(value) else REDACTED

    return redact_value


def _row_transform(
    actions: Mapping[str, str],
    transforms: Mapping[str, Callable[[Any], Any]],
    column_name: Callable[[str], str],
) -> Callable[..., dict[str, Any]]:
    """Build the function for one dict row; its second argument is the outer field's name."""

    def row(item: dict[str, Any], prefix: str) -> dict[str, Any]:
        result: dict[str, Any] = {}
        for name, value in item.items():
            column = prefix + column_name(name) if isinstance(name, str) else name
            action = actions.get(column)
            if action == "drop":
                continue
            if action is not None:
                value = transforms[action](value)
            elif isinstance(value, dict | list | tuple):
                inside = f"{column}__"
                if any(known.startswith(inside) for known in actions):
                    value = _each_row(value, partial(row, prefix=inside))
            result[name] = value
        return result

    return row


def _each_row(value: Any, change: Callable[[dict[str, Any]], dict[str, Any]]) -> Any:
    """Change the row in ``value``, or each row of a list, however deep the list is."""
    if isinstance(value, dict):
        return change(value)
    if isinstance(value, list | tuple) or type(value).__name__ == "ndarray":
        return [_each_row(entry, change) for entry in value]
    return value


def _arrow_transform(
    actions: Mapping[str, str],
    transforms: Mapping[str, Callable[[Any], Any]],
    column_name: Callable[[str], str],
) -> Callable[..., Any]:
    """Build the function for an Arrow table; its second argument is the outer field's name."""

    def arrow(table: Any, prefix: str) -> Any:
        import pyarrow as pa

        data = pa.Table.from_batches([table]) if isinstance(table, pa.RecordBatch) else table
        for name in data.column_names:
            column = prefix + column_name(name)
            action = actions.get(column)
            inside = f"{column}__"
            index = data.column_names.index(name)
            if action == "drop":
                data = data.remove_column(index)
            elif action is not None:
                values = [transforms[action](v) for v in data.column(index).to_pylist()]
                data = data.set_column(index, name, pa.array(values, pa.string()))
            elif any(known.startswith(inside) for known in actions):
                kind = data.schema.field(index).type
                chunks = data.column(index).chunks
                whole = pa.concat_arrays(chunks) if chunks else pa.array([], kind)
                changed = _nested(whole, partial(arrow, prefix=inside))
                if changed is None:
                    data = data.remove_column(index)
                elif changed is not whole:
                    data = data.set_column(index, name, changed)
        return data

    return arrow


def _nested(whole: Any, change: Callable[[Any], Any]) -> Any:
    """Change the fields of an array of structs, or of lists of them.

    The fields reach ``change`` as a table. ``None`` when it left none of them.
    """
    import pyarrow as pa

    kind = whole.type
    if pa.types.is_fixed_size_list(kind):
        whole = whole.cast(pa.list_(kind.value_field))
    elif pa.types.is_map(kind):
        return whole
    if pa.types.is_list(whole.type) or pa.types.is_large_list(whole.type):
        # Taken as a copy that starts at its own beginning, which its offsets then do too.
        whole = whole.take(pa.array(range(len(whole)), pa.int64()))
        entries = _nested(whole.values, change)
        if entries is None or entries is whole.values:
            return entries if entries is None else whole
        return type(whole).from_arrays(whole.offsets, entries, mask=whole.is_null())
    if not pa.types.is_struct(whole.type):
        return whole
    fields = change(pa.table(whole.flatten(), names=[item.name for item in whole.type]))
    if not fields.column_names:
        return None
    return pa.StructArray.from_arrays(
        [
            pa.concat_arrays(item.chunks) if item.num_chunks else pa.array([], item.type)
            for item in fields.columns
        ],
        names=fields.column_names,
        mask=whole.is_null(),
    )


def make_item_transform(
    policy: Mapping[str, str],
    key: bytes,
    *,
    column_name: Callable[[str], str] = str,
) -> Callable[[Any], Any]:
    """Build the per-item function: dict rows, lists of rows, pandas or Arrow batches.

    ``column_name`` turns a source's field name into the name of its column. An
    engine that renames fields on their way to the table (``emailAddress`` becomes
    ``email_address``) passes its rule, so that a policy on the column reaches the
    field; ``policy`` then names the columns as the table spells them. A field inside a
    nested one is known by the engine's joined name (``address__city``), also when the
    nested one is a list (``contacts__email`` for every contact).
    """
    actions = dict(policy)
    transforms = {
        action: _transformer(action, key) for action in set(actions.values()) if action != "drop"
    }

    row = _row_transform(actions, transforms, column_name)
    arrow = _arrow_transform(actions, transforms, column_name)

    def action_for(name: Any) -> str | None:
        return actions.get(column_name(name)) if isinstance(name, str) else None

    def nested(name: Any) -> str | None:
        inside = f"{column_name(name)}__" if isinstance(name, str) else ""
        return inside if inside and any(c.startswith(inside) for c in actions) else None

    def frame(df: Any) -> Any:
        import pandas as pd

        result = df.drop(columns=[c for c in df.columns if action_for(c) == "drop"])
        for column in result.columns:
            if (action := action_for(column)) is not None:
                result[column] = pd.Series(
                    [transforms[action](v) for v in result[column].tolist()],
                    index=result.index,
                    dtype=object,
                )
            elif (inside := nested(column)) is not None:
                result[column] = pd.Series(
                    [_each_row(v, partial(row, prefix=inside)) for v in result[column]],
                    index=result.index,
                    dtype=object,
                )
        return result

    def transform(item: Any) -> Any:
        if isinstance(item, dict):
            return row(item, "")
        if isinstance(item, list):
            return [transform(entry) for entry in item]
        module = type(item).__module__
        if module.startswith("pyarrow"):
            return arrow(item, "")
        if module.startswith("pandas"):
            return frame(item)
        raise PhloConfigError(
            message=f"pii cannot transform a source item of type {type(item).__name__}",
            suggestions=["Yield dicts, pandas DataFrames or Arrow tables from the source"],
        )

    return transform


make_row_transform = make_item_transform
