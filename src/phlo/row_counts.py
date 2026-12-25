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
from collections.abc import Mapping
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from urllib.parse import quote

from phlo.capabilities.interfaces import TabularQueryEngine
from phlo.capabilities.refs import is_owned_ref
from phlo.capabilities.registry import check_asset_key
from phlo.capabilities.resolver import resolve_capability
from phlo.capabilities.runtime import RuntimeContext, routing_from_context
from phlo.capabilities.specs import AssetCheckSpec, CheckResult
from phlo.config.env import resolve_project_root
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
        return _check(runtime, check_asset_key(unbound_key, table), table, limits)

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
    engine_name, live = _engine(runtime)
    ref = routing_from_context(runtime).ref
    # DuckDB has no refs of its own; a run on a copy has the copy attached.
    engine: Any = live.for_ref(ref) if ref and hasattr(live, "for_ref") else live
    rows = _count(engine, table)
    on_a_copy = is_owned_ref(ref)
    record = _record_path(table, None if on_a_copy else ref)
    if on_a_copy and engine is not live:
        before = _count(live, table) if _exists(live, table) else None
    else:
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
    if not on_a_copy and level != "fail":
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


def _count(engine: TabularQueryEngine, table: str) -> int:
    source = ".".join('"' + part.replace('"', '""') + '"' for part in table.split("."))
    return int(engine.query(f"SELECT COUNT(*) FROM {source}").rows[0][0])


def _exists(engine: TabularQueryEngine, table: str) -> bool:
    """Whether the live table is there. The first staged run comes before it."""
    *before, name = table.split(".")
    schema = f"lower(table_schema) = {_text(before[-1])} AND " if before else ""
    found = engine.query(
        "SELECT COUNT(*) FROM information_schema.tables "
        f"WHERE {schema}lower(table_name) = {_text(name)}"
    )
    return bool(found.rows[0][0])


def _text(name: str) -> str:
    return "'" + name.lower().replace("'", "''") + "'"


def _record_path(table: str, ref: str | None) -> Path:
    # A name can hold characters that a file name cannot, and the ref a slash.
    name = f"{quote(ref or 'main', safe='')}@{quote(table.lower(), safe='.')}.json"
    return resolve_project_root(None) / RECORDS / name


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
