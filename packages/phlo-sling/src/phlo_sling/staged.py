"""Staged load: Sling writes private parquet, Phlo applies policies, then commits.

Used when a replication sets ``pii`` or ``on_schema_change``. Sling never writes
to a queryable table in this mode. Its output goes to a private temporary
directory that is deleted whether the commit succeeds or not.
"""

from __future__ import annotations

import shutil
import tempfile
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

from phlo.capabilities import list_capabilities, resolve_capability
from phlo.capabilities.interfaces import ArrowSchemaTableStore, TableSchemaObserver
from phlo.capabilities.table_store import schema_policy_kwargs
from phlo.exceptions import PhloConfigError
from phlo.ingest_policies import (
    IngestPolicies,
    apply_arrow_policies,
    resolve_pii_key,
)

from phlo_sling.registry import ReplicationConfig


@contextmanager
def private_staging_dir() -> Iterator[Path]:
    """A temporary directory that only this process can read, removed on exit."""
    path = Path(tempfile.mkdtemp(prefix="phlo-sling-stage-"))
    path.chmod(0o700)
    try:
        yield path
    finally:
        shutil.rmtree(path, ignore_errors=True)


def staging_overrides(staging: Path) -> dict[str, Any]:
    """Sling arguments that send the replication to a private parquet file."""
    return {
        "tgt_object": f"file://{staging / 'data.parquet'}",
        "tgt_options": {"format": "parquet"},
        "mode": "full-refresh",
    }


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

    table_name = config.full_table_name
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
        return {"rows_inserted": 0, "rows_deleted": 0}
    table = pa.concat_tables(
        [pq.read_table(path) for path in staged_files], promote_options="default"
    )
    known = (
        table_store.observe_table_schema(table_name=table_name, override_ref=branch)
        if isinstance(table_store, TableSchemaObserver)
        else None
    )
    table = apply_arrow_policies(
        table, policies, known_schema=known, table_name=table_name, key=key
    )

    processed = staging / "processed.parquet"
    pq.write_table(table, processed)
    kwargs = schema_policy_kwargs(
        table_store,
        policies.schema_policy,
        methods=("ensure_table", "append_parquet", "merge_parquet", "overwrite_parquet"),
    )
    table_store.ensure_table(
        table_name=table_name,
        schema=table_store.schema_from_arrow(table.schema),
        override_ref=branch,
        **kwargs,
    )
    if config.mode == "full-refresh":
        log("sling_staged_overwrite", table_name=table_name)
        metrics = table_store.overwrite_parquet(
            table_name=table_name, data_path=str(processed), override_ref=branch, **kwargs
        )
    elif len(config.primary_key) == 1:
        metrics = table_store.merge_parquet(
            table_name=table_name,
            data_path=str(processed),
            unique_key=config.primary_key[0],
            override_ref=branch,
            **kwargs,
        )
    elif not config.primary_key:
        metrics = table_store.append_parquet(
            table_name=table_name, data_path=str(processed), override_ref=branch, **kwargs
        )
    else:
        raise PhloConfigError(
            message="Staged Sling ingestion merges on a single primary_key column",
            suggestions=["Use one primary_key column, or no primary_key to append"],
        )
    return {
        "rows_inserted": int(metrics.get("rows_inserted", 0)),
        "rows_deleted": int(metrics.get("rows_deleted", 0)),
    }


def resolve_key_if_needed(policies: IngestPolicies) -> bytes | None:
    """The pii key when ``pii`` is set; raises before the source is read when absent."""
    return resolve_pii_key() if policies.pii else None
