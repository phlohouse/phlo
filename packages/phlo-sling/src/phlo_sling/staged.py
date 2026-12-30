"""Staged load: Sling writes private parquet, phlo applies policies, then commits.

Used when a replication sets ``pii`` or ``on_schema_change``. Sling never writes
to a queryable table in this mode. Its output goes to a private temporary
directory that is deleted whether the commit succeeds or not.
"""

from __future__ import annotations

import shutil
import tempfile
from contextlib import contextmanager
from dataclasses import replace
from datetime import date, datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any

from phlo.capabilities import list_capabilities, resolve_capability
from phlo.capabilities.change_merge import require_change_merge_support
from phlo.capabilities.interfaces import (
    ArrowSchemaTableStore,
    ColumnBoundTableStore,
    TableSchemaObserver,
)
from phlo.capabilities.table_store import schema_policy_kwargs
from phlo.exceptions import PhloConfigError
from phlo.ingest_policies import (
    IngestPolicies,
    apply_arrow_policies,
    resolve_pii_key,
)
from phlo.operations.arrow_types import conform_table, plain_columns
from phlo.operations.merge_keys import require_merge_key_values

if TYPE_CHECKING:
    from collections.abc import Callable, Generator, Sequence

    from phlo_sling.registry import ReplicationConfig


@contextmanager
def private_staging_dir() -> Generator[Path, None, None]:
    """A temporary directory that only this process can read, removed on exit."""
    path = Path(tempfile.mkdtemp(prefix="phlo-sling-stage-"))
    path.chmod(0o700)
    try:
        yield path
    finally:
        shutil.rmtree(path, ignore_errors=True)


def refuse_narrowed_soft_delete(config: ReplicationConfig, where: str | None) -> None:
    """Refuse an unscoped soft delete over a batch a ``where`` clause narrows.

    soft_delete treats the batch as every live row, so rows the filter leaves
    out would be marked deleted. A ``scope`` names the columns the filter
    narrows by, so only rows of the scopes in the batch are considered.
    """
    policy = config.change_tracking
    if policy is None or not policy.soft_delete or policy.delete_scope or not where:
        return
    raise PhloConfigError(
        message=(
            f"change_tracking soft_delete on {config.full_table_name} would mark every row "
            f"outside where={where!r} deleted"
        ),
        suggestions=[
            "Give soft_delete a scope naming the columns the where clause narrows by, "
            "for example soft_delete={'scope': ['region']}",
            "Or drop the where clause, or soft_delete",
        ],
    )


def staging_overrides(staging: Path) -> dict[str, Any]:
    """Sling arguments that send the replication to a private parquet file."""
    return {
        "tgt_object": f"file://{staging / 'data.parquet'}",
        "tgt_options": {"format": "parquet"},
        "mode": "full-refresh",
    }


def _sql_literal(value: Any) -> str:
    """Render a bookmark value as a SQL literal for Sling's source filter."""
    if isinstance(value, bool):
        return "TRUE" if value else "FALSE"
    if isinstance(value, int | float):
        return repr(value)
    if isinstance(value, datetime | date):
        value = value.isoformat(sep=" ") if isinstance(value, datetime) else value.isoformat()
    return "'" + str(value).replace("'", "''") + "'"


def incremental_filter(
    *,
    config: ReplicationConfig,
    policies: IngestPolicies,
    table_store: Any,
    branch: str,
    log: Callable[..., Any],
) -> str | None:
    """A source filter that resumes an incremental load from the committed bookmark.

    Staged mode runs Sling as a full refresh into private files, so Sling's own
    bookmark (read from its target) does not exist. The bookmark is the largest
    ``update_key`` already committed to the destination table. It is inclusive
    when rows merge on a key, so a row sharing the boundary value is not lost,
    and exclusive when rows append, so it is not duplicated. Returns ``None``
    for the first load, for non-incremental modes, or when the bookmark cannot
    be trusted: a store that cannot report it, or an ``update_key`` that the
    ``pii`` policy rewrites.
    """
    if config.mode != "incremental" or not config.update_key:
        return None
    if config.update_key.strip('"`').lower() in {column.lower() for column in policies.pii or {}}:
        log(
            "sling_staged_bookmark_skipped",
            reason="update_key is rewritten by pii, so it cannot be used as a bookmark",
            update_key=config.update_key,
        )
        return None
    if not isinstance(table_store, ColumnBoundTableStore):
        log(
            "sling_staged_bookmark_skipped",
            reason="the table store cannot report a column maximum",
            update_key=config.update_key,
        )
        return None
    known = (
        table_store.observe_table_schema(table_name=config.full_table_name, override_ref=branch)
        if isinstance(table_store, TableSchemaObserver)
        else None
    )
    column = config.update_key if known is None else column_in(config.update_key, known.names)
    bookmark = table_store.max_column_value(
        table_name=config.full_table_name, column=column, override_ref=branch
    )
    if bookmark is None:
        return None
    operator = ">=" if len(config.primary_key) == 1 else ">"
    log("sling_staged_bookmark", update_key=config.update_key, bookmark=str(bookmark))
    return f"{config.update_key} {operator} {_sql_literal(bookmark)}"


def column_in(name: str, columns: Sequence[str]) -> str:
    """Return how ``columns`` spell ``name``, or ``name`` itself when none is it.

    Sling writes a column a warehouse calls ``ORDER_ID`` as ``order_id``, and the
    replication names its keys the way the source does, quoted where it must be.
    """
    name = name.strip('"`')
    if name in columns:
        return name
    same = [column for column in columns if column.lower() == name.lower()]
    return same[0] if len(same) == 1 else name


def _in_staged_names(
    config: ReplicationConfig, policies: IngestPolicies, columns: Sequence[str]
) -> tuple[list[str], IngestPolicies]:
    """Return the key and the policies with the columns named as they were staged.

    Raises: PhloConfigError when a ``pii`` column is not among them, since its
    values may be there under a name the policy does not know.
    """
    pii = {column_in(name, columns): action for name, action in (policies.pii or {}).items()}
    if missing := sorted(set(pii) - set(columns)):
        raise PhloConfigError(
            message=f"pii names {missing[0]!r}, which {config.stream_name} does not have. "
            "Nothing was written",
            suggestions=[f"Its columns are: {', '.join(columns)}"],
        )
    tracking = policies.change_tracking
    if tracking is not None:
        tracking = replace(
            tracking,
            hash_exclude=tuple(column_in(name, columns) for name in tracking.hash_exclude),
            delete_scope=tuple(column_in(name, columns) for name in tracking.delete_scope),
        )
    key = [column_in(name, columns) for name in config.primary_key]
    return key, replace(policies, pii=pii or None, change_tracking=tracking)


def refuse_composite_key(config: ReplicationConfig) -> None:
    """Refuse, before Sling reads the source, a merge that the table store cannot do."""
    if config.mode != "full-refresh" and len(config.primary_key) > 1:
        raise PhloConfigError(
            message="Staged Sling ingestion merges on a single primary_key column",
            suggestions=[
                "Use one primary_key column, or no primary_key to append",
                "Or use mode='full-refresh', which replaces the table",
            ],
        )


def resolve_table_store(runtime: Any) -> Any:
    """Resolve the active table-store provider for ``runtime``."""
    from phlo.application.discovery import discover_capabilities

    discover_capabilities()
    resolution = resolve_capability("table_store", runtime=runtime)
    if resolution is None:
        raise PhloConfigError(
            message="Staged Sling ingestion needs a table_store provider",
            suggestions=[
                f"Install one of: {', '.join(list_capabilities('table_store')) or 'phlo-iceberg'}",
            ],
        )
    return resolution.provider


def commit_staged(
    *,
    staging: Path,
    config: ReplicationConfig,
    policies: IngestPolicies,
    table_store: Any,
    branch: str,
    key: bytes | None,
    log: Callable[..., Any],
) -> dict[str, int]:
    """Read the staged parquet, apply the policies and commit to the table store.

    Raises: PhloConfigError when the table store cannot report or derive schemas,
    SchemaChangeError under ``on_schema_change="freeze"``.
    """
    import pyarrow as pa
    import pyarrow.parquet as pq

    refuse_composite_key(config)
    table_name = config.full_table_name
    tracking = policies.change_tracking
    if tracking is not None:
        # One shared check, before anything is read or written.
        require_change_merge_support(table_store, tracking)
    needs_observer = policies.on_schema_change not in (None, "evolve")
    if needs_observer and not isinstance(table_store, TableSchemaObserver):
        raise PhloConfigError(
            message=(
                f"on_schema_change={policies.on_schema_change!r} needs a table store that "
                "can report its current columns, and the active table store cannot"
            ),
            suggestions=["Use the Iceberg table store, or set on_schema_change='evolve'"],
        )
    if not isinstance(table_store, ArrowSchemaTableStore):
        raise PhloConfigError(
            message="Staged ingestion needs a table store that can derive a schema from Arrow",
            suggestions=["Implement schema_from_arrow on the table_store provider"],
        )

    staged_files = sorted(staging.glob("*.parquet")) or sorted(staging.rglob("*.parquet"))
    if not staged_files:
        # Sling writes no file for no rows, unless SLING_ALLOW_EMPTY is TRUE.
        log("sling_staged_no_rows", table_name=table_name, table="left as it was")
        return {"rows_inserted": 0, "rows_deleted": 0}
    table = pa.concat_tables(
        [pq.read_table(path) for path in staged_files], promote_options="default"
    )
    log("sling_staged_read", table_name=table_name, files=len(staged_files), rows=table.num_rows)
    table = plain_columns(table)
    primary_key, policies = _in_staged_names(config, policies, table.column_names)
    tracking = policies.change_tracking
    known = (
        table_store.observe_table_schema(table_name=table_name, override_ref=branch)
        if isinstance(table_store, TableSchemaObserver)
        else None
    )
    if known is not None:
        table = conform_table(table, known)
    table = apply_arrow_policies(
        table, policies, known_schema=known, table_name=table_name, key=key
    )

    processed = staging / "processed.parquet"
    pq.write_table(table, processed)
    if config.mode != "full-refresh" or tracking is not None:
        require_merge_key_values([processed], primary_key, table_name)
    kwargs = schema_policy_kwargs(
        table_store,
        policies.schema_policy,
        methods=(
            ("ensure_table", "change_merge_parquet")
            if tracking is not None
            else ("ensure_table", "append_parquet", "merge_parquet", "overwrite_parquet")
        ),
    )
    table_store.ensure_table(
        table_name=table_name,
        schema=table_store.schema_from_arrow(table.schema),
        override_ref=branch,
        **kwargs,
    )
    if tracking is not None:
        # The decorator already required exactly one primary_key column.
        log("sling_staged_change_merge", table_name=table_name, **tracking.as_metadata())
        metrics = table_store.change_merge_parquet(
            table_name=table_name,
            data_path=str(processed),
            unique_key=primary_key[0],
            policy=tracking,
            override_ref=branch,
            **kwargs,
        )
        return {name: int(value) for name, value in metrics.items()}
    if config.mode == "full-refresh":
        log("sling_staged_overwrite", table_name=table_name)
        metrics = table_store.overwrite_parquet(
            table_name=table_name, data_path=str(processed), override_ref=branch, **kwargs
        )
    elif primary_key:
        metrics = table_store.merge_parquet(
            table_name=table_name,
            data_path=str(processed),
            unique_key=primary_key[0],
            override_ref=branch,
            **kwargs,
        )
    else:
        metrics = table_store.append_parquet(
            table_name=table_name, data_path=str(processed), override_ref=branch, **kwargs
        )
    return {
        "rows_inserted": int(metrics.get("rows_inserted", 0)),
        "rows_deleted": int(metrics.get("rows_deleted", 0)),
    }


def resolve_key_if_needed(policies: IngestPolicies) -> bytes | None:
    """The pii key when ``pii`` is set; raises before the source is read when absent."""
    return resolve_pii_key() if policies.pii else None
