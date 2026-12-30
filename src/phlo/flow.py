"""Terse flow authoring decorators for provider-neutral flow declarations.

publish(), observe(), contract(), and access() append specs to module-level
registries; get_* accessors return copies and clear_* resets them.
Declaration order at import time is the only ordering guarantee.

The governance-metadata plane is supported: publish/observe/contract/access
specs are drained into the governance surface.
"""

from __future__ import annotations

from dataclasses import dataclass, replace
from typing import TYPE_CHECKING, Any

from phlo._flow_authoring import (
    AssetDependency,
    append_asset,
    asset_key,
    build_run,
    contract_metadata,
    normalize_asset_deps,
)
from phlo.capabilities.registry import clear_capabilities, register_capability
from phlo.capabilities.specs import (
    AssetCheckSpec,
    AssetSpec,
    FreshnessLimitSpec,
    PublishApprovalSpec,
)
from phlo.contracts import SLA, Consumer, normalize_consumers, serialize_consumers, serialize_sla
from phlo.row_counts import row_count_check
from phlo.wap_approval import approval_tags

if TYPE_CHECKING:
    from collections.abc import Callable


@dataclass(frozen=True, slots=True)
class ContractSpec:
    """Provider-neutral governance contract declaration for a table."""

    key: str
    table: str
    owner: str | None
    consumers: list[dict[str, Any]]
    sla: dict[str, Any] | None
    pii: bool
    lifecycle: str | None
    metadata: dict[str, Any]
    fn: Callable[..., Any]


@dataclass(frozen=True, slots=True)
class AccessPolicySpec:
    """Provider-neutral access policy declaration for a table."""

    key: str
    table: str
    roles: list[str]
    pii_columns: list[str]
    policy: str
    metadata: dict[str, Any]
    fn: Callable[..., Any]


@dataclass(frozen=True, slots=True)
class ScheduleSpec:
    """Provider-neutral schedule declaration for launching static targets."""

    key: str
    name: str
    cron: str
    targets: list[str]
    timezone: str
    metadata: dict[str, Any]
    fn: Callable[..., Any]


_PUBLISH_ASSETS: list[AssetSpec] = []
_OBSERVE_ASSETS: list[AssetSpec] = []
_BACKFILL_ASSETS: list[AssetSpec] = []
_CONTRACT_SPECS: list[ContractSpec] = []
_ACCESS_POLICIES: list[AccessPolicySpec] = []
_SCHEDULES: list[ScheduleSpec] = []


def publish(
    *,
    table: str,
    audience: list[str] | None = None,
    owner: str | None = None,
    freshness_hours: int | None = None,
    depends_on: list[AssetDependency] | None = None,
    group: str = "publish",
    consumers: list[Consumer | str] | None = None,
    sla: SLA | None = None,
    description: str | None = None,
    approve: bool = False,
) -> Callable[[Callable[..., Any]], Callable[..., Any]]:
    """Mark a curated table as a publishable data product surface.

    ``approve=True`` holds every asset that writes the table until a person approves
    the run's audited WAP candidate (``phlo wap approve`` or Observatory). ``table``
    may also be the key of the asset.
    """
    approval = approval_tags(approve)

    def _decorator(fn: Callable[..., Any]) -> Callable[..., Any]:
        if approval:
            register_capability("publish_approval", PublishApprovalSpec(table=table))
        append_asset(
            _PUBLISH_ASSETS,
            AssetSpec(
                key=asset_key("publish", table),
                group=group,
                description=description or fn.__doc__,
                kinds={"publish", "data_product"},
                tags={"provider": "core", "asset_type": "publish", **approval},
                metadata={
                    "table": table,
                    "audience": list(audience or []),
                    "freshness_hours": freshness_hours,
                    **contract_metadata(owner=owner, consumers=consumers, sla=sla),
                },
                deps=normalize_asset_deps(depends_on),
                run=build_run(fn),
            ),
        )
        return fn

    return _decorator


def observe(
    *,
    table: str,
    freshness_hours: int | None = None,
    row_count_change: dict[str, float] | None = None,
    depends_on: list[AssetDependency] | None = None,
    group: str = "observe",
    description: str | None = None,
) -> Callable[[Callable[..., Any]], Callable[..., Any]]:
    """Register operational health checks for a table or asset.

    ``freshness_hours`` is how old the table may get. After that many hours without
    a load it is late, which sends an alert when the project has ``alerts:``.
    ``row_count_change`` compares each load with the one before. Its ``warn`` and
    ``fail`` are shares: ``{"warn": 0.3}`` warns when the table grows or shrinks by
    more than 30%.
    """

    if freshness_hours is not None and (type(freshness_hours) is not int or freshness_hours < 1):
        raise ValueError("freshness_hours must be a whole number of hours, 1 or more")

    def _decorator(fn: Callable[..., Any]) -> Callable[..., Any]:
        key = asset_key("observe", table)
        checks: list[AssetCheckSpec] = []
        # What the governance surface lists. What does the work is registered beside
        # it, for the asset that writes the table.
        if freshness_hours is not None:
            limit = FreshnessLimitSpec(table=table, hours=freshness_hours)
            register_capability("freshness_limit", limit)
            checks.append(
                AssetCheckSpec(
                    name="freshness_hours",
                    asset_key=key,
                    fn=None,
                    blocking=False,
                    description=f"{table} is late after {freshness_hours} hours without a load.",
                    severity="warning",
                    tags={"check_type": "freshness"},
                )
            )
        if row_count_change is not None:
            running = row_count_check(table, row_count_change)
            register_capability("check", running)
            checks.append(replace(running, asset_key=key, fn=None, table=None))

        append_asset(
            _OBSERVE_ASSETS,
            AssetSpec(
                key=key,
                group=group,
                description=description or fn.__doc__,
                kinds={"observe", "operational_check"},
                tags={"provider": "core", "asset_type": "observe"},
                metadata={
                    "table": table,
                    "freshness_hours": freshness_hours,
                    "row_count_change": dict(row_count_change or {}),
                },
                deps=normalize_asset_deps(depends_on),
                run=build_run(fn),
                checks=checks,
            ),
        )
        return fn

    return _decorator


def contract(
    *,
    table: str,
    owner: str | None = None,
    consumers: list[Consumer | str] | None = None,
    pii: bool = False,
    freshness_hours: int | None = None,
    lifecycle: str | None = None,
    sla: SLA | None = None,
    metadata: dict[str, Any] | None = None,
) -> Callable[[Callable[..., Any]], Callable[..., Any]]:
    """Declare governance ownership, consumer, SLA, and lifecycle metadata."""

    def _decorator(fn: Callable[..., Any]) -> Callable[..., Any]:
        effective_sla = sla or (
            SLA(freshness_hours=freshness_hours) if freshness_hours is not None else None
        )
        _CONTRACT_SPECS.append(
            ContractSpec(
                key=asset_key("contract", table),
                table=table,
                owner=owner,
                consumers=serialize_consumers(normalize_consumers(consumers)),
                sla=serialize_sla(effective_sla),
                pii=pii,
                lifecycle=lifecycle,
                metadata=dict(metadata or {}),
                fn=fn,
            )
        )
        return fn

    return _decorator


def access(
    *,
    table: str,
    roles: list[str],
    pii_columns: list[str] | None = None,
    policy: str = "read",
    metadata: dict[str, Any] | None = None,
) -> Callable[[Callable[..., Any]], Callable[..., Any]]:
    """Declare intended access policy metadata for a table."""

    def _decorator(fn: Callable[..., Any]) -> Callable[..., Any]:
        _ACCESS_POLICIES.append(
            AccessPolicySpec(
                key=asset_key("access", table),
                table=table,
                roles=list(roles),
                pii_columns=list(pii_columns or []),
                policy=policy,
                metadata=dict(metadata or {}),
                fn=fn,
            )
        )
        return fn

    return _decorator


def get_publish_assets() -> list[AssetSpec]:
    """Return registered publish asset specs."""
    return list(_PUBLISH_ASSETS)


def clear_publish_assets() -> None:
    """Clear registered publish asset specs, and the approvals they ask for."""
    _PUBLISH_ASSETS.clear()
    clear_capabilities("publish_approval")


def get_observe_assets() -> list[AssetSpec]:
    """Return registered observe asset specs."""
    return list(_OBSERVE_ASSETS)


def clear_observe_assets() -> None:
    """Clear registered observe asset specs, and the freshness limits they set."""
    _OBSERVE_ASSETS.clear()
    clear_capabilities("freshness_limit")


def get_backfill_assets() -> list[AssetSpec]:
    """Return registered backfill asset specs."""
    return list(_BACKFILL_ASSETS)


def clear_backfill_assets() -> None:
    """Clear registered backfill asset specs."""
    _BACKFILL_ASSETS.clear()


def get_contract_specs() -> list[ContractSpec]:
    """Return registered governance contract specs."""
    return list(_CONTRACT_SPECS)


def clear_contract_specs() -> None:
    """Clear registered governance contract specs."""
    _CONTRACT_SPECS.clear()


def get_access_policies() -> list[AccessPolicySpec]:
    """Return registered access policy specs."""
    return list(_ACCESS_POLICIES)


def clear_access_policies() -> None:
    """Clear registered access policy specs."""
    _ACCESS_POLICIES.clear()


def get_schedules() -> list[ScheduleSpec]:
    """Return registered schedule specs."""
    return list(_SCHEDULES)


def clear_schedules() -> None:
    """Clear registered schedule specs."""
    _SCHEDULES.clear()


def clear_flow_declarations() -> None:
    """Clear all flow authoring declarations registered in this process."""
    clear_publish_assets()
    clear_observe_assets()
    clear_backfill_assets()
    clear_contract_specs()
    clear_access_policies()
    clear_schedules()


__all__ = [
    "AccessPolicySpec",
    "ContractSpec",
    "ScheduleSpec",
    "access",
    "clear_access_policies",
    "clear_backfill_assets",
    "clear_contract_specs",
    "clear_flow_declarations",
    "clear_observe_assets",
    "clear_publish_assets",
    "clear_schedules",
    "contract",
    "get_access_policies",
    "get_backfill_assets",
    "get_contract_specs",
    "get_observe_assets",
    "get_publish_assets",
    "get_schedules",
    "observe",
    "publish",
]
