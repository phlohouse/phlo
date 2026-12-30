"""Keep the rows a contract refuses, and load the rest (the ``rejected_rows`` policy).

Without the policy one bad row fails the whole load. With it, rows that break a
rule about themselves go to ``<table>_rejected`` with the rules they broke, and
the other rows are loaded. What is not one row's fault, such as a missing
column, still fails the load.

An ingestion engine finds the refused rows with its own validator and hands them
over as Arrow. The table they go to has the same columns for every source and
every table store, so a change in the source never breaks it.
"""

from __future__ import annotations

import hashlib
import json
from collections import Counter
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any

from phlo.exceptions import NonRetryableError, PhloConfigError

if TYPE_CHECKING:
    from pathlib import Path

    import pyarrow as pa

    from phlo.security.access_policy import AccessPolicies, TableAccessPolicy

REJECTED_CHECK_NAME = "rejected_rows"
REJECTED_SUFFIX = "_rejected"
_KEY = "rejection_id"
_ROW = "rejected_row"
# Added by the load itself: they say nothing about the source row, and change
# every time it is read.
_LOAD_COLUMN_PREFIXES = ("_dlt_", "_phlo_")


class RejectedRowsLimitError(NonRetryableError, RuntimeError):
    """Too many rows were refused to load what is left."""


@dataclass(frozen=True, slots=True)
class RejectedRowsPolicy:
    """How many refused rows a load accepts, as a percentage of its rows."""

    max_percent: float | None = None

    @classmethod
    def from_argument(cls, value: bool | Mapping[str, Any] | None) -> RejectedRowsPolicy | None:
        """Validate a ``rejected_rows`` argument; ``None`` and ``False`` mean off."""
        if value is None or value is False:
            return None
        if value is True:
            return cls()
        if not isinstance(value, Mapping) or set(value) - {"max_percent"}:
            raise PhloConfigError(
                message="rejected_rows must be True or a mapping such as {'max_percent': 5}"
            )
        percent = value.get("max_percent")
        if percent is not None and (
            isinstance(percent, bool)
            or not isinstance(percent, (int, float))
            or not 0 < percent < 100
        ):
            raise PhloConfigError(
                message=f"rejected_rows max_percent must be between 0 and 100, got {percent!r}",
                suggestions=["Leave rejected_rows out to refuse a load with any bad row"],
            )
        return cls(max_percent=percent)

    def as_metadata(self) -> dict[str, Any]:
        """The policy as asset metadata."""
        return {} if self.max_percent is None else {"max_percent": self.max_percent}

    def check(self, rejected: RejectedRows, table_name: str) -> None:
        """Raise when what is left is not worth loading: nothing, or less than the limit allows."""
        percent = 100 * rejected.count / rejected.total
        if rejected.count < rejected.total and (
            self.max_percent is None or percent <= self.max_percent
        ):
            return
        limit = "" if self.max_percent is None else f" (the limit is {self.max_percent:g}%)"
        raise RejectedRowsLimitError(
            f"{rejected.count:,} of {rejected.total:,} rows for {table_name} were rejected"
            f"{limit}, so nothing was loaded: {rejected.summary()}"
        )


@dataclass(frozen=True)
class RejectedRows:
    """Refused rows as staged, with the ``(column, rule)`` pairs each one broke."""

    rows: pa.Table
    reasons: Sequence[Sequence[tuple[str | None, str]]]
    total: int

    @property
    def count(self) -> int:
        return self.rows.num_rows

    def counts(self) -> dict[str, int]:
        """Rows per broken rule, most frequent first. Never includes a value."""
        counter = Counter(
            f"{column}: {rule}" if column else rule
            for broken in self.reasons
            for column, rule in dict.fromkeys(broken)
        )
        return dict(counter.most_common())

    def summary(self, limit: int = 5) -> str:
        """The most frequent broken rules in one line."""
        named = [f"{rule} ({count:,})" for rule, count in self.counts().items()]
        more = len(named) - limit
        return "; ".join([*named[:limit], *([f"and {more} more"] if more > 0 else [])])


def rejected_table_name(table_name: str) -> str:
    """The table that keeps the rows refused for ``table_name``."""
    return f"{table_name}{REJECTED_SUFFIX}"


def require_rejected_table_protection(table_name: str, project_config: Mapping[str, Any]) -> None:
    """Refuse to copy rows of a protected table to where its restricted users can read them.

    A refused row is kept whole, as JSON in one column, so whoever
    ``access_policies`` restricts on the table needs that column masked too.

    Raises: PhloConfigError when someone is restricted on the table and would
    read its refused rows unmasked.
    """
    from phlo.security.access_policy import parse_access_policies

    policies = parse_access_policies(project_config)
    if policies is None:
        return
    namespace, _, table = table_name.rpartition(".")
    rejected = f"{namespace}.{rejected_table_name(table)}"
    masking = [
        entry
        for entry in policies.tables
        if entry.table.lower() == rejected.lower()
        and _ROW in {column.lower() for column in entry.column_masks}
    ]
    for entry in policies.tables:
        if entry.table.lower() != table_name.lower():
            continue
        who = _unmasked_readers(entry, masking, policies)
        if who is None:
            continue
        raise PhloConfigError(
            message=(
                f"access_policies protects {table_name}, but {who} could read its rejected "
                f"rows unmasked in {rejected}"
            ),
            suggestions=[
                f"Add an access_policies entry for {rejected} that masks its {_ROW} column "
                f"for the users restricted on {table_name}",
                "Or remove rejected_rows from the asset",
            ],
        )


def _covers(mask: TableAccessPolicy, entry: TableAccessPolicy) -> bool:
    """Whether ``mask`` restricts everybody whom ``entry`` does."""

    def names(users: list[str] | None, roles: list[str] | None) -> set[tuple[str, str]]:
        return {
            *(("user", user) for user in users or ()),
            *(("role", role) for role in roles or ()),
        }

    listed = names(entry.users, entry.roles)
    spared = names(mask.except_users, mask.except_roles)
    if listed:
        return listed <= names(mask.users, mask.roles)
    return bool(spared) and spared <= names(entry.except_users, entry.except_roles)


def _unmasked_readers(
    entry: TableAccessPolicy, masking: Sequence[TableAccessPolicy], policies: AccessPolicies
) -> str | None:
    """Whom ``entry`` restricts and no ``masking`` entry does, ``None`` when nobody."""
    from phlo.security.access_policy import is_restricted

    same_catalog = [
        mask
        for mask in masking
        if mask.catalog is None
        or (entry.catalog is not None and mask.catalog.lower() == entry.catalog.lower())
    ]
    if entry.users is None or entry.by_role:
        return None if any(_covers(mask, entry) for mask in same_catalog) else "some it restricts"
    namespace, _, table = entry.table.rpartition(".")
    exposed = [
        user
        for user in entry.users
        if policies.may_read(user, namespace, rejected_table_name(table), entry.catalog)
        and not any(is_restricted(mask, user, "listed_users") for mask in same_catalog)
    ]
    return ", ".join(exposed) or None


def rejected_rows_schema() -> pa.Schema:
    """The columns of every rejected-rows table."""
    import pyarrow as pa

    return pa.schema(
        [
            (_KEY, pa.string()),
            (_ROW, pa.string()),
            ("reasons", pa.string()),
            ("partition_key", pa.string()),
            ("run_id", pa.string()),
            ("rejected_at", pa.timestamp("us", tz="UTC")),
        ]
    )


def rejected_rows_table(
    rejected: RejectedRows, *, partition_key: str | None, run_id: str, now: datetime | None = None
) -> pa.Table:
    """The refused rows as they are stored: the source row and its reasons, both as JSON.

    The id comes from the row's content and partition, so loading the same bad
    row again updates its entry instead of adding one.
    """
    import pyarrow as pa

    source = rejected.rows.select(
        [
            name
            for name in rejected.rows.column_names
            if not name.lower().startswith(_LOAD_COLUMN_PREFIXES)
        ]
    )
    rows = [
        json.dumps(row, default=str, sort_keys=True, ensure_ascii=False)
        for row in source.to_pylist()
    ]
    partition = partition_key or ""
    seen: Counter[str] = Counter()
    ids = []
    for row in rows:
        # Two identical bad rows are two rejected rows.
        seen[row] += 1
        identity = json.dumps([partition, row, seen[row]]).encode()
        ids.append(hashlib.sha256(identity).hexdigest())
    count = len(rows)
    return pa.Table.from_arrays(
        [
            pa.array(ids),
            pa.array(rows),
            pa.array(
                [
                    json.dumps(
                        [{"column": column, "rule": rule} for column, rule in dict.fromkeys(broken)]
                    )
                    for broken in rejected.reasons
                ]
            ),
            pa.array([partition] * count),
            pa.array([run_id] * count),
            pa.array([now or datetime.now(UTC)] * count, type=pa.timestamp("us", tz="UTC")),
        ],
        schema=rejected_rows_schema(),
    )


def store_rejected_rows(
    table_store: Any,
    rejected: RejectedRows,
    *,
    table_name: str,
    data_path: Path,
    partition_key: str | None,
    run_id: str,
    ref: str,
) -> str:
    """Write the refused rows next to their table and return the name of theirs.

    ``data_path`` is where to stage them; ``ref`` is the ref the good rows go to,
    so a run on a branch of its own publishes both or neither. Without one they
    stay when the good rows then fail to load, and the retry updates them. Any
    table store that takes an Arrow schema can keep them.
    """
    import pyarrow.parquet as pq

    target = rejected_table_name(table_name)
    table = rejected_rows_table(rejected, partition_key=partition_key, run_id=run_id)
    pq.write_table(table, str(data_path))
    table_store.ensure_table(
        table_name=target,
        schema=table_store.schema_from_arrow(table.schema),
        override_ref=ref,
    )
    table_store.merge_parquet(
        table_name=target, data_path=str(data_path), unique_key=_KEY, override_ref=ref
    )
    return target


def require_rejected_rows_store(table_store: Any) -> None:
    """Refuse a table store that cannot create the rejected-rows table."""
    from phlo.capabilities.interfaces import ArrowSchemaTableStore

    if not isinstance(table_store, ArrowSchemaTableStore):
        raise PhloConfigError(
            message="The active table store cannot keep rejected rows: it takes no Arrow schema",
            suggestions=["Implement schema_from_arrow on the table_store provider"],
        )
