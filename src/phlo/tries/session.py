"""Make the copies, run the models on one of them, and compare the two."""

from __future__ import annotations

import signal
import threading
from contextlib import contextmanager
from dataclasses import dataclass, replace
from datetime import UTC, date, datetime
from difflib import get_close_matches
from typing import TYPE_CHECKING, Any

from phlo.capabilities.asset_roles import unique_key
from phlo.capabilities.interfaces import (
    LakeCopyStore,
    PrivateRunOrchestrator,
    PrivateRunResult,
    PublishedViewRebinder,
    RefQueryCatalogManager,
    RelationColumnsEngine,
    TabularQueryEngine,
)
from phlo.capabilities.lake_copies import drop_expired_lake_copies, resolve_lake_copies
from phlo.capabilities.refs import new_try_ref
from phlo.capabilities.resolver import resolve_capability
from phlo.exceptions import PhloConfigError
from phlo.logging import get_logger
from phlo.runs.causes import missing_column
from phlo.tries.compare import TableComparison, compare_table, sample_table
from phlo.tries.plan import TryPlan, relation_of, short_name
from phlo.tries.records import (
    TryRecord,
    delete_record,
    list_records,
    reserve_name,
    write_record,
)

if TYPE_CHECKING:
    from collections.abc import Callable, Generator, Iterable, Sequence

    from phlo.capabilities.specs import AssetSpec

logger = get_logger(__name__)


@dataclass(frozen=True, slots=True)
class _Lake:
    """The capabilities a try needs, resolved together so one missing stops it early."""

    copies: LakeCopyStore
    engine: Any

    def make(self, ref: str, *, source: str) -> str:
        """Copy ``source`` as ``ref`` and return the query catalogue that reads it."""
        self.copies.create_lake_copy(ref, source=source)
        catalog = self.engine.provision_ref_query_catalog(ref)
        if isinstance(self.engine, PublishedViewRebinder):
            # An engine that stores catalog names in views copied views that
            # still read the source.
            self.engine.rebind_published_views(source, ref)
        return catalog

    def catalog(self, ref: str) -> str:
        """The query catalogue of an existing copy; made again if the engine forgot it."""
        return self.engine.provision_ref_query_catalog(ref)

    def drop(self, ref: str) -> None:
        self.engine.drop_ref_query_catalog(ref)
        self.copies.drop_lake_copy(ref)


def _resolve_lake() -> _Lake:
    copies = resolve_lake_copies()
    resolution = resolve_capability("query_engine")
    provider = resolution.provider if resolution is not None else None
    if not (
        isinstance(provider, RefQueryCatalogManager)
        and isinstance(provider, TabularQueryEngine)
        and isinstance(provider, RelationColumnsEngine)
    ):
        selected = f"The {resolution.name!r} query engine" if resolution else "No query engine is"
        raise PhloConfigError(
            message=(
                f"{selected} cannot read a private copy of the lakehouse"
                if resolution
                else f"{selected} selected, so nothing can read a private copy of the lakehouse"
            ),
            suggestions=["Nothing was run, and the live tables were not touched"],
        )
    return _Lake(copies, provider)


def _private_orchestrator() -> PrivateRunOrchestrator:
    from phlo.orchestrators.selection import active_orchestrator_name, get_active_orchestrator

    orchestrator = get_active_orchestrator()
    if not isinstance(orchestrator, PrivateRunOrchestrator):
        raise PhloConfigError(
            message=(
                f"The {active_orchestrator_name()!r} orchestrator cannot run models on a "
                "private copy of the lakehouse"
            ),
            suggestions=["Nothing was run, and the live tables were not touched"],
        )
    return orchestrator


def _live_ref() -> str:
    """The ref the project's default environment publishes to."""
    from phlo.config.project import get_default_environment_ref

    return get_default_environment_ref()[1]


def _snapshot_time(entry: Any) -> datetime | None:
    if not isinstance(entry, dict):
        return None
    if isinstance(entry.get("timestamp_ms"), (int, float)):
        return datetime.fromtimestamp(entry["timestamp_ms"] / 1000, UTC)
    value = entry.get("timestamp")
    if isinstance(value, str):
        try:
            value = datetime.fromisoformat(value)
        except ValueError:
            return None
    if not isinstance(value, datetime):
        return None
    return value if value.tzinfo else value.replace(tzinfo=UTC)


def _last_written(asset: AssetSpec) -> datetime | None:
    """When the asset's live table last changed; None for a view or when unknown."""
    relation = relation_of(asset)
    store = resolve_capability("table_store")
    if relation is None or store is None:
        return None
    try:
        snapshots = store.provider.list_snapshots(table_name=".".join(relation), limit=1)
    except Exception:  # noqa: BLE001  # reason: only a warning depends on this, and views have none
        return None
    return _snapshot_time(snapshots[0]) if snapshots else None


def stale_inputs(plan: TryPlan, assets: Iterable[AssetSpec]) -> list[str]:
    """Warn about live tables older than what they read.

    Such a table would change if it were simply run again, so its differences
    are not all the edit's doing.
    """
    known = {asset.key: asset for asset in assets}
    written: dict[str, datetime | None] = {}

    def when(key: str) -> datetime | None:
        if key not in written:
            written[key] = _last_written(known[key]) if key in known else None
        return written[key]

    warnings = []
    for asset in plan.assets:
        built = when(asset.key)
        newer = [dep for dep in asset.deps if built and (at := when(dep)) and at > built]
        if newer:
            warnings.append(
                f"The live {asset.key} is older than {', '.join(newer)}, which it reads, so some "
                f"differences may come from new data and not from your change. Run "
                f"`phlo run {asset.key}` with the unchanged model first to rule that out."
            )
    return warnings


def run_try(
    plan: TryPlan,
    assets: Sequence[AssetSpec],
    *,
    partition: str | None = None,
    key: Sequence[str] = (),
    change: tuple[str, str] | None = None,
    say: Callable[[str], None] = lambda _: None,
) -> TryRecord:
    """Run ``plan`` on a private copy of the lakehouse and compare it with the live tables.

    ``key`` overrides the model's own unique key, and ``change`` names the change
    the project's files hold, with its digest. A failed model is reported in
    the record; anything that stops the try before the models ran is raised,
    and leaves no copy behind.
    """
    with _stop_signals_raise():
        return _run_try(plan, assets, partition, key, change, say)


def _run_try(
    plan: TryPlan,
    assets: Sequence[AssetSpec],
    partition: str | None,
    key: Sequence[str],
    change: tuple[str, str] | None,
    say: Callable[[str], None],
) -> TryRecord:
    if partition:
        _check_partition(partition, plan)
    orchestrator = _private_orchestrator()
    lake = _resolve_lake()
    drop_expired_tries(lake)
    now = datetime.now(UTC)
    name = reserve_name(short_name(plan.model))
    record = TryRecord(
        name=name,
        model=plan.model,
        ref=new_try_ref(name, now),
        base_ref=new_try_ref(f"{name}-base", now),
        # The refs carry whole seconds, and both must expire together.
        created_at=now.replace(microsecond=0),
        not_run=list(plan.not_run),
        change=change[0] if change else None,
        digest=change[1] if change else None,
    )
    finished = False
    try:
        write_record(record)
        record.warnings = stale_inputs(plan, assets)
        before = lake.make(record.base_ref, source=_live_ref())
        after = lake.make(record.ref, source=record.base_ref)
        result = orchestrator.run_privately(plan.keys, ref=record.ref, partition=partition)
        finished = True
        _note_run(record, result)
        _suggest_columns(lake, plan, assets, record, after)
        say("Comparing with the live tables")
        record.comparisons = _compare(lake, plan, result, before, after, key)
        if key:
            record.warnings += _unused_key(plan, record.comparisons, key)
        write_record(record)
    except BaseException:
        if not finished:
            _forget(lake, record)
        raise
    return record


@contextmanager
def _stop_signals_raise() -> Generator[None]:
    """Let a signal that ends this process unwind it, as Ctrl-C does, so nothing is left behind."""
    if threading.current_thread() is not threading.main_thread():
        yield
        return

    def leave(number: int, _frame: Any) -> None:
        raise SystemExit(128 + number)

    numbers = [getattr(signal, name) for name in ("SIGTERM", "SIGHUP") if hasattr(signal, name)]
    # One that is ignored, as SIGHUP is under nohup, stays ignored.
    previous = {
        number: signal.signal(number, leave)
        for number in numbers
        if signal.getsignal(number) is not signal.SIG_IGN
    }
    try:
        yield
    finally:
        for number, handler in previous.items():
            signal.signal(number, handler)


def _check_partition(partition: str, plan: TryPlan) -> None:
    kinds = {asset.partitions.kind for asset in plan.assets if asset.partitions}
    if not kinds:
        raise PhloConfigError(
            f"{plan.model} is built whole, not for one partition",
            suggestions=["Leave out --partition"],
        )
    if "daily" in kinds:
        try:
            date.fromisoformat(partition)
        except ValueError:
            raise PhloConfigError(
                f"{plan.model} has a partition for each day, and '{partition}' is not a day",
                suggestions=["Write the day as 2026-12-21"],
            ) from None


def _note_run(record: TryRecord, result: PrivateRunResult) -> None:
    record.partition = result.partition
    record.run_id = result.run_id
    record.error = result.error
    record.assets = [
        {
            "key": asset.key,
            "status": asset.status,
            "duration_seconds": asset.duration_seconds,
            "error": asset.error,
            "failed_checks": list(asset.failed_checks),
            # The column it most likely means, when it names one that is not there.
            "instead": None,
        }
        for asset in result.assets
    ]
    passed = not result.error and all(
        asset.status == "success" and not asset.failed_checks for asset in result.assets
    )
    record.status = "success" if passed else "failed"
    # The files of a change are not in the project until it goes live.
    if result.next_scheduled is not None and record.digest is None:
        record.warnings.append(
            "The next scheduled run of these models is at "
            f"{result.next_scheduled:%Y-%m-%d %H:%M} UTC. If it reads the files you are editing, "
            "it will use your change."
        )
    write_record(record)


def _suggest_columns(
    lake: _Lake, plan: TryPlan, assets: Sequence[AssetSpec], record: TryRecord, catalog: str
) -> None:
    """Where a model names a column that is not there, note the one it most likely means."""
    known = {asset.key: asset for asset in assets}
    for tried in record.assets:
        column = missing_column(tried["error"] or "")
        if column is None:
            continue
        read = [known[dep] for dep in known[tried["key"]].deps if dep in known]
        try:
            there = {
                name.lower(): name
                for relation in map(relation_of, read)
                if relation
                for name, _ in lake.engine.relation_columns(catalog, *relation)
            }
        except Exception:  # noqa: BLE001  # reason: the error itself is shown either way
            logger.warning("try_columns_unknown", asset=tried["key"], exc_info=True)
            continue
        missing = column.rsplit(".", 1)[-1]
        for name in get_close_matches(missing.lower(), there, n=1, cutoff=0.7):
            if name != missing.lower():
                tried["instead"] = {"column": missing, "use": there[name]}


def _compare(
    lake: _Lake,
    plan: TryPlan,
    result: PrivateRunResult,
    before: str,
    after: str,
    key: Sequence[str],
) -> list[TableComparison]:
    # A model whose test failed was built, and its rows may show why it failed.
    built = {
        asset.key for asset in result.assets if asset.status == "success" or asset.failed_checks
    }
    comparisons = []
    for asset in plan.assets:
        relation = relation_of(asset)
        if relation is None or asset.key not in built:
            continue
        columns = key if key and asset.key == plan.model else unique_key(asset)
        try:
            comparisons.append(
                compare_table(
                    lake.engine, relation, before_catalog=before, after_catalog=after, key=columns
                )
            )
        except Exception as exc:  # noqa: BLE001  # reason: one table must not hide the others' result
            logger.warning("try_comparison_failed", asset=asset.key, exc_info=True)
            comparisons.append(
                TableComparison(table=".".join(relation), note=f"could not be compared: {exc}")
            )
    return comparisons


def _unused_key(plan: TryPlan, comparisons: list[TableComparison], key: Sequence[str]) -> list[str]:
    """Say so when the key the user named could not be used."""
    table = ".".join(relation_of(plan.assets[0]) or ())
    return [
        f"The key {', '.join(key)} was not used: {item.note}"
        for item in comparisons
        if item.table == table and not item.key and item.note
    ]


def _forget(lake: _Lake, record: TryRecord) -> None:
    """Drop both copies, then the record: a failure leaves it to discard again."""
    # The try first: the base is what a store may keep files for until the end.
    lake.drop(record.ref)
    lake.drop(record.base_ref)
    delete_record(record.name)


def discard_try(record: TryRecord) -> None:
    """Delete a try's copies, the data only it wrote, and its record."""
    _forget(_resolve_lake(), record)


def drop_expired_tries(lake: _Lake | None = None) -> list[str]:
    """Discard tries past their keep time, and copies no record knows; return their names."""
    lake = lake or _resolve_lake()
    now = datetime.now(UTC)
    dropped = []
    for record in list_records():
        if record.expires_at <= now:
            _forget(lake, record)
            dropped.append(record.name)
    for ref in drop_expired_lake_copies(lake.copies):
        lake.engine.drop_ref_query_catalog(ref)
        dropped.append(ref)
    if dropped:
        logger.info("expired_tries_dropped", dropped=dropped)
    return dropped


def sample_try(record: TryRecord, tables: Sequence[str] | None = None, *, limit: int = 5) -> dict:
    """Read sample rows of a try's compared tables, by ``schema.table``."""
    from phlo.security.policies_now import project_policies

    lake = _resolve_lake()
    before, after = lake.catalog(record.base_ref), lake.catalog(record.ref)
    policies = project_policies()
    wanted = [item for item in record.comparisons if tables is None or item.table in tables]
    return {
        item.table: sample_table(
            lake.engine,
            replace(item),
            before_catalog=before,
            after_catalog=after,
            policies=policies,
            limit=limit,
        )
        for item in wanted
        if not item.same
    }


__all__ = [
    "discard_try",
    "drop_expired_tries",
    "run_try",
    "sample_try",
    "stale_inputs",
]
