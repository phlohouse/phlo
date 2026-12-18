"""Change tracking: skip unchanged rows and soft-delete rows a full refetch no longer has.

``change_tracking`` is an ingestion policy argument, like ``pii``. A plain
merge replaces every incoming row, so a source that refetches in full rewrites the whole table and records every row as changed on every run, and a
record that disappears from the source stays live forever. A
:class:`ChangeMergePolicy` asks the table store to compare a content hash and
write only new or changed rows, to mark keys missing from a full batch as
deleted, and to keep a view of the current rows. A store declares which parts
it can do in ``TableStoreSupport.merge_policies`` and implements
:class:`~phlo.capabilities.interfaces.ChangeMergeTableStore`;
:func:`require_change_merge_support` is the one check every ingestion path runs
before writing.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from phlo.exceptions import PhloConfigError

ROW_HASH_COLUMN = "_phlo_row_hash"
DELETED_AT_COLUMN = "_phlo_deleted_at"
# Columns the store owns: never hashed, never declared by a source.
STORE_COLUMNS = frozenset({ROW_HASH_COLUMN, DELETED_AT_COLUMN})
CURRENT_VIEW_SUFFIX = "_current"

CHANGE_TRACKING_KEYS = ("hash_exclude", "soft_delete", "current_view")


def is_metadata_column(name: str) -> bool:
    """Whether ``name`` is load metadata (``_phlo_*``, ``_dlt_*``) rather than source data."""
    return name.startswith(("_phlo_", "_dlt_"))


def _columns(value: Any, label: str) -> tuple[str, ...]:
    if isinstance(value, str) or not isinstance(value, Sequence):
        raise PhloConfigError(message=f"change_tracking {label} must be a list of column names")
    names = tuple(value)
    if not all(isinstance(name, str) and name.strip() for name in names):
        raise PhloConfigError(message=f"change_tracking {label} must be a list of column names")
    if len(set(names)) != len(names):
        raise PhloConfigError(message=f"change_tracking {label} lists a column twice")
    return names


@dataclass(frozen=True, slots=True)
class ChangeMergePolicy:
    """What a merge should do beyond replacing rows by key.

    ``change_detection`` writes only rows whose content hash (every source
    column except metadata and ``hash_exclude``) differs from the live row, and
    commits nothing when no row changed. ``soft_delete`` treats each batch as
    the full set of live rows: keys missing from it get ``_phlo_deleted_at``,
    and a key that comes back is live again. With ``delete_scope`` only keys
    whose scope columns' values appear in the batch are considered, so a child
    table cut from a parent record soft-deletes per parent. ``current_view``
    keeps a ``<namespace>_current.<table>`` view of the live rows without the
    store's columns.
    """

    change_detection: bool = False
    hash_exclude: tuple[str, ...] = ()
    soft_delete: bool = False
    delete_scope: tuple[str, ...] = ()
    current_view: bool = False

    @property
    def features(self) -> frozenset[str]:
        """Return the store features this policy needs."""
        return frozenset(
            name
            for name, wanted in (
                ("change_detection", self.change_detection),
                ("soft_delete", self.soft_delete),
                ("current_view", self.current_view),
            )
            if wanted
        )

    @classmethod
    def from_argument(cls, value: bool | Mapping[str, Any] | None) -> ChangeMergePolicy | None:
        """Read an ingestion decorator's ``change_tracking`` argument; None when unset.

        ``True`` compares content hashes. A mapping also takes ``hash_exclude``
        (columns left out of the hash), ``soft_delete`` (``True``, or
        ``{"scope": [columns]}``) and ``current_view``. Raises PhloConfigError
        for anything else.
        """
        if value is None or value is False:
            return None
        if value is True:
            return cls(change_detection=True)
        if not isinstance(value, Mapping):
            raise PhloConfigError(
                message="change_tracking must be True or a mapping",
                suggestions=[
                    "change_tracking=True",
                    "change_tracking={'hash_exclude': [...], 'soft_delete': True, "
                    "'current_view': True}",
                ],
            )
        unknown = sorted(set(value) - set(CHANGE_TRACKING_KEYS))
        if unknown:
            raise PhloConfigError(
                message=f"Unsupported change_tracking option(s): {', '.join(unknown)}",
                suggestions=[f"Use only: {', '.join(CHANGE_TRACKING_KEYS)}"],
            )
        hash_exclude = _columns(value.get("hash_exclude", ()), "hash_exclude")
        soft = value.get("soft_delete", False)
        scope: tuple[str, ...] = ()
        if isinstance(soft, Mapping):
            extra = sorted(set(soft) - {"scope"})
            if extra:
                raise PhloConfigError(
                    message=f"Unsupported change_tracking['soft_delete'] option(s): {extra}",
                    suggestions=["Use soft_delete=True or soft_delete={'scope': ['parent_id']}"],
                )
            scope = _columns(soft.get("scope", ()), "soft_delete.scope")
            if not scope:
                raise PhloConfigError(message="change_tracking soft_delete scope names no column")
            soft = True
        elif not isinstance(soft, bool):
            raise PhloConfigError(
                message="change_tracking['soft_delete'] must be true or {'scope': [columns]}"
            )
        current_view = value.get("current_view", False)
        if not isinstance(current_view, bool):
            raise PhloConfigError(message="change_tracking['current_view'] must be true or false")
        for name in (*hash_exclude, *scope):
            if name in STORE_COLUMNS:
                raise PhloConfigError(message=f"{name} is written by the table store")
        return cls(
            change_detection=True,
            hash_exclude=hash_exclude,
            soft_delete=bool(soft),
            delete_scope=scope,
            current_view=current_view,
        )

    def hashed_columns(self, columns: Sequence[str], unique_key: str) -> list[str]:
        """Return the columns the content hash covers, in the given order."""
        excluded = set(self.hash_exclude) | STORE_COLUMNS | {unique_key}
        return [name for name in columns if name not in excluded and not is_metadata_column(name)]

    def check_columns(self, columns: Sequence[str], *, table_name: str) -> None:
        """Refuse a policy that names columns the batch does not have."""
        missing = [name for name in (*self.hash_exclude, *self.delete_scope) if name not in columns]
        if missing:
            raise PhloConfigError(
                message=f"change_tracking names columns {table_name} does not have: {missing}"
            )

    def as_metadata(self) -> dict[str, Any]:
        """Return the policy for asset metadata."""
        return {
            "change_detection": "hash" if self.change_detection else None,
            "hash_exclude": list(self.hash_exclude),
            "soft_delete": self.soft_delete,
            "delete_scope": list(self.delete_scope),
            "current_view": self.current_view,
        }


def require_change_merge_support(table_store: Any, policy: ChangeMergePolicy) -> None:
    """Refuse, before anything is written, a policy the table store cannot carry out.

    Raises PhloConfigError naming the missing features.
    """
    from phlo.capabilities.interfaces import ChangeMergeTableStore

    support = getattr(table_store, "support", None)
    declared = frozenset(getattr(support, "merge_policies", frozenset()) or ())
    missing = sorted(policy.features - declared)
    if missing or not isinstance(table_store, ChangeMergeTableStore):
        raise PhloConfigError(
            message=(
                f"The active table store cannot do {', '.join(missing or sorted(policy.features))} "
                "in a merge"
            ),
            suggestions=[
                "Remove change_tracking (or the part the store lacks) from the asset",
                "Or use a table store that declares them, such as ducklake",
            ],
        )
