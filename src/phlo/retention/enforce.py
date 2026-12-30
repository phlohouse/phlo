"""Run retention policies through whichever table store declares it can enforce them.

Core never names an engine: the enforcer is found by reading the
``supports_row_delete`` and ``supports_snapshot_expiry`` declarations of the
installed ``table_store`` capabilities. Nothing is read, counted or deleted
unless a policy was configured.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any

from phlo.capabilities.interfaces import RetentionTableStore
from phlo.capabilities.registry import get_capability_registry
from phlo.capabilities.resolver import resolve_capability
from phlo.exceptions import PhloConfigError
from phlo.logging_context import get_logger

if TYPE_CHECKING:
    from phlo.retention.collect import TablePolicy

logger = get_logger(__name__)

DELETED = "deleted"
WOULD_DELETE = "would_delete"
NOTHING = "nothing_to_delete"
SKIPPED = "skipped"
ERROR = "error"


@dataclass(frozen=True, slots=True)
class Enforcer:
    """A table store that declared it can enforce retention."""

    name: str
    provider: RetentionTableStore
    expires_snapshots: bool


def _declares(spec: Any, flag: str) -> bool:
    return bool(getattr(getattr(spec, "support", None), flag, False))


def resolve_enforcer(*, need_snapshot_expiry: bool = False, name: str | None = None) -> Enforcer:
    """Find the installed table store that declares retention enforcement.

    ``name`` picks a specific table store (a policy's ``store``); otherwise the
    only capable store, or the configured default among several, is used.
    Raises: PhloConfigError, with an error built from what is installed, when no
    table store declares ``supports_row_delete`` (and ``supports_snapshot_expiry``
    when a policy asks for history expiry), or the named store is missing or
    does not declare it.
    """
    specs = get_capability_registry().list("table_store")
    flag = "supports_snapshot_expiry" if need_snapshot_expiry else "supports_row_delete"
    capable = [
        spec
        for spec in specs
        if _declares(spec, "supports_row_delete")
        and (not need_snapshot_expiry or _declares(spec, "supports_snapshot_expiry"))
        and isinstance(spec.provider, RetentionTableStore)
    ]
    installed = ", ".join(
        f"{spec.name} (row delete: {'yes' if _declares(spec, 'supports_row_delete') else 'no'}, "
        f"snapshot expiry: {'yes' if _declares(spec, 'supports_snapshot_expiry') else 'no'})"
        for spec in specs
    )
    if name is not None:
        by_name = {spec.name: spec for spec in capable}
        if name not in by_name:
            raise PhloConfigError(
                message=(
                    f"retention names table store {name!r}, which "
                    + (
                        f"does not declare {flag}"
                        if any(spec.name == name for spec in specs)
                        else "is not installed"
                    )
                    + (
                        f"; installed: {installed}"
                        if installed
                        else "; no table store is installed"
                    )
                ),
                suggestions=[
                    "Name an installed table store that declares retention support",
                    "Leave store out to use the project's configured table store",
                ],
            )
        chosen = by_name[name]
    elif not capable:
        raise PhloConfigError(
            message=(
                f"retention is configured but no installed table store declares {flag}"
                + (f"; installed: {installed}" if installed else "; no table store is installed")
            ),
            suggestions=[
                "Install a table-store package that declares retention support",
                "Remove the retention policy so nothing is deleted",
            ],
        )
    else:
        chosen = capable[0]
        if len(capable) > 1:
            default = resolve_capability("table_store")
            by_name = {spec.name: spec for spec in capable}
            if default is None or default.name not in by_name:
                raise PhloConfigError(
                    message=(
                        "several table stores declare retention support "
                        f"({', '.join(sorted(by_name))}) and none is the configured default"
                    ),
                    suggestions=[
                        "Set PHLO_DEFAULT_CAPABILITIES=table_store:<name>",
                        "Or name the table store with the policy's store key",
                    ],
                )
            chosen = by_name[default.name]
    return Enforcer(
        name=chosen.name,
        provider=chosen.provider,
        expires_snapshots=_declares(chosen, "supports_snapshot_expiry"),
    )


@dataclass(slots=True)
class TableOutcome:
    """What retention did, or would do, to one table."""

    table: str
    column: str
    cutoff: str
    status: str
    rows: int = 0
    snapshots_expired: int | None = None
    files_removed: int | None = None
    snapshot_status: str | None = None
    detail: str | None = None
    asset_key: str | None = None
    source: str = ""
    store: str | None = None

    def to_dict(self) -> dict[str, Any]:
        """Return the serialisable record used for CLI output and run metadata."""
        return {
            key: value
            for key, value in {
                "table": self.table,
                "column": self.column,
                "cutoff": self.cutoff,
                "status": self.status,
                "rows": self.rows,
                "snapshots_expired": self.snapshots_expired,
                "files_removed": self.files_removed,
                "snapshot_status": self.snapshot_status,
                "detail": self.detail,
                "source": self.source,
                "store": self.store,
            }.items()
            if value is not None
        }


@dataclass(slots=True)
class RetentionReport:
    """Result of one retention run."""

    dry_run: bool
    enforcer: str | None = None
    outcomes: list[TableOutcome] = field(default_factory=list)

    @property
    def rows(self) -> int:
        """Rows deleted (or that a dry run would delete) across all tables."""
        return sum(outcome.rows for outcome in self.outcomes)

    @property
    def failed(self) -> bool:
        """Whether any table could not be processed."""
        return any(outcome.status == ERROR for outcome in self.outcomes)

    def to_dict(self) -> dict[str, Any]:
        """Return the serialisable report."""
        return {
            "dry_run": self.dry_run,
            "enforcer": self.enforcer,
            "rows": self.rows,
            "tables": [outcome.to_dict() for outcome in self.outcomes],
        }


def _expire(
    enforcer: Enforcer, outcome: TableOutcome, table: str, window_hours: int, dry_run: bool
) -> None:
    result = enforcer.provider.expire_history(
        table_name=table, older_than_hours=window_hours, dry_run=dry_run
    )
    outcome.snapshot_status = str(result.get("status"))
    outcome.snapshots_expired = int(result.get("snapshots_expired") or 0)
    if result.get("files_removed") is not None:
        outcome.files_removed = int(result["files_removed"])
    if result.get("status") in ("blocked", "failed"):
        # Until the history is gone, the deleted rows can still be read.
        outcome.detail = str(result.get("detail") or f"snapshot expiry {result.get('status')}")
        outcome.status = ERROR


def _enforcers(policies: list[TablePolicy], given: Enforcer | None) -> dict[str | None, Enforcer]:
    """Resolve one enforcer per distinct ``store`` named by the policies, before touching any table.

    Every store is resolved up front, so a misconfigured store fails the run
    before any row is deleted anywhere.
    """
    stores: dict[str | None, bool] = {}
    for item in policies:
        stores[item.policy.store] = stores.get(item.policy.store, False) or (
            item.policy.snapshots is not None
        )
    if given is not None:
        return dict.fromkeys(stores, given)
    return {
        store: resolve_enforcer(need_snapshot_expiry=needs_expiry, name=store)
        for store, needs_expiry in stores.items()
    }


def _one_policy_per_table(
    policies: list[TablePolicy], enforcers: dict[str | None, Enforcer]
) -> list[TablePolicy]:
    """Drop repeats of a table once each policy's store is resolved.

    A policy that leaves ``store`` unset and one that names the default store
    point at the same table: identical ones run once, different ones are refused
    rather than both deleting.
    Raises: PhloConfigError when one table resolves to two different policies.
    """
    seen: dict[tuple[str, str], TablePolicy] = {}
    for item in policies:
        key = (enforcers[item.policy.store].name, item.table)
        existing = seen.get(key)
        if existing is None:
            seen[key] = item
            continue
        same = (existing.policy.column, existing.policy.keep, existing.policy.snapshots) == (
            item.policy.column,
            item.policy.keep,
            item.policy.snapshots,
        )
        if not same:
            raise PhloConfigError(
                message=(
                    f"table {item.table} in table store {key[0]} has two different retention "
                    f"policies ({existing.source} and {item.source})"
                ),
                suggestions=["Keep a single retention policy per table"],
            )
    return list(seen.values())


def run_retention(
    policies: list[TablePolicy],
    *,
    dry_run: bool = False,
    now: datetime | None = None,
    enforcer: Enforcer | None = None,
) -> RetentionReport:
    """Apply ``policies`` and report per table; a table that fails does not stop the rest.

    With no policies nothing is resolved or touched. A dry run counts what would
    be deleted and plans snapshot expiry without changing any table.
    Raises: PhloConfigError when no installed table store can enforce the policies.
    """
    report = RetentionReport(dry_run=dry_run)
    if not policies:
        return report
    enforcers = _enforcers(policies, enforcer)
    policies = _one_policy_per_table(policies, enforcers)
    report.enforcer = ", ".join(sorted({found.name for found in enforcers.values()}))
    now = now or datetime.now(UTC)
    for item in policies:
        cutoff = now - item.policy.keep
        outcome = TableOutcome(
            table=item.table,
            column=item.policy.column,
            cutoff=cutoff.isoformat(timespec="seconds"),
            status=NOTHING,
            asset_key=item.asset_key,
            source=item.source,
        )
        report.outcomes.append(outcome)
        store_enforcer = enforcers[item.policy.store]
        outcome.store = store_enforcer.name
        try:
            matched = store_enforcer.provider.count_rows_older_than(
                table_name=item.table, column=item.policy.column, cutoff=cutoff
            )
            outcome.rows = matched
            if matched:
                outcome.status = WOULD_DELETE
                if not dry_run:
                    store_enforcer.provider.delete_rows_older_than(
                        table_name=item.table, column=item.policy.column, cutoff=cutoff
                    )
                    outcome.status = DELETED
            if item.policy.snapshots is not None:
                _expire(
                    store_enforcer,
                    outcome,
                    item.table,
                    # Whole hours, rounded up so expiry never removes more than asked.
                    max(1, math.ceil(item.policy.snapshots.total_seconds() / 3600)),
                    dry_run,
                )
        except LookupError as exc:
            outcome.status = SKIPPED
            outcome.detail = str(exc) or "table does not exist yet"
        except Exception as exc:  # noqa: BLE001  # reason: one bad table must not block the others
            outcome.status = ERROR
            outcome.detail = f"{type(exc).__name__}: {exc}"
            logger.warning("retention_table_failed", table=item.table, exc_info=True)
        logger.info(
            "retention_table_processed",
            table=item.table,
            status=outcome.status,
            rows=outcome.rows,
            dry_run=dry_run,
        )
    return report
