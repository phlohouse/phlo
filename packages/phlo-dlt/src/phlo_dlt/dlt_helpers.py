"""Shared helper utilities for DLT ingestion execution.

This module provides common utilities used across the DLT ingestion pipeline,
including branch resolution, metadata injection, and
table store operations. These helpers abstract away common patterns to keep
the main executor and decorator logic clean.

Key Functions:
    - :func:`generate_row_id`: Generate unique ULID-based row identifiers
    - :func:`get_branch_from_context`: Resolve target branch from runtime context
    - :func:`get_write_branch_from_context`: Determine effective write branch
    - :func:`inject_metadata_columns`: Add phlo metadata columns to Parquet files
    - :func:`setup_dlt_pipeline`: Configure filesystem-backed DLT pipeline
    - :func:`stage_to_parquet`: Extract data to Parquet via DLT
    - :func:`merge_to_table_store`: Write staged data to table store

Constants:
    - ``DLT_TABLE_STORE_SUPPORT``: Capability support config for refs
    - ``WAP_TAG_KEY``: Tag key for write-audit-publish branch isolation

Metadata Columns:
    The following columns are injected into ingested data:
    - ``_phlo_row_id``: ULID-based unique row identifier
    - ``_phlo_ingested_at``: UTC timestamp of ingestion
    - ``_phlo_partition_date``: Partition date (YYYY-MM-DD)
    - ``_phlo_run_id``: Orchestrator run identifier

See Also:
    - :mod:`phlo_dlt.executor`: Uses these helpers for ingestion execution
    - :mod:`phlo_dlt.decorator`: Orchestrates helper usage
    - DLT documentation: https://dlthub.com/docs

"""

from __future__ import annotations

import contextlib
import hashlib
import logging
import os
import shutil
import tempfile
import threading
import time
from collections.abc import AsyncIterable, Callable, Generator, Iterable, Mapping
from contextlib import contextmanager
from dataclasses import dataclass, replace
from datetime import UTC, datetime, timedelta
from functools import partial
from pathlib import Path
from typing import TYPE_CHECKING, Any, cast

import dlt
import numpy as np
import pandas as pd
import phlo.telemetry as phlo_observe
import pyarrow as pa
import ulid
from dlt.common.schema.typing import TTableSchemaColumns
from phlo.capabilities import CapabilitySupport, resolve_runtime_ref
from phlo.capabilities.change_merge import ChangeMergePolicy, require_change_merge_support
from phlo.capabilities.history import HistoryPolicy
from phlo.capabilities.interfaces import ChangeMergeTableStore, HistoryTableStore, TableStore
from phlo.capabilities.table_store import schema_policy_kwargs
from phlo.config.env import resolve_project_root
from phlo.exceptions import PhloConfigError
from phlo.logging import get_logger, log_event
from phlo.operations.arrow_types import conform_table, differing_widths
from phlo.process_lock import lock_file

from phlo_dlt import telemetry as dlt_telemetry
from phlo_dlt.schema_change import contract_violation
from phlo_dlt.source_state import read_source_state, restore_source_state

if TYPE_CHECKING:
    from dlt.common.pipeline import LoadInfo
    from phlo.capabilities.runtime import DataInterval

    from phlo_dlt.registry import TableConfig

logger = get_logger(__name__)
DLT_TABLE_STORE_SUPPORT = CapabilitySupport(supports_refs=True)
WAP_TAG_KEY = "phlo/wap_branch"
CATALOG_SYSTEM_TAG_KEY = "phlo/catalog_system"


def validate_merge_config(
    merge_strategy: str,
    unique_key: str,
    merge_config: dict[str, Any] | None,
) -> None:
    """Reject unsupported write options without expanding provider defaults."""
    if merge_strategy not in ("append", "merge", "replace", "history"):
        raise PhloConfigError(
            message=f"Invalid merge_strategy: {merge_strategy}",
            suggestions=["Use merge_strategy='append', 'merge', 'replace' or 'history'"],
        )

    if merge_strategy == "history":
        if merge_config is not None and not isinstance(merge_config, dict):
            raise PhloConfigError(message="merge_config must be a dict")
        try:
            HistoryPolicy.from_config(merge_config)
        except ValueError as exc:
            raise PhloConfigError(message=str(exc)) from exc
        return

    if merge_config is None:
        return

    if not isinstance(merge_config, dict):
        raise PhloConfigError(
            message="merge_config must be a dict",
            suggestions=["Pass merge_config={'deduplication': True, ...}"],
        )

    supported_keys = ("deduplication", "deduplication_method", "deduplication_order_by")
    unknown_keys = sorted(set(merge_config) - set(supported_keys))
    if unknown_keys:
        raise PhloConfigError(
            message=f"Unsupported merge_config option(s): {', '.join(unknown_keys)}",
            suggestions=[f"Use only supported keys: {', '.join(supported_keys)}"],
        )

    if "deduplication" in merge_config and not isinstance(merge_config["deduplication"], bool):
        raise PhloConfigError(
            message="merge_config['deduplication'] must be a boolean",
            suggestions=["Use true or false for the deduplication option"],
        )

    supported_methods = ("first", "last")
    method = merge_config.get("deduplication_method")
    if method is not None and (not isinstance(method, str) or method not in supported_methods):
        raise PhloConfigError(
            message=f"Unsupported merge_config deduplication_method: {method!r}",
            suggestions=[
                f"Use one of: {', '.join(supported_methods)} "
                "(optionally with deduplication_order_by set to an ordering column)"
            ],
        )

    order_by = merge_config.get("deduplication_order_by")
    if order_by is not None and not isinstance(order_by, str):
        raise PhloConfigError(
            message="merge_config['deduplication_order_by'] must be a column name string",
            suggestions=[
                'Use e.g. {"deduplication": true, "deduplication_method": "last", '
                '"deduplication_order_by": "updated_at"}'
            ],
        )

    if merge_config.get("deduplication") and not unique_key:
        raise PhloConfigError(
            message="deduplication requires a unique_key",
            suggestions=["Set unique_key parameter to a valid column name"],
        )


def validate_interval_options(
    column: str | None, lookback: timedelta, strategy: str, unique_key: str
) -> None:
    """Reject unsafe interval configurations before extraction or table writes."""
    if lookback < timedelta(0) or (column is None and lookback):
        raise ValueError("Interval lookback requires an interval column and must be nonnegative")
    if column is not None and (not column.strip() or not unique_key.strip() or strategy != "merge"):
        raise ValueError(
            "Interval ingestion requires a nonempty column, unique key, and merge writes"
        )


def apply_data_interval(source: Any, column: str, interval: DataInterval) -> Any:
    """Bound one DLT resource before extraction without reading/writing its cursor.

    DLT's end_value makes incremental filtering stateless. Sources can push the
    same bounds into API/SQL requests; DLT also filters yielded records before
    staging. Multi-resource sources must be bounded explicitly by their author.
    """
    from dlt.extract.resource import DltResource

    if not isinstance(source, DltResource):
        raise PhloConfigError(message="Interval ingestion requires one DLT resource")
    source.apply_hints(
        incremental=dlt.sources.incremental(
            column,
            initial_value=interval.start,
            end_value=interval.end,
            range_start="closed",
            range_end="open",
            allow_external_schedulers=False,
        )
    )
    return source


def generate_row_id() -> str:
    """Return a globally unique ULID string for ingestion metadata.

    The identifier tracks individual rows through the ingestion pipeline.

    Example:
        ```python
        from phlo_dlt.dlt_helpers import generate_row_id

        row_id = generate_row_id()
        print(row_id)  # "01HV8J3K2M4N5P6Q7R8S9T0UV"
        ```

    See Also:
        https://github.com/ulid/spec for ULID specification.

    """
    return str(ulid.ULID())


_CROCKFORD = np.frombuffer(b"0123456789ABCDEFGHJKMNPQRSTVWXYZ", dtype=np.uint8)
_ULID_BITS = 1 << np.arange(4, -1, -1, dtype=np.uint8)


def generate_row_ids(count: int) -> pa.StringArray:
    """Return ``count`` ULID strings as one Arrow array, without a Python object per row.

    Equivalent to ``count`` calls of :func:`generate_row_id` within one
    millisecond: a 48-bit millisecond timestamp, then 80 bits that start
    random and increase by one per row (ULID's monotonic form), so the ids
    sort in row order, in ULID's 26-character Crockford base32 form.
    """
    if count <= 0:
        return pa.array([], type=pa.string())
    stamp = int(time.time() * 1000).to_bytes(6, "big")
    random = os.urandom(10)
    # High 16 random bits stay fixed; the low 64 start below 2**63, so adding
    # the row number cannot carry into them.
    low = int.from_bytes(random[2:], "big") & ((1 << 63) - 1)
    lows = (np.uint64(low) + np.arange(count, dtype=np.uint64)).astype(">u8")
    raw = np.empty((count, 16), dtype=np.uint8)
    raw[:, :6] = np.frombuffer(stamp, dtype=np.uint8)
    raw[:, 6:8] = np.frombuffer(random[:2], dtype=np.uint8)
    raw[:, 8:] = lows.view(np.uint8).reshape(count, 8)
    # 128 bits, left-padded to 130, read as 26 five-bit Crockford digits.
    bits = np.zeros((count, 130), dtype=np.uint8)
    bits[:, 2:] = np.unpackbits(raw, axis=1)
    digits = bits.reshape(count, 26, 5) @ _ULID_BITS
    text = _CROCKFORD[digits]
    offsets = np.arange(0, 26 * count + 1, 26, dtype=np.int32)
    return pa.Array.from_buffers(
        pa.string(), count, [None, pa.py_buffer(offsets), pa.py_buffer(text.tobytes())]
    )


def get_branch_from_context(context: Any) -> str:
    """Return the table-store branch resolved from the runtime context.

    Uses canonical runtime routing via capability support, defaulting to
    "main" when no specific routing is configured.

    Example:
        ```python
        from phlo_dlt.dlt_helpers import get_branch_from_context

        branch = get_branch_from_context(runtime_context)
        print(f"Writing to branch: {branch}")
        ```

    """
    return (
        resolve_runtime_ref(
            context,
            support=DLT_TABLE_STORE_SUPPORT,
            default_ref="main",
        )
        or "main"
    )


def get_write_branch_from_context(context: Any, *, strict_validation: bool) -> str:
    """Return the branch writes should target for the current ingestion run.

    With strict_validation enabled, a WAP (write-audit-publish) branch tag
    on the runtime context takes precedence so data lands on an isolated
    branch first and promotion stays explicit; otherwise the routed target
    branch is returned.

    Example:
        ```python
        from phlo_dlt.dlt_helpers import get_write_branch_from_context

        write_branch = get_write_branch_from_context(
            runtime_context,
            strict_validation=True
        )
        # Returns WAP branch tag value if present, else "main"
        ```

    """
    if strict_validation:
        tags = getattr(context, "tags", {}) or {}
        if isinstance(tags, Mapping):
            wap_branch = tags.get(WAP_TAG_KEY)
            if isinstance(wap_branch, str) and (normalized := wap_branch.strip()):
                return normalized
    return get_branch_from_context(context)


def get_catalog_system_from_context(context: Any) -> str | None:
    """Return the catalogue system owning the run's staging ref, if tagged.

    WAP launches stamp ``phlo/catalog_system`` on the run so ingestion events
    name the catalogue that actually owns the staging ref (``nessie`` for the
    branch strategy, the snapshot catalogue for the snapshot strategy) instead
    of assuming Nessie.

    Example:
        ```python
        from phlo_dlt.dlt_helpers import get_catalog_system_from_context

        system = get_catalog_system_from_context(runtime_context)
        # "nessie", "polaris", or None when the run is not WAP-launched
        ```

    """
    tags = getattr(context, "tags", {}) or {}
    if not isinstance(tags, Mapping):
        return None
    value = tags.get(CATALOG_SYSTEM_TAG_KEY)
    if isinstance(value, str) and (normalized := value.strip()):
        return normalized
    return None


def inject_metadata_columns(
    parquet_path: Path,
    partition_date: str,
    run_id: str,
    log: Any = None,
) -> Path:
    """Append phlo metadata columns to a staged parquet file.

    Rewrites the file in place with four lineage columns: _phlo_row_id
    (unique ULID per row), _phlo_ingested_at (UTC timestamp),
    _phlo_partition_date, and _phlo_run_id. Returns the same path after
    the columns are written. The optional logger reports progress.

    Example:
        ```python
        from pathlib import Path
        from phlo_dlt.dlt_helpers import inject_metadata_columns

        inject_metadata_columns(
            parquet_path=Path("/tmp/data.parquet"),
            partition_date="2024-01-01",
            run_id="run-123",
            log=logger,
        )
        ```

    """
    import pyarrow as pa
    import pyarrow.parquet as pq

    arrow_table = pq.read_table(str(parquet_path))
    num_rows = len(arrow_table)
    logger.debug(
        "dlt_metadata_injection_started",
        parquet_path=str(parquet_path),
        row_count=num_rows,
    )

    if log is not None:
        log.debug(f"Injecting metadata columns into {num_rows} rows")

    ingested_at = datetime.now(UTC)

    row_id_col = generate_row_ids(num_rows)

    ingested_at_col = pa.repeat(pa.scalar(ingested_at, type=pa.timestamp("us", tz="UTC")), num_rows)
    partition_date_col = pa.repeat(pa.scalar(partition_date, type=pa.string()), num_rows)
    run_id_col = pa.repeat(pa.scalar(run_id, type=pa.string()), num_rows)

    arrow_table = arrow_table.append_column("_phlo_row_id", row_id_col)
    arrow_table = arrow_table.append_column("_phlo_ingested_at", ingested_at_col)
    arrow_table = arrow_table.append_column("_phlo_partition_date", partition_date_col)
    arrow_table = arrow_table.append_column("_phlo_run_id", run_id_col)

    pq.write_table(arrow_table, str(parquet_path))

    if log is not None:
        log.debug(
            "Added _phlo_row_id, _phlo_ingested_at, _phlo_partition_date, _phlo_run_id columns"
        )
    logger.debug(
        "dlt_metadata_injection_finished",
        parquet_path=str(parquet_path),
        row_count=num_rows,
    )

    return parquet_path


def _staging_folder() -> Path:
    """The temporary folder for this user's loads of this project.

    Runs of several projects can share a machine, and pipelines are named after the
    table and partition alone: a folder they all used would mix their files.
    """
    user = f"-{os.getuid()}" if hasattr(os, "getuid") else ""
    root = resolve_project_root(None).resolve()
    project = f"{root.name}-{hashlib.sha256(str(root).encode()).hexdigest()[:12]}"
    owner = Path(tempfile.gettempdir()) / f"phlo{user}"
    owner.mkdir(mode=0o700, exist_ok=True)
    return owner / project / "dlt"


@contextmanager
def one_load_at_a_time(pipeline_name: str, log: Any) -> Generator[None]:
    """Hold the staging folder of a pipeline, after a load that has it now is done.

    Two runs can load the same table and partition at once, such as one that a
    person started and one that a new file did. The first to finish would delete
    the rows that the other still has to write, and the older rows could win.
    """
    locks = _staging_folder() / "locks"
    locks.mkdir(parents=True, exist_ok=True)
    name = hashlib.sha256(pipeline_name.encode()).hexdigest()[:32]
    with (locks / name).open("a+", encoding="utf-8") as handle:
        if not lock_file(handle):
            log_event(log, "info", "ingestion_waits_for_another_run", pipeline=pipeline_name)
            while not lock_file(handle):
                time.sleep(0.25)
        yield


def setup_dlt_pipeline(
    pipeline_name: str,
    dataset_name: str,
) -> tuple[Any, Path]:
    """Create a DLT pipeline with a filesystem destination in a temporary folder.

    The pipeline stages extracted data as Parquet files before table store
    loading. Returns the pipeline and its working directory.

    Example:
        ```python
        from phlo_dlt.dlt_helpers import setup_dlt_pipeline

        pipeline, working_dir = setup_dlt_pipeline(
            pipeline_name="users_2024_01_01",
            dataset_name="raw",
        )
        ```

    """
    pipelines_dir = _staging_folder()
    pipelines_dir.mkdir(parents=True, exist_ok=True)
    bucket_url = str((pipelines_dir / "bucket").resolve())
    Path(bucket_url).mkdir(parents=True, exist_ok=True)

    pipeline = dlt.pipeline(
        pipeline_name=pipeline_name,
        destination=dlt.destinations.filesystem(bucket_url=bucket_url),
        dataset_name=dataset_name,
        pipelines_dir=str(pipelines_dir),
    )

    return pipeline, pipelines_dir / pipeline_name


@dataclass(frozen=True)
class DltStagingResult:
    """Carry staged paths, timing and explicit load evidence from one extraction."""

    parquet_paths: list[Path]
    elapsed_seconds: float
    load_info: LoadInfo
    source_state: dict[str, Any] | None = None
    discard: Callable[[], None] = lambda: None
    """Delete what staging left on disk, once the rows are in the table."""


class DltStagingError(RuntimeError):
    """Retain returned load evidence when staging rejects a completed load."""

    def __init__(self, message: str, load_info: LoadInfo | None) -> None:
        super().__init__(message)
        self.load_info = load_info


def extract_to_parquet(
    dlt_source: Any,
    *,
    pipeline_name: str,
    log: Any,
    allow_empty: bool = False,
    source_state: Mapping[str, Any] | None = None,
) -> DltStagingResult:
    """Extract into an isolated filesystem dataset with explicit load evidence.

    Bind the dataset and relative job root to this pipeline's identity, not
    its asset group. Custom pipelines use ``stage_to_parquet`` directly.

    The run starts from ``source_state``, never from what the staging folder
    remembers, and returns the new state for the caller to keep once its own
    table write succeeds.
    """
    pipeline, staging_root = setup_dlt_pipeline(
        pipeline_name=pipeline_name, dataset_name=pipeline_name
    )
    # A run that was killed can leave extracted rows behind. DLT would load those
    # and ignore what the source returns now, so every run starts without them.
    pipeline.abort_packages()
    restore_source_state(pipeline, source_state or {})
    _forget_stored_columns(pipeline)
    staged = stage_to_parquet(log, pipeline, dlt_source, staging_root, allow_empty=allow_empty)
    return replace(
        staged,
        source_state=read_source_state(pipeline),
        discard=partial(_discard_staged, pipeline, staged.parquet_paths),
    )


def with_no_rows(staged: DltStagingResult, store: Any, config: TableConfig) -> DltStagingResult:
    """Stage a file with the table's columns and no rows, for a load that empties the table."""
    import pyarrow.parquet as pq

    schema = _table_schema_for_write(store, config)
    arrow = schema if isinstance(schema, pa.Schema) else schema.as_arrow()
    # phlo writes its own columns on every staged file, so this one starts without them.
    own = {column.name for column in PHLO_LOAD_COLUMNS} if config.phlo_columns else set()
    folder = Path(tempfile.mkdtemp(prefix="phlo-no-rows-"))
    path = folder / "no-rows.parquet"
    pq.write_table(pa.schema([f for f in arrow if f.name not in own]).empty_table(), str(path))

    def discard() -> None:
        shutil.rmtree(folder, ignore_errors=True)
        staged.discard()

    return replace(staged, parquet_paths=[path], discard=discard)


def _discard_staged(pipeline: Any, parquet_paths: list[Path]) -> None:
    """Delete a finished load's files, which would otherwise pile up run after run.

    That is the staged rows and DLT's own copy of them. Nothing reads either
    again: the source state is kept beside the project.
    """
    folders = {path.parent for path in parquet_paths}
    folders.update((Path(pipeline.working_dir) / "load" / "loaded").glob("*"))
    bucket = getattr(pipeline.destination, "config_params", {}).get("bucket_url")
    if bucket:
        folders.add(Path(bucket) / pipeline.dataset_name)
    for folder in folders:
        shutil.rmtree(folder, ignore_errors=True)


def _forget_stored_columns(pipeline: Any) -> None:
    """Describe this load only by what its source returns now.

    DLT keeps the columns of a pipeline's earlier loads and writes each of them,
    as nulls, into every later one. A column that the project has since renamed
    or removed would come back on a retry of the same partition, and the table
    store would refuse it. Incremental state is kept.
    """
    for schema in pipeline.schemas.values():
        names = [table["name"] for table in schema.data_tables(include_incomplete=True)]
        if names:
            schema.drop_tables(names)


def _require_arrow_load_columns() -> None:
    """Make DLT add its load and row identifiers to Arrow and pandas items too.

    DLT adds ``_dlt_load_id`` and ``_dlt_id`` to Python records but, by
    default, not to Arrow tables or DataFrames, its fast path for large
    sources. Every table store requires both columns, so without this an
    Arrow source stages fine and then fails at the merge.
    """
    dlt.config["normalize.parquet_normalizer.add_dlt_load_id"] = True
    dlt.config["normalize.parquet_normalizer.add_dlt_id"] = True


@contextmanager
def _no_column_warnings_for_an_empty_load(pipeline: Any) -> Generator[None]:
    """Hold back DLT's warnings about columns without data, and drop them if no row came.

    A window without rows is an ordinary load, and DLT would warn at length about each
    column that it was told of.
    """
    held: list[logging.LogRecord] = []
    thread = threading.get_ident()

    def pass_on(record: logging.LogRecord) -> bool:
        if record.thread != thread or "did not receive any data during" not in str(record.msg):
            return True
        held.append(record)
        return False

    dlt_logger = logging.getLogger("dlt")
    dlt_logger.addFilter(pass_on)
    try:
        yield
    finally:
        dlt_logger.removeFilter(pass_on)
        if held and _rows_normalized(pipeline):
            for record in held:
                dlt_logger.handle(record)


def _rows_normalized(pipeline: Any) -> bool:
    """Whether the last run read rows; True when DLT cannot tell."""
    trace = getattr(pipeline, "last_trace", None)
    info = getattr(trace, "last_normalize_info", None)
    if info is None:
        return True
    return any(count for table, count in info.row_counts.items() if not table.startswith("_dlt"))


def _run_pipeline(pipeline: Any, dlt_source: Any) -> LoadInfo:
    """Run the staging pipeline, clearing a package that a schema contract rejected."""
    _require_arrow_load_columns()
    try:
        with _no_column_warnings_for_an_empty_load(pipeline):
            return pipeline.run(dlt_source, loader_file_format="parquet")
    except Exception as exc:
        if contract_violation(exc) is not None:
            # A rejected package would otherwise be retried, and the next
            # run's new data ignored, until someone cleared the pipeline.
            pipeline.abort_packages()
        raise


def stage_to_parquet(
    log: Any,
    pipeline: Any,
    dlt_source: Any,
    local_staging_root: Path,
    *,
    allow_empty: bool = False,
) -> DltStagingResult:
    """Stage a preconfigured pipeline and return paths, timing and load evidence.

    Executes the pipeline against the DLT source, failing with RuntimeError
    when DLT returns no load info, reports failed loader jobs, or produces
    no parquet files. Relative output paths are resolved against
    local_staging_root. The logger reports progress.
    Bounded interval callers set ``allow_empty`` because an empty window is
    valid; failed loader jobs still raise in that mode.

    Example:
        ```python
        from phlo_dlt.dlt_helpers import setup_dlt_pipeline, stage_to_parquet

        pipeline, working_dir = setup_dlt_pipeline("users", "raw")
        dlt_source = fetch_users_source()
        staged = stage_to_parquet(
            logger, pipeline, dlt_source, working_dir
        )
        ```

    """
    start_time = time.time()
    logger.debug(
        "dlt_stage_to_parquet_started",
        pipeline_name=getattr(pipeline, "pipeline_name", ""),
    )

    # DLT staging is nested work in the enclosing Dagster run. Keep the load
    # identity as an invocation rather than creating a second observer run.
    with (
        dlt_telemetry.dlt_pipeline_scope(pipeline),
        dlt_telemetry.dlt_pipeline_run(pipeline) as dlt_run,
    ):
        phlo_observe.bind_run_entity(dlt_run)
        dlt_run.set_correlation(
            invocation_id=f"{getattr(pipeline, 'pipeline_name', 'dlt')}-{ulid.ULID()}"
        )
        load_info = _run_pipeline(pipeline, dlt_source)
        if load_info is None:
            logger.error(
                "dlt_stage_to_parquet_missing_load_info",
                pipeline_name=getattr(pipeline, "pipeline_name", ""),
            )
            raise DltStagingError("DLT pipeline returned no load info", load_info)
        # Best-effort diagnostic hook: stash the load info on the pipeline
        # for later inspection, before the outcome checks so failed loads
        # keep their info. Failure is ignored: it must never break staging.
        with contextlib.suppress(Exception):
            pipeline._phlo_last_load_info = load_info
        load_id = getattr(load_info, "load_id", None)
        if load_id is None:
            # DLT exposes `loads_ids` (list of package load ids), not
            # `load_id`; take the first package id as the run identity.
            for attr in ("loads_ids", "load_ids"):
                load_ids = getattr(load_info, attr, None) or []
                if load_ids:
                    load_id = load_ids[0]
                    break
        if load_id is not None:
            dlt_run.set_correlation(invocation_id=str(load_id))
        dlt_run.set(**dlt_telemetry.dlt_load_info_attributes(load_info))

        # Load-outcome validation lives inside the scope so the stage event
        # records the failure it causes.
        if not load_info.load_packages and not allow_empty:
            logger.error(
                "dlt_stage_to_parquet_missing_load_packages",
                pipeline_name=getattr(pipeline, "pipeline_name", ""),
            )
            raise DltStagingError("DLT pipeline completed without load packages", load_info)
        for load_package in load_info.load_packages:
            failed_jobs = load_package.jobs.get("failed_jobs", [])
            if failed_jobs:
                logger.error(
                    "dlt_stage_to_parquet_failed_jobs",
                    pipeline_name=getattr(pipeline, "pipeline_name", ""),
                    failed_job_count=len(failed_jobs),
                )
                raise DltStagingError("DLT pipeline reported failed loader jobs", load_info)

        parquet_paths, completed_job_count, staged_tables = _completed_parquet(
            load_info, local_staging_root
        )
        _refuse_child_tables(staged_tables, load_info)
        _refuse_other_tables(staged_tables, load_info)
        parquet_paths = [path for path in parquet_paths if _has_rows(path)]
        if not parquet_paths and not allow_empty:
            logger.error(
                "dlt_stage_to_parquet_missing_parquet_output",
                pipeline_name=getattr(pipeline, "pipeline_name", ""),
                completed_job_count=completed_job_count,
            )
            raise DltStagingError(
                "DLT pipeline completed without producing parquet files", load_info
            )

    elapsed = time.time() - start_time
    log.debug(f"DLT staging completed in {elapsed:.2f}s")
    log.debug(f"Parquet staged to {len(parquet_paths)} files")
    logger.debug(
        "dlt_stage_to_parquet_finished",
        pipeline_name=getattr(pipeline, "pipeline_name", ""),
        parquet_path_count=len(parquet_paths),
        parquet_paths=[str(parquet_path) for parquet_path in parquet_paths],
        elapsed_seconds=round(elapsed, 3),
    )

    return DltStagingResult(parquet_paths, elapsed, load_info)


def _completed_parquet(load_info: Any, root: Path) -> tuple[list[Path], int, set[str]]:
    """Return the completed parquet files, the completed job count and their tables."""
    parquet_paths: list[Path] = []
    completed_job_count = 0
    staged_tables: set[str] = set()
    for load_package in load_info.load_packages:
        completed_jobs = load_package.jobs["completed_jobs"]
        completed_job_count += len(completed_jobs)
        for job in completed_jobs:
            if not job.file_path.endswith(".parquet"):
                continue
            table = getattr(getattr(job, "job_file_info", None), "table_name", None)
            if isinstance(table, str):
                staged_tables.add(table)
            parquet_path = Path(job.file_path)
            if not parquet_path.is_absolute():
                parquet_path = (root / parquet_path).resolve()
            parquet_paths.append(parquet_path)
    return parquet_paths, completed_job_count, staged_tables


def _has_rows(parquet_path: Path) -> bool:
    """Say whether a staged file holds rows.

    A source can return a table without rows, such as an empty data frame. DLT
    stages that as a file without the source's columns, so it is no load at all.
    """
    import pyarrow.parquet as pq

    return pq.read_metadata(str(parquet_path)).num_rows > 0


def _refuse_child_tables(tables: set[str], load_info: Any) -> None:
    """Fail when dlt split nested lists into child tables (``<table>__<field>``).

    phlo writes one table per ingestion asset, so a child table's rows would
    be mixed into the parent's load or lost, out of reach of its merge key,
    change detection and soft deletes.
    """
    children = sorted(
        table
        for table in tables
        if "__" in table and any(table.startswith(f"{parent}__") for parent in tables - {table})
    )
    if not children:
        return
    fields = sorted({child.split("__", 1)[1] for child in children})
    logger.error("dlt_stage_to_parquet_child_tables", child_tables=children)
    raise DltStagingError(
        f"dlt split nested data into child table(s) {', '.join(children)}, which phlo "
        "does not load. Keep the nested field(s) "
        f"{', '.join(fields)} in one column: declare them as json "
        f"(dlt.resource(..., columns={{{fields[0]!r}: {{'data_type': 'json'}}}})) or set "
        "max_table_nesting=0 on the resource, or load the child rows as their own asset.",
        load_info,
    )


def _refuse_other_tables(tables: set[str], load_info: Any) -> None:
    """Fail when a source returned rows for several tables.

    phlo writes one table per ingestion asset, so the rows of the others would
    end up in it too, and overwrite its rows wherever the keys are the same.
    """
    if len(tables) <= 1:
        return
    names = sorted(tables)
    logger.error("dlt_stage_to_parquet_several_tables", tables=names)
    raise DltStagingError(
        f"The source returned rows for {len(names)} tables ({', '.join(names)}), and an "
        "ingestion asset loads one. Give each its own asset, and return only its resource "
        f"from the function: source.with_resources({names[0]!r}).",
        load_info,
    )


def _dlt_data_type(arrow_type: Any) -> str | None:
    """Return the DLT data type for a pyarrow type, or None to let DLT infer it."""
    import pyarrow as pa

    checks = (
        (pa.types.is_string, "text"),
        (pa.types.is_large_string, "text"),
        (pa.types.is_boolean, "bool"),
        (pa.types.is_integer, "bigint"),
        (pa.types.is_floating, "double"),
        (pa.types.is_timestamp, "timestamp"),
        (pa.types.is_date, "date"),
        (pa.types.is_time, "time"),
        (pa.types.is_binary, "binary"),
        (pa.types.is_decimal, "decimal"),
    )
    for check, data_type in checks:
        if check(arrow_type):
            return data_type
    return None


PHLO_LOAD_COLUMNS = (
    pa.field("_phlo_row_id", pa.string(), nullable=False),
    pa.field("_phlo_ingested_at", pa.timestamp("us", tz="UTC"), nullable=False),
    pa.field("_phlo_partition_date", pa.string(), nullable=False),
    pa.field("_phlo_run_id", pa.string(), nullable=False),
)


def with_load_columns(schema: Any, *, phlo_columns: bool = True) -> Any:
    """Add the load columns every DLT row carries to a declared table schema.

    DLT writes ``_dlt_load_id`` and ``_dlt_id`` on every row and phlo-dlt adds
    ``_phlo_row_id``, ``_phlo_ingested_at``, ``_phlo_partition_date`` and
    ``_phlo_run_id`` unless ``phlo_columns`` is false. Columns the schema
    already declares are kept as written. A schema that is not a pyarrow
    schema but can convert itself (``as_arrow()``) is converted first; any
    other value is returned unchanged.
    """
    if schema is None:
        return None
    load_columns = [
        pa.field("_dlt_load_id", pa.string(), nullable=False),
        pa.field("_dlt_id", pa.string(), nullable=False),
    ]
    if phlo_columns:
        load_columns += PHLO_LOAD_COLUMNS
    if isinstance(schema, pa.Schema):
        present = set(schema.names)
    else:
        present = {getattr(field, "name", None) for field in getattr(schema, "fields", ())}
    missing = [field for field in load_columns if field.name not in present]
    if not missing:
        return schema
    if not isinstance(schema, pa.Schema):
        as_arrow = getattr(schema, "as_arrow", None)
        if not callable(as_arrow):
            return schema
        schema = as_arrow()
    return pa.schema([*schema, *missing], metadata=schema.metadata)


def rows_as_resource(source: Any, table_schema: Any, name: str) -> Any:
    """Turn rows from a plain Python iterable, DataFrame or Arrow table into a
    DLT resource named after the table.

    DLT cannot name data handed to it directly ("Resource name is missing"),
    so an asset that returns a list of dicts would fail. When ``table_schema``
    is a pyarrow schema, plain rows also get its column types, so DLT never
    guesses a column's type from its first value (a text column whose first
    value looks like a date stays text). DLT sources and resources are
    returned as they are.
    """
    import pyarrow as pa

    if source is None:
        return source
    if hasattr(source, "resources") or callable(getattr(source, "apply_hints", None)):
        return source
    frames = (pd.DataFrame, pa.Table, pa.RecordBatch)
    if isinstance(source, Mapping):
        # An API that answers with one object: one row.
        source = [source]
    rows = (Iterable, AsyncIterable, *frames)
    if isinstance(source, (str, bytes)) or not isinstance(source, rows):
        return source
    if isinstance(source, frames) or not isinstance(table_schema, pa.Schema):
        return dlt.resource(source, name=name)
    columns = {
        schema_field.name: {"data_type": data_type, "nullable": schema_field.nullable}
        for schema_field in table_schema
        # DLT and phlo-dlt write their own load columns after extraction.
        if not schema_field.name.startswith(("_dlt_", "_phlo_"))
        and (data_type := _dlt_data_type(schema_field.type)) is not None
    }
    return dlt.resource(source, name=name, columns=cast(TTableSchemaColumns, columns))


def _hint_for_contract_type(column_dtype: Any) -> str | None:
    """Return the DLT data type a Pandera column needs, or None to let DLT infer it.

    DLT infers a column's type from its first value. JSON writes a whole float as
    ``5`` and a date as text, so without a hint a float column whose first value
    is whole loses the fractions that follow, and a date column stays text.
    """
    from pandera.engines import pandas_engine

    if isinstance(column_dtype, pandas_engine.Date):
        return "date"
    dtype = getattr(column_dtype, "type", column_dtype)
    # Pandas reports object dtype (dates, decimals, ``object``) as a string
    # dtype; forcing those to text staged dates as strings the table rejects.
    if pd.api.types.is_object_dtype(dtype):
        return None
    if pd.api.types.is_string_dtype(dtype):
        return "text"
    return "double" if pd.api.types.is_float_dtype(dtype) else None


def apply_validation_schema_hints(dlt_source: Any, schema_class: type[Any] | None) -> Any:
    """Apply declared types as DLT staging hints, preserving caller hints.

    A resource's existing ``data_type`` hint takes precedence over the
    validation schema. Unhinted string fields are forced to DLT ``text`` so
    ISO-looking values and leading-zero identifiers remain exact strings in
    staged Parquet, float fields to ``double`` and date fields to ``date``.
    Timestamp fields are left to DLT's timestamp inference.
    """
    if schema_class is None:
        return dlt_source
    to_schema = getattr(schema_class, "to_schema", None)
    if not callable(to_schema):
        return dlt_source
    schema = to_schema()
    declared = {
        name: data_type
        for name, column in schema.columns.items()
        if (data_type := _hint_for_contract_type(column.dtype)) is not None
    }
    if not declared:
        return dlt_source

    resources = getattr(dlt_source, "resources", None)
    if isinstance(resources, Mapping):
        source_resources = resources.values()
    elif callable(getattr(dlt_source, "apply_hints", None)):
        source_resources = (dlt_source,)
    else:
        return dlt_source

    for resource in source_resources:
        apply_hints = getattr(resource, "apply_hints", None)
        compute_table_schema = getattr(resource, "compute_table_schema", None)
        if not callable(apply_hints) or not callable(compute_table_schema):
            continue
        current_columns = compute_table_schema().get("columns", {})
        hints = {
            name: {"data_type": data_type}
            for name, data_type in declared.items()
            if current_columns.get(name, {}).get("data_type") is None
        }
        if hints:
            apply_hints(columns=hints)
    return dlt_source


def conform_to_declared_types(parquet_paths: list[Path], table_schema: Any) -> None:
    """Rewrite staged columns in the width the asset declares, where no value changes.

    DLT knows one integer, float, decimal and timestamp type, so a declared
    ``int32``, ``decimal(10, 2)`` or timestamp without a zone never matched what
    it staged, and the table store refused the first load.
    """
    import pyarrow as pa
    import pyarrow.parquet as pq

    if not isinstance(table_schema, pa.Schema):
        return
    for path in parquet_paths:
        if not differing_widths(pq.read_schema(str(path)), table_schema):
            continue
        pq.write_table(conform_table(pq.read_table(str(path)), table_schema), str(path))


def _coerce_parquet_to_table_schema(parquet_file: Path, table_schema: Any, table_name: str) -> Path:
    """Project staged columns for providers that do not own schema alignment."""
    import tempfile

    import pyarrow as pa
    import pyarrow.compute as pc
    import pyarrow.parquet as pq
    from pyiceberg.types import (
        BooleanType,
        DateType,
        DecimalType,
        DoubleType,
        LongType,
        StringType,
        TimestamptzType,
    )

    arrow_table = pq.read_table(str(parquet_file))
    num_rows = len(arrow_table)

    def table_store_type_to_arrow_type(table_type: object) -> pa.DataType:
        """Map the legacy provider's primitive types to Arrow."""
        if isinstance(table_type, StringType):
            return pa.string()
        if isinstance(table_type, LongType):
            return pa.int64()
        if isinstance(table_type, DoubleType):
            return pa.float64()
        if isinstance(table_type, BooleanType):
            return pa.bool_()
        if isinstance(table_type, TimestamptzType):
            return pa.timestamp("us", tz="UTC")
        if isinstance(table_type, DateType):
            return pa.date32()
        if isinstance(table_type, DecimalType):
            return pa.decimal128(table_type.precision, table_type.scale)
        return pa.string()

    if isinstance(table_schema, pa.Schema):
        desired_fields = list(table_schema)
        desired_names = table_schema.names

        def resolve_target_type(field: Any) -> pa.DataType:
            return field.type
    else:
        desired_fields = list(table_schema.fields)
        desired_names = [field.name for field in desired_fields]

        def resolve_target_type(field: Any) -> pa.DataType:
            return table_store_type_to_arrow_type(field.field_type)

    columns: list[pa.Array] = []
    for field in desired_fields:
        name = field.name
        target_type = resolve_target_type(field)
        if name in arrow_table.column_names:
            col = arrow_table[name]
            try:
                casted = pc.cast(col, target_type)
            except Exception:
                logger.warning(
                    "dlt_merge_schema_cast_fallback",
                    table_name=table_name,
                    column_name=name,
                    target_type=str(target_type),
                )
                casted = pc.cast(pc.cast(col, pa.string()), target_type)
            columns.append(casted)
        else:
            columns.append(pa.nulls(num_rows, type=target_type))
    projected = pa.table(columns, names=desired_names)
    temp_dir = tempfile.mkdtemp()
    coerced_path = Path(temp_dir) / "coerced.parquet"
    pq.write_table(projected, str(coerced_path))
    return coerced_path


def _combine_staged_parquet(parquet_paths: list[Path]) -> list[Path]:
    """Return the staged files as one Parquet file, so the store commits them once.

    DLT can stage a load as several files (file rotation, several load
    packages). Table stores write one file per call, and each call is its own
    catalogue commit, so writing files one at a time leaves part of a load
    published if the process dies between them. Columns missing from some
    files are filled with nulls; types are unified permissively, as one file
    holding every row would be. Files are streamed one at a time.
    """
    if len(parquet_paths) <= 1:
        return list(parquet_paths)
    import pyarrow as pa
    import pyarrow.parquet as pq

    def decoded(schema: pa.Schema) -> pa.Schema:
        # DLT dictionary-encodes its load id in Arrow loads only, so a load
        # that mixes Arrow and row items holds both spellings of one column.
        return pa.schema(
            field.with_type(field.type.value_type) if pa.types.is_dictionary(field.type) else field
            for field in schema
        )

    schema = pa.unify_schemas(
        [decoded(pq.read_schema(str(path))) for path in parquet_paths],
        promote_options="permissive",
    )
    combined = parquet_paths[0].parent / f"phlo-load-{ulid.ULID()}.parquet"
    with pq.ParquetWriter(str(combined), schema) as writer:
        for path in parquet_paths:
            table = pq.read_table(str(path))
            for field in schema:
                if field.name not in table.schema.names:
                    table = table.append_column(field, pa.nulls(len(table), type=field.type))
            writer.write_table(table.select(schema.names).cast(schema))
    logger.debug(
        "dlt_staged_parquet_combined",
        parquet_path_count=len(parquet_paths),
        combined_path=str(combined),
    )
    return [combined]


def change_tracking_policy(
    table_store: Any, table_config: TableConfig, merge_strategy: str
) -> ChangeMergePolicy | None:
    """Return the asset's change-tracking policy once the store is known to carry it out."""
    policy = table_config.change_tracking
    if policy is None:
        return None
    if merge_strategy != "merge":
        raise PhloConfigError(message="change_tracking needs merge_strategy='merge'")
    # One shared check, before anything is written.
    require_change_merge_support(table_store, policy)
    return policy


def _write_method(merge_strategy: str, *, history: bool, tracked: bool) -> str:
    """Name the table-store method a load is written with."""
    if history:
        return "history_parquet"
    if merge_strategy == "append":
        return "append_parquet"
    if merge_strategy == "replace":
        return "overwrite_parquet"
    return "change_merge_parquet" if tracked else "merge_parquet"


def _can_replace(table_store: Any) -> bool:
    """Whether the store implements the replacing write rather than inheriting its refusal."""
    method = getattr(type(table_store), "overwrite_parquet", None)
    return method is not None and method is not TableStore.overwrite_parquet


def _policy_for_write(
    table_store: Any, table_config: TableConfig, merge_strategy: str, parquet_paths: list[Path]
) -> str:
    """Return the schema policy for a write; a replaced table follows its declaration.

    Every row is written again, so a column added to the declared schema can be
    added to the table. One that only the source has is still refused.
    """
    import pyarrow.parquet as pq

    policies = getattr(getattr(table_store, "support", None), "schema_policies", frozenset())
    policy = table_config.schema_policy
    if merge_strategy != "replace" or policy != "strict" or "additive" not in policies:
        return policy
    declared = _table_schema_for_write(table_store, table_config)
    names = {field.name for field in getattr(declared, "fields", declared)}
    staged = {name for path in parquet_paths for name in pq.read_schema(path).names}
    return "additive" if staged <= names else policy


def _table_schema_for_write(table_store: Any, table_config: TableConfig) -> Any:
    """Return the declared table schema, or derive it from the validation schema."""
    if table_config.table_schema is not None:
        return table_config.table_schema
    validation_schema = table_config.validation_schema
    if validation_schema is None:
        raise PhloConfigError(
            message="No schema available for table-store write",
            suggestions=[
                "Set table_schema explicitly in @phlo_ingestion",
                "Or provide validation_schema with a compatible table_store converter",
            ],
        )
    schema_builder = getattr(table_store, "schema_from_validation_schema", None)
    if not callable(schema_builder):
        raise PhloConfigError(
            message="Active table_store cannot derive schema from validation_schema",
            suggestions=[
                "Set table_schema explicitly in @phlo_ingestion",
                "Or implement schema_from_validation_schema on the table_store provider",
            ],
        )
    try:
        schema = schema_builder(validation_schema=validation_schema)
    except TypeError:
        schema = schema_builder(validation_schema)
    if table_config.phlo_columns:
        return schema
    return _without_phlo_columns(schema, set(validation_schema.to_schema().columns))


def _without_phlo_columns(schema: Any, declared: set[str]) -> Any:
    """Leave phlo's own columns out of a derived schema, except those the asset declares."""
    as_arrow = getattr(schema, "as_arrow", None)
    arrow = as_arrow() if callable(as_arrow) else schema
    if not isinstance(arrow, pa.Schema):
        return schema
    added = {column.name for column in PHLO_LOAD_COLUMNS} - declared
    return pa.schema([f for f in arrow if f.name not in added], metadata=arrow.metadata)


def _dedup_kwargs(merge_config: Mapping[str, Any]) -> dict[str, str]:
    """Return the deduplication options a merge passes to the table store."""
    if not bool(merge_config.get("deduplication", False)):
        return {}
    options = {
        "deduplication_method": merge_config.get("deduplication_method"),
        "deduplication_order_by": merge_config.get("deduplication_order_by"),
    }
    return {name: str(value) for name, value in options.items() if value is not None}


def merge_to_table_store(
    log: Any,
    table_store: TableStore,
    table_config: TableConfig,
    parquet_paths: list[Path],
    branch_name: str,
    merge_strategy: str = "merge",
    merge_config: dict[str, Any] | None = None,
) -> dict[str, int]:
    """Write staged parquet via append, merge, replace, or an atomic history batch.

    Ensures the destination table exists (deriving its schema from
    table_config when necessary), coerces each parquet file to the table
    schema, then appends or upserts per merge_strategy on branch_name.
    History sends every unprojected file to an opted-in provider together and
    also reports rows_skipped and rows_conflicting. Raises
    PhloConfigError for invalid write options or when no schema is available
    or derivable. Options are checked before any provider mutation.

    Example:
        ```python
        from phlo_dlt.dlt_helpers import merge_to_table_store

        metrics = merge_to_table_store(
            logger,
            table_store=iceberg_store,
            table_config=user_table_config,
            parquet_paths=[Path("/tmp/data.parquet")],
            branch_name="main",
            merge_strategy="merge",
        )
        print(f"Inserted {metrics['rows_inserted']} rows")
        ```

    """
    validate_merge_config(merge_strategy, table_config.unique_key, merge_config)
    merge_config = merge_config or {}
    table_name = table_config.full_table_name
    history_policy = None
    if merge_strategy == "history":
        history_policy = HistoryPolicy.from_config(merge_config)
        if not getattr(
            getattr(table_store, "support", None), "supports_history", False
        ) or not isinstance(table_store, HistoryTableStore):
            raise PhloConfigError(message="Active table store does not support atomic history mode")
    if merge_strategy == "replace" and not _can_replace(table_store):
        raise PhloConfigError(
            message="The active table store cannot replace every row of a table",
            suggestions=["Use merge_strategy='merge', or another table store"],
        )
    change_policy = change_tracking_policy(table_store, table_config, merge_strategy)
    policies = getattr(getattr(table_store, "support", None), "schema_policies", frozenset())
    policy_kwargs = schema_policy_kwargs(
        table_store,
        _policy_for_write(table_store, table_config, merge_strategy, parquet_paths),
        methods=(
            "ensure_table",
            _write_method(
                merge_strategy,
                history=history_policy is not None,
                tracked=change_policy is not None,
            ),
        ),
    )
    logger.debug(
        "dlt_merge_to_table_store_started",
        table_name=table_name,
        branch_name=branch_name,
        merge_strategy=merge_strategy,
        parquet_path_count=len(parquet_paths),
        merge_config_keys=sorted(merge_config.keys()),
    )

    log.debug(f"Ensuring destination table {table_name} exists on branch {branch_name}...")
    table_schema = _table_schema_for_write(table_store, table_config)
    table_store.ensure_table(
        table_name=table_name,
        schema=table_schema,
        partition_spec=table_config.partition_spec,
        override_ref=branch_name,
        **policy_kwargs,
    )

    if history_policy is not None:
        assert isinstance(table_store, HistoryTableStore)
        return table_store.history_parquet(
            table_name=table_name,
            data_paths=parquet_paths,
            policy=history_policy,
            override_ref=branch_name,
            schema_policy=table_config.schema_policy,
        )

    # Opted-in providers own alignment. Never hide drift or unsafe casts from them.
    coerced_parquet_paths = (
        parquet_paths
        if policies
        else [
            _coerce_parquet_to_table_schema(parquet_path, table_schema, table_name)
            for parquet_path in parquet_paths
        ]
    )
    # One write per staged file would commit each file separately, so a crash
    # between commits publishes part of the load. Write the load as one batch.
    coerced_parquet_paths = _combine_staged_parquet(coerced_parquet_paths)
    merge_metrics = {"rows_inserted": 0, "rows_deleted": 0}

    if merge_strategy == "append":
        log.debug(f"Appending data to destination table on branch {branch_name}...")
        for parquet_path in coerced_parquet_paths:
            file_metrics = table_store.append_parquet(
                table_name=table_name,
                data_path=str(parquet_path),
                override_ref=branch_name,
                **policy_kwargs,
            )
            merge_metrics["rows_inserted"] += file_metrics.get("rows_inserted", 0)
            merge_metrics["rows_deleted"] += file_metrics.get("rows_deleted", 0)
        log.info(f"Appended {merge_metrics['rows_inserted']} rows to {table_name}")
    elif merge_strategy == "replace":
        # The staged files were combined into one, so this is one commit: readers see
        # every old row or every new one.
        (parquet_path,) = coerced_parquet_paths
        merge_metrics.update(
            table_store.overwrite_parquet(
                table_name=table_name,
                data_path=str(parquet_path),
                override_ref=branch_name,
                **policy_kwargs,
            )
        )
        log.info(f"Replaced {table_name} with {merge_metrics['rows_inserted']} rows")
    else:
        log.debug(
            f"Merging data to destination table on branch {branch_name} (idempotent upsert)..."
        )
        write_kwargs: dict[str, Any] = {
            "table_name": table_name,
            "unique_key": table_config.unique_key,
            "override_ref": branch_name,
            **policy_kwargs,
            **_dedup_kwargs(merge_config),
        }
        if change_policy is not None:
            merge_metrics.update(rows_updated=0, rows_unchanged=0)
        for parquet_path in coerced_parquet_paths:
            if change_policy is not None:
                assert isinstance(table_store, ChangeMergeTableStore)
                file_metrics = table_store.change_merge_parquet(
                    data_path=str(parquet_path), policy=change_policy, **write_kwargs
                )
            else:
                file_metrics = table_store.merge_parquet(
                    data_path=str(parquet_path), **write_kwargs
                )
            for metric in merge_metrics:
                merge_metrics[metric] += file_metrics.get(metric, 0)
        log.info(
            f"Merged {merge_metrics['rows_inserted']} rows to {table_name} "
            + f"(deleted {merge_metrics['rows_deleted']} existing duplicates)"
        )
    logger.debug(
        "dlt_merge_to_table_store_finished",
        table_name=table_name,
        merge_strategy=merge_strategy,
        rows_inserted=merge_metrics.get("rows_inserted"),
        rows_deleted=merge_metrics.get("rows_deleted"),
    )
    return merge_metrics
