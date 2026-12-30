"""``@phlo.ingest.files``: declare a folder, bucket, SFTP site or mailbox as a source.

One declaration makes two ingestion assets, both loaded through the DLT
engine so every ingestion policy (``pii``, ``retention``, ``approve``, WAP,
quality checks) works as it does for ``@phlo.ingest.dlt``:

- ``files_<name>`` writes ``<name>_files``, the catalogue: one row per file,
  attachment and archive member, with its version, parser and metadata.
- ``files_<name>_content`` writes ``<name>_file_content``: the text and
  table rows extracted from each file version.

A parser named in ``parsers=`` can fill tables of its own, such as one for each
kind of workbook. Each is an asset of its own, ``files_<table>``. The content
asset is left out when such parsers read every file.

By default a sensor checks the location every minute and runs both when a
file was added, changed or deleted; ``cron=`` schedules runs as well or
instead.
"""

from __future__ import annotations

import itertools
import re
from collections import Counter
from dataclasses import replace
from datetime import timedelta
from typing import TYPE_CHECKING, Any, Literal, cast

import pyarrow as pa
from phlo.capabilities import AssetSpec, RunResult, RuntimeContext, WatchSpec
from phlo.capabilities.asset_roles import FULL_REFRESH_TAG, SUPPORTED
from phlo.capabilities.full_refresh import is_full_refresh
from phlo.capabilities.interfaces import TableStateObserver
from phlo.capabilities.resolver import resolve_capability
from phlo.capabilities.runtime import resolve_runtime_ref
from phlo.exceptions import PhloConfigError
from phlo.plugins.base import IngestionProviderPlugin, RowAssetRequest, loads_python_rows

from phlo_files.locations import redact, validate_location
from phlo_files.parsing import FilledTable, ParserError
from phlo_files.source import (
    CATALOGUE_SCHEMA,
    CONTENT_SCHEMA,
    ORIGIN_COLUMNS,
    FilesSource,
    FilesSourceConfig,
    table_part,
)

if TYPE_CHECKING:
    from collections.abc import Callable, Iterable, Iterator, Mapping, Sequence

    from phlo.contracts import SLA, Consumer

_FILE_ASSETS: list[AssetSpec] = []
NAME_PATTERN = re.compile(r"^[a-z][a-z0-9_]{0,62}$")


def get_file_assets() -> list[AssetSpec]:
    """Return the assets every ``@phlo.ingest.files`` declaration registered."""
    return list(_FILE_ASSETS)


def clear_file_assets() -> None:
    """Forget registered file assets (plugin reloads and tests)."""
    _FILE_ASSETS.clear()


def row_engine(name: str | None = None) -> IngestionProviderPlugin:
    """Return the installed ingestion engine that loads the rows phlo-files produces.

    Any engine that declares it can load rows from Python qualifies; the
    files package names none. With more than one installed, ``engine=``
    chooses.
    """
    from phlo.plugins.discovery._plugin_loading import discover_plugins
    from phlo.plugins.discovery.registry import get_global_registry

    discover_plugins(plugin_type="ingestion_provider", auto_register=True)
    registry = get_global_registry()
    capable = {
        provider_name: plugin
        for provider_name in registry.list("ingestion_provider")
        if (plugin := registry.get("ingestion_provider", provider_name)) is not None
        and isinstance(plugin, IngestionProviderPlugin)
        and loads_python_rows(plugin)
    }
    if name is not None:
        if name not in capable:
            raise PhloConfigError(
                message=f"files: ingestion engine {name!r} cannot load rows from Python",
                suggestions=[f"Installed engines that can: {', '.join(sorted(capable)) or 'none'}"],
            )
        return capable[name]
    if len(capable) == 1:
        return next(iter(capable.values()))
    if not capable:
        raise PhloConfigError(
            message="files: no installed ingestion engine can load rows from Python",
            suggestions=["Install one, for example `uv add phlo-dlt`"],
        )
    raise PhloConfigError(
        message="files: more than one ingestion engine can load these rows",
        suggestions=[f"Choose one with engine=, one of: {', '.join(sorted(capable))}"],
    )


def _rows_or_none(rows: Iterator[dict[str, Any]]) -> Iterable[dict[str, Any]] | None:
    """Return None when there are no rows, so the engine records a run with no data."""
    first = next(rows, None)
    if first is None:
        return None
    return itertools.chain([first], rows)


def _watch_seconds(watch: bool | int | timedelta) -> int | None:
    if watch is False:
        return None
    if watch is True:
        return 60
    seconds = int(watch.total_seconds()) if isinstance(watch, timedelta) else int(watch)
    if seconds < 10:
        raise PhloConfigError(message="files: watch must be at least 10 seconds")
    return seconds


def _pii_for(pii: Mapping[str, Any] | None, columns: Sequence[str]) -> dict[str, Any] | None:
    """Return the part of the ``pii`` policy about a table's own columns."""
    return {key: value for key, value in (pii or {}).items() if key in columns} or None


def _refuse_unknown_pii(pii: Mapping[str, Any] | None, tables: Mapping[str, Sequence[str]]) -> None:
    known = {column for columns in tables.values() for column in columns}
    if unknown := sorted(set(pii or {}) - known):
        raise PhloConfigError(
            message=f"files: pii names {unknown[0]!r}, which none of the tables has",
            suggestions=[
                f"Columns of {table}: {', '.join(cols)}" for table, cols in tables.items()
            ],
        )


def _checked_tables(source: FilesSource) -> list[tuple[str, FilledTable]]:
    """Return the tables that this source's parsers fill, refusing ones that would clash."""
    try:
        filled = source.filled()
    except ParserError as exc:
        raise PhloConfigError(message=f"files: {exc}") from exc
    names = Counter(table.name for _, table in filled)
    own = {f"{source.config.name}_files", f"{source.config.name}_file_content"}
    for _, table in filled:
        if names[table.name] > 1 or table.name in own:
            raise PhloConfigError(
                message=f"files: {source.config.name} would fill the table {table.name} twice",
                suggestions=["Name each parser that fills it in parsers= only once"],
            )
        if taken := {field.name for field in ORIGIN_COLUMNS} & set(table.schema.names):
            raise PhloConfigError(
                message=f"files: {table.name} cannot have a column {sorted(taken)[0]!r}, "
                "which phlo fills itself",
                suggestions=["Give that field another name"],
            )
    return filled


def _refuse_taken(name: str, keys: Iterable[str]) -> None:
    """Refuse an asset that another files source of the project already has."""
    taken = {spec.key: str(spec.metadata["files/source"]) for spec in _FILE_ASSETS}
    for key in keys:
        if taken.get(key, name) != name:
            raise PhloConfigError(
                message=f"files: {name} and {taken[key]} both have the asset {key}",
                suggestions=[
                    "Give one source another name, or read both folders with one source",
                ],
            )


def _split_retention(
    retention: Mapping[str, Any] | None,
) -> tuple[Mapping[str, Any] | None, Mapping[str, Any] | None]:
    if not retention:
        return None, None
    column = retention.get("column")
    on_catalogue = column in CATALOGUE_SCHEMA.names
    on_content = column in CONTENT_SCHEMA.names
    if not on_catalogue and not on_content:
        raise PhloConfigError(
            message=f"files: retention column {column!r} is in neither table",
            suggestions=["Use changed_at for the catalogue or extracted_at for the content table"],
        )
    return (retention if on_catalogue else None), (retention if on_content else None)


def files(
    name: str,
    location: str,
    *,
    include: Sequence[str] = (),
    exclude: Sequence[str] = (),
    credentials: Mapping[str, str] | None = None,
    options: Mapping[str, Any] | None = None,
    parsers: Mapping[str, str] | None = None,
    group: str = "files",
    watch: bool | int | timedelta = True,
    cron: str | None = None,
    max_file_bytes: int = 100 * 1024 * 1024,
    max_parts_per_file: int | None = 1_000_000,
    namespace: str | None = None,
    owner: str | None = None,
    consumers: list[Consumer | str] | None = None,
    sla: SLA | None = None,
    freshness_hours: tuple[int, int] | None = None,
    layer: Literal["bronze", "silver", "gold"] | None = None,
    pii: Mapping[str, Literal["hash", "drop", "redact"]] | None = None,
    retention: Mapping[str, Any] | None = None,
    approve: bool = False,
    capabilities: dict[str, str] | None = None,
    engine: str | None = None,
    max_runtime_seconds: int = 3600,
    max_retries: int = 3,
    retry_delay_seconds: int = 30,
) -> Callable[[Callable[..., Any]], Callable[..., Any]]:
    """Declare a location whose files are catalogued and extracted into tables.

    ``location`` is a folder (a relative path is inside the project), or a
    ``s3://``, ``gs://``, ``az://``, ``sftp://``, ``imaps://`` or ``imap://``
    URL. ``credentials`` maps credential names to values, normally
    ``${NAME}`` references to project secrets (``phlo secrets set NAME``);
    nothing is assumed when it is omitted. ``include`` and ``exclude`` are
    globs matched against the path inside the location or the file name.

    ``parsers`` maps a glob to an installed parser name, overriding the
    automatic choice. Files no parser reads are still catalogued, with
    status ``unparsed``. Files over ``max_file_bytes`` are catalogued with
    status ``too_large`` and not read.

    A parser named in ``parsers`` may fill tables of its own. Each load reads
    all of its files and replaces those tables whole, and fails, leaving them as
    they were, while one of the files cannot be read.

    ``pii`` and ``retention`` apply to whichever table has the named column,
    for example ``pii={"text": "redact"}`` or
    ``retention={"column": "extracted_at", "keep": "400d"}``.

    ``engine`` names the ingestion engine that writes the tables when more
    than one installed engine can load rows from Python.

    The decorated function is optional work per file: called with the file's
    :class:`~phlo_files.parsing.FileInfo` and its parsed metadata, it may
    return more metadata to record (a customer id from the path, say), or
    None. A function without parameters is never called.
    """
    if not isinstance(name, str) or not NAME_PATTERN.match(name):
        raise PhloConfigError(
            message=f"files: name {name!r} must be lower case letters, digits and underscores",
        )
    scheme = validate_location(location)
    watch_seconds = _watch_seconds(watch)
    if max_file_bytes < 1:
        raise PhloConfigError(message="files: max_file_bytes must be positive")
    retention_catalogue, retention_content = _split_retention(retention)

    def decorator(func: Callable[..., Any]) -> Callable[..., Any]:
        config = FilesSourceConfig(
            name=name,
            location=location,
            include=tuple(include),
            exclude=tuple(exclude),
            credentials=dict(credentials or {}),
            options=dict(options or {}),
            parsers=dict(parsers or {}),
            max_file_bytes=max_file_bytes,
            max_parts_per_file=max_parts_per_file,
            hook=func,
        )
        source = FilesSource(config)
        filled = _checked_tables(source)
        _refuse_unknown_pii(
            pii,
            {
                f"{name}_files": CATALOGUE_SCHEMA.names,
                f"{name}_file_content": CONTENT_SCHEMA.names,
                **{table.name: table.schema.names for _, table in filled},
            },
        )
        catalogue_key = f"files_{name}"
        content_key = f"files_{name}_content"
        refresh: dict[str, bool] = {}
        loader = row_engine(engine)

        def catalogue() -> Iterable[Mapping[str, Any]] | None:
            return _rows_or_none(
                source.catalogue_rows(full_refresh=refresh.get("catalogue", False))
            )

        def content() -> Iterable[Mapping[str, Any]] | None:
            return _rows_or_none(source.content_rows(full_refresh=refresh.get("content", False)))

        shared: dict[str, Any] = {
            key: value
            for key, value in {
                "namespace": namespace,
                "owner": owner,
                "consumers": consumers,
                "sla": sla,
                "freshness_hours": freshness_hours,
                "layer": layer,
                "approve": approve,
                "capabilities": capabilities,
                "max_runtime_seconds": max_runtime_seconds,
                "max_retries": max_retries,
                "retry_delay_seconds": retry_delay_seconds,
            }.items()
            if value is not None
        }
        catalogue_spec = loader.build_row_asset(
            RowAssetRequest(
                fn=catalogue,
                table_name=f"{name}_files",
                unique_key="file_id",
                table_schema=CATALOGUE_SCHEMA,
                asset_key=catalogue_key,
                group=group,
                description=func.__doc__
                or f"Catalogue of the files in {redact(location)}: one row per file.",
                options={
                    **shared,
                    "cron": cron,
                    "pii": _pii_for(pii, CATALOGUE_SCHEMA.names),
                    "retention": retention_catalogue,
                },
            )
        )
        content_spec = loader.build_row_asset(
            RowAssetRequest(
                fn=content,
                table_name=f"{name}_file_content",
                unique_key="content_id",
                table_schema=CONTENT_SCHEMA,
                asset_key=content_key,
                group=group,
                description=f"Text and table rows extracted from the files in {redact(location)}.",
                options={
                    **shared,
                    "pii": _pii_for(pii, CONTENT_SCHEMA.names),
                    "retention": retention_content,
                },
            )
        )

        def table_spec(parser: str, table: FilledTable) -> AssetSpec:
            return loader.build_row_asset(
                RowAssetRequest(
                    fn=lambda: source.table_rows(parser, table.name),
                    table_name=table.name,
                    unique_key="row_key",
                    table_schema=pa.schema([*ORIGIN_COLUMNS, *table.schema]),
                    asset_key=f"files_{table.name}",
                    group=group,
                    description=table.description
                    or f"What {parser} reads from the files in {redact(location)}.",
                    replace=True,
                    options={**shared, "pii": _pii_for(pii, table.schema.names)},
                )
            )

        table_specs = {table.name: table_spec(parser, table) for parser, table in filled}
        with_content = source.has_content()
        keys = [catalogue_key, *(spec.key for spec in table_specs.values())]
        _refuse_taken(name, [*keys, content_key] if with_content else keys)
        watch_spec = (
            WatchSpec(
                fn=source.change_key,
                interval_seconds=watch_seconds,
                with_assets=(
                    *([content_key] if with_content else []),
                    *(spec.key for spec in table_specs.values()),
                ),
            )
            if watch_seconds is not None
            else None
        )
        common_metadata = {
            "phlo/source_kind": "files",
            "files/source": name,
            "files/location": redact(location),
            "files/location_scheme": scheme,
            "files/watch_seconds": watch_seconds,
        }
        _FILE_ASSETS.append(
            _own(catalogue_spec, source, "catalogue", refresh, common_metadata, watch=watch_spec)
        )
        downstream = {"content": content_spec} if with_content else {}
        downstream |= {table_part(table): spec for table, spec in table_specs.items()}
        for part, spec in downstream.items():
            _FILE_ASSETS.append(
                _own(spec, source, part, refresh, common_metadata, deps=[catalogue_key])
            )
        cast(Any, func)._phlo_files_source = source
        cast(Any, func)._phlo_asset_keys = (
            catalogue_key,
            *(spec.key for spec in downstream.values()),
        )
        return func

    return decorator


def _destination(runtime: RuntimeContext, table_name: str | None) -> tuple[str | None, bool]:
    """The ref that this run writes to, and whether the table is known not to exist there.

    The kept state says which files are loaded, but not into which store. A
    dropped table, or a project moved to a store its rows were not copied to,
    would otherwise stay empty while every run reports nothing new.
    """
    from phlo.application.discovery import discover_capabilities

    discover_capabilities()
    resolution = resolve_capability("table_store", runtime=runtime)
    if table_name is None or resolution is None:
        return None, False
    ref = resolve_runtime_ref(runtime, support=resolution.support)
    store = resolution.provider
    if not isinstance(store, TableStateObserver):
        return ref, False
    try:
        observed = store.observe_table_state(table_name=table_name, override_ref=ref)
    except Exception:  # noqa: BLE001  # reason: the write itself reports a store that is down
        return ref, False
    state = observed.get("state") if isinstance(observed, dict) else observed.state
    return ref, state == "absent"


def _own(
    spec: AssetSpec,
    source: FilesSource,
    part: str,
    refresh: dict[str, bool],
    metadata: Mapping[str, Any],
    *,
    watch: WatchSpec | None = None,
    deps: list[str] | None = None,
) -> AssetSpec:
    """Make a DLT-built asset a files asset whose state moves only after a good write."""
    assert spec.run is not None
    inner = spec.run.fn

    def run(runtime: RuntimeContext) -> Iterator[RunResult]:
        source.ref, missing = _destination(runtime, spec.metadata.get("phlo/relation"))
        refresh[part] = missing or is_full_refresh(runtime.tags, spec.key)
        succeeded = False
        try:
            yield from inner(runtime)
            succeeded = True
        finally:
            if succeeded:
                source.commit(part)
            else:
                source.discard(part)

    return replace(
        spec,
        kinds={"files", "table_store"},
        tags={**spec.tags, "source": "files", FULL_REFRESH_TAG: SUPPORTED},
        metadata={**spec.metadata, **metadata, "files/table": part},
        deps=[*spec.deps, *(deps or [])],
        run=replace(spec.run, fn=run, watch=watch),
    )
