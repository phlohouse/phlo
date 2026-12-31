"""Whether a table grew or shrank more than usual since the load before.

``@phlo.observe(row_count_change=...)`` puts this check on the asset that writes
the table, so it runs after each load. phlo notes the number of rows in
``.phlo/state/row-counts`` and compares the next load with it. A load that
failed the check is not noted, so the one after it is compared with the last
good load again.

A write-audit-publish run or a try writes to a copy of the table. The copy is
compared with the live table and nothing is noted, because nobody knows yet
whether it is published.
"""

from __future__ import annotations

import json
import math
import os
import shutil
from collections.abc import Collection, Iterable, Mapping
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from urllib.parse import quote

from phlo.capabilities.interfaces import RefQueryCatalogManager, TabularQueryEngine
from phlo.capabilities.refs import is_owned_ref, is_try_ref, is_wap_ref
from phlo.capabilities.registry import (
    assets_read_through,
    check_asset_key,
    get_capability_registry,
)
from phlo.capabilities.resolver import resolve_capability
from phlo.capabilities.runtime import RuntimeContext, routing_from_context
from phlo.capabilities.specs import AssetCheckSpec, CheckResult
from phlo.config.env import resolve_project_root
from phlo.config.project import get_default_environment_ref
from phlo.exceptions import PhloConfigError
from phlo.hooks.emitters import QualityResultEventContext, QualityResultEventEmitter
from phlo.hooks.events import HookCorrelation
from phlo.logging import get_logger

logger = get_logger(__name__)

CHECK_NAME = "row_count_change"
RECORDS = Path(".phlo") / "state" / "row-counts"
_LEVELS = ("warn", "fail")


def check_limits(limits: Mapping[str, float]) -> dict[str, float]:
    """The limits as given, or a ``ValueError`` that says what is wrong with them."""
    if not limits or set(limits) - set(_LEVELS):
        raise ValueError("row_count_change takes 'warn', 'fail' or both, such as {'warn': 0.3}")
    for level, share in limits.items():
        if isinstance(share, bool) or not isinstance(share, int | float):
            raise ValueError(f"row_count_change {level!r} must be a number, such as 0.3 for 30%")
        if not math.isfinite(share) or share < 0:
            raise ValueError(f"row_count_change {level!r} must be 0 or more, such as 0.3 for 30%")
    if "warn" in limits and "fail" in limits and limits["warn"] > limits["fail"]:
        raise ValueError("row_count_change 'warn' must not be more than 'fail'")
    return dict(limits)


def row_count_check(table: str, limits: Mapping[str, float]) -> AssetCheckSpec:
    """The check of ``table``, on the asset that writes it."""
    limits = check_limits(limits)
    # Stands in for the asset until phlo knows which one writes the table.
    unbound_key = table

    def check(runtime: RuntimeContext) -> CheckResult:
        # The name may be the asset's, and only its table can be counted.
        counted = get_capability_registry().table_writers().table(table)
        return _check(runtime, check_asset_key(unbound_key, table), counted, limits)

    said = " and ".join(
        f"{'warns' if level == 'warn' else 'fails'} above {limits[level]:.0%}"
        for level in _LEVELS
        if level in limits
    )
    return AssetCheckSpec(
        name=CHECK_NAME,
        asset_key=unbound_key,
        fn=check,
        # A change that only warns says so in its result, and that never blocks.
        blocking="fail" in limits,
        description=f"Compares the rows of {table} with the load before: {said}.",
        tags={"check_type": "volume"},
        table=table,
    )


def _check(
    runtime: RuntimeContext, asset_key: str, table: str, limits: Mapping[str, float]
) -> CheckResult:
    engine_name, engine = _engine(runtime)
    ref = routing_from_context(runtime).ref
    on_a_copy = is_owned_ref(ref)
    record = _record_path(table, ref)
    if ref and on_a_copy:
        rows = _count(engine, table, _copy_catalog(engine_name, engine, ref))
        before = _count(engine, table) if _exists(engine, table) else None
    else:
        rows = _count(_live_reader(engine, ref), table)
        before = _noted(record)

    change = abs(rows - before) / before if before else None
    level = next(
        (
            level
            for level in ("fail", "warn")
            if change is not None and change > limits.get(level, math.inf)
        ),
        None,
    )
    # A try is never published, so nothing is compared with it later.
    if level != "fail" and not is_try_ref(ref):
        _note(record, rows)

    metadata: dict[str, Any] = {"table": table, "row_count": rows, "limits": dict(limits)}
    if before is not None:
        metadata["row_count_before"] = before
    if change is None:
        metadata["note"] = "There is no earlier load with rows to compare with"
    else:
        metadata["change"] = round(change, 4)
    if level is not None and change is not None:
        metadata["failure_message"] = (
            f"{table} went from {before:,} to {rows:,} rows. That is a change of {change:.1%}, "
            f"and the limit is {limits[level]:.0%}."
        )
        logger.warning(metadata["failure_message"], table=table)
    severity = {"fail": "error", "warn": "warn", None: None}[level]
    _tell(runtime, engine_name, asset_key, severity, metadata)
    return CheckResult(
        check_name=CHECK_NAME,
        asset_key=asset_key,
        passed=level is None,
        severity=severity,
        metadata=metadata,
    )


def rows_after_load(runtime: RuntimeContext, table: str) -> int | None:
    """The rows of ``table`` as this run left it, or None where nothing can count them.

    A view is not counted: that would run its whole query, and it has the rows of
    the tables under it.
    """
    found = resolve_capability("query_engine", runtime=runtime)
    if found is None or not isinstance(found.provider, TabularQueryEngine):
        return None
    engine = found.provider
    ref = routing_from_context(runtime).ref
    if _kind(engine, table) == "VIEW":
        return None
    if ref and is_owned_ref(ref):
        if not isinstance(engine, RefQueryCatalogManager):
            return None
        return _count(engine, table, engine.provision_ref_query_catalog(ref))
    return _count(_live_reader(engine, ref), table)


def _live_reader(engine: Any, ref: str | None) -> Any:
    # An environment has a ref of its own, on engines that know refs.
    return engine.for_ref(ref) if ref and hasattr(engine, "for_ref") else engine


def _engine(runtime: RuntimeContext) -> tuple[str, Any]:
    """The project's query engine, reading the live tables."""
    found = resolve_capability("query_engine", runtime=runtime)
    if found is None:
        raise PhloConfigError(
            message="row_count_change needs a query engine, and none is selected",
            suggestions=["Set capabilities.defaults.query_engine in phlo.yaml"],
        )
    if not isinstance(found.provider, TabularQueryEngine):
        raise PhloConfigError(
            message=f"The {found.name!r} query engine cannot count the rows of a table",
            suggestions=["Remove row_count_change from @phlo.observe"],
        )
    return found.name, found.provider


def _copy_catalog(engine_name: str, engine: Any, ref: str) -> str:
    """The catalogue under which ``engine`` reads the private copy ``ref``."""
    if not isinstance(engine, RefQueryCatalogManager):
        raise PhloConfigError(
            message=(
                f"The {engine_name!r} query engine cannot read the private copy {ref!r}, "
                "so row_count_change cannot count its rows"
            ),
            suggestions=["Remove row_count_change from @phlo.observe"],
        )
    return engine.provision_ref_query_catalog(ref)


def _count(engine: TabularQueryEngine, table: str, catalog: str | None = None) -> int:
    parts = table.split(".")
    if catalog is not None:
        # The table may name the live catalog, and the copy has its own.
        parts = [catalog, *parts[-2:]]
    source = ".".join('"' + part.replace('"', '""') + '"' for part in parts)
    return int(engine.query(f"SELECT COUNT(*) FROM {source}").rows[0][0])


def _exists(engine: TabularQueryEngine, table: str) -> bool:
    """Whether the live table is there. The first staged run comes before it."""
    return _kind(engine, table) is not None


def _kind(engine: TabularQueryEngine, table: str) -> str | None:
    """What the live table is, ``BASE TABLE`` or ``VIEW``, or None when it is not there."""
    *before, name = table.split(".")
    schema = f"lower(table_schema) = {_text(before[-1])} AND " if before else ""
    found = engine.query(
        "SELECT table_type FROM information_schema.tables "
        # DuckDB lists every attached catalog here, a private copy too.
        f"WHERE table_catalog = current_catalog AND {schema}lower(table_name) = {_text(name)}"
    )
    return str(found.rows[0][0]) if found.rows else None


def _text(name: str) -> str:
    return "'" + name.lower().replace("'", "''") + "'"


def _folder(ref: str | None, root: Path | None = None) -> Path:
    # A run without a ref writes the project's default environment. A ref can hold a slash.
    name = ref or get_default_environment_ref()[1]
    return (root or resolve_project_root(None)) / RECORDS / quote(name, safe="")


def _record_path(table: str, ref: str | None) -> Path:
    return _folder(ref) / f"{quote(table.lower(), safe='.')}.json"


def publish_counts(ref: str, target_ref: str, root: Path | None = None) -> None:
    """Make the counts of a published run the ones the next load is compared with."""
    target = _folder(target_ref, root)
    for staged in sorted(_folder(ref, root).glob("*.json")):
        target.mkdir(parents=True, exist_ok=True)
        staged.replace(target / staged.name)
    forget_counts(ref, root)


def forget_counts(ref: str, root: Path | None = None) -> None:
    """Remove the counts of a run that is not published."""
    if not is_wap_ref(ref):
        raise ValueError(f"{ref!r} is not a write-audit-publish run")
    shutil.rmtree(_folder(ref, root), ignore_errors=True)


def validate_watched_tables(checks: Iterable[AssetCheckSpec], keys: Collection[str]) -> None:
    """Say so when a row count check has no single asset to run with.

    Two writers are refused: the table is only complete once both ran. No writer
    is a warning, since its provider may not have listed its assets yet, such as
    dbt before its first parse.
    """
    for check in checks:
        if check.name != CHECK_NAME or check.table is None or check.asset_key in keys:
            continue
        writers = assets_read_through(check.table)
        if writers:
            raise PhloConfigError(
                message=(
                    f"row_count_change on {check.table} needs one asset that writes the table, "
                    f"and {len(writers)} do: {', '.join(writers)}"
                ),
                suggestions=["Remove row_count_change from @phlo.observe for this table"],
            )
        logger.warning(
            "row_count_change is not checked: no asset writes the table", table=check.table
        )


def _noted(path: Path) -> int | None:
    """The rows of the last good load, or None before the first."""
    try:
        return int(json.loads(path.read_text(encoding="utf-8"))["rows"])
    except FileNotFoundError:
        return None


def _note(path: Path, rows: int) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(f"{path.name}.{os.getpid()}.tmp")
    held = {"rows": rows, "at": datetime.now(UTC).isoformat(timespec="seconds")}
    temporary.write_text(json.dumps(held) + "\n", encoding="utf-8")
    temporary.replace(path)


def _tell(
    runtime: RuntimeContext,
    engine_name: str,
    asset_key: str,
    severity: str | None,
    metadata: dict[str, Any],
) -> None:
    """Send the result where alerts and the record of the run listen."""
    routing = routing_from_context(runtime)
    run_id = routing.run_id or runtime.run_id
    project_id = None if routing.project_error else routing.project_id
    QualityResultEventEmitter(
        QualityResultEventContext(
            asset_key=asset_key,
            project_id=project_id,
            run_id=run_id,
            partition_key=routing.partition_key,
            tags={"source": "phlo", "backend": engine_name},
            correlation=HookCorrelation(
                run_id=run_id,
                project_id=project_id,
                attempt=routing.attempt or 1,
                asset_key=asset_key,
                partition_key=routing.partition_key,
                job_name=getattr(runtime, "job_name", None),
            ),
        )
    ).emit_result(
        check_name=CHECK_NAME,
        passed=severity is None,
        severity=severity,
        check_type="volume",
        metadata=metadata,
    )


__all__ = ["CHECK_NAME", "check_limits", "row_count_check"]
