"""Which checks fail now, although their table was loaded."""

from __future__ import annotations

import asyncio
from dataclasses import dataclass, field
from datetime import datetime, timedelta

from phlo.logging import get_logger
from starlette.requests import Request

from phlo_api.activity import Scene
from phlo_api.api import v1_assets
from phlo_api.errors import BackendUnavailableError, BadGatewayError, PhloApiError
from phlo_api.kept import Kept
from phlo_api.v1_contract import Environment, EnvironmentTarget

logger = get_logger(__name__)
# The latest results that say since when a check fails.
_RESULTS = 25
# A check can also be run without a load, which the runs of its table do not show.
_ASKED_AGAIN_AFTER = timedelta(minutes=10)
_AT_ONCE = 8


@dataclass(frozen=True, slots=True)
class CheckState:
    """How one check of a table went the last time."""

    asset: str
    name: str
    description: str | None
    passed: bool
    run_id: str
    at: datetime
    # Since when it fails without a break, and in how many results.
    began_at: datetime
    times: int
    failed_rows: int | None
    all_rows: int | None


@dataclass(slots=True)
class CheckStates:
    """What is known of the checks. Tables whose results could not be read are left out."""

    states: list[CheckState] = field(default_factory=list)
    known: set[str] = field(default_factory=set)


@dataclass(frozen=True, slots=True)
class _Read:
    latest_run: str | None
    at: datetime
    names: tuple[str, ...]
    states: list[CheckState]


_read: dict[tuple[str, str, str], _Read] = {}
_definitions: Kept[dict[str, list[v1_assets.CheckDefinition]]] = Kept(fresh=60, kept=600)


def forget() -> None:
    """Read every check again the next time."""
    _read.clear()
    _definitions.forget()


async def _defined(
    assets: list[v1_assets.AssetView], location: str
) -> dict[str, list[v1_assets.CheckDefinition]]:
    """The checks of every table, by table."""
    found: dict[str, list[v1_assets.CheckDefinition]] = {}
    nodes: dict[str | None, list] = {}
    shared = {asset.repository_name for asset in assets if asset.check_definition_scope != "unique"}
    for asset in assets:
        name = asset.repository_name
        if name not in nodes:
            nodes[name] = await v1_assets._asset_check_inventory(
                location, name, include_legacy=name not in shared
            )
        try:
            found[asset.id] = v1_assets._check_definitions(
                nodes[name],
                asset.id.split("/"),
                allow_legacy=asset.check_definition_scope == "unique",
            )
        except (BackendUnavailableError, BadGatewayError):
            # One table whose checks nobody can list must not hide those of the others.
            logger.info("checks_of_table_not_listed", asset=asset.id, exc_info=True)
    return found


def _count(execution: v1_assets.CheckExecution, *labels: str) -> int | None:
    said = {item.label: item.value for item in execution.metadata}
    for label in labels:
        value = said.get(label)
        if isinstance(value, int) and not isinstance(value, bool):
            return value
    return None


def state_of(
    asset: str, definition: v1_assets.CheckDefinition, results: list[v1_assets.CheckExecution]
) -> CheckState | None:
    """How a check stands, from its results."""
    told = sorted(
        (result for result in results if result.passed is not None),
        key=lambda result: result.timestamp,
        reverse=True,
    )
    if not told:
        return None
    latest = told[0]
    failing = []
    for result in told:
        if result.passed:
            break
        failing.append(result)
    return CheckState(
        asset=asset,
        name=definition.name,
        description=definition.description,
        passed=bool(latest.passed),
        run_id=latest.run_id,
        at=latest.timestamp,
        began_at=(failing or told)[-1 if failing else 0].timestamp,
        times=len(failing),
        failed_rows=_count(latest, "failed_count", "failed_rows"),
        all_rows=_count(latest, "total_count", "rows_validated"),
    )


def _latest_runs(scene: Scene) -> dict[str, str]:
    """The last finished run of each table."""
    latest = {}
    for seen in sorted(scene.runs, key=lambda seen: seen.moment):
        if seen.state in {"worked", "failed", "cancelled"}:
            latest.update(dict.fromkeys(seen.tables, seen.run.run_id))
    return latest


async def check_states(
    request: Request,
    env: Environment,
    target: EnvironmentTarget,
    scene: Scene,
    allowed: frozenset[str],
) -> CheckStates:
    """How every check of the environment's tables went the last time.

    The results of a table are read again only once it has run since, so a lakehouse with
    hundreds of tables costs what was loaded in the meantime.
    """
    location, ref = target.dagster_location, target.nessie_ref
    nodes = await v1_assets._asset_nodes(request, env, allowed_query=allowed)
    assets = [
        asset
        for asset in (v1_assets._asset_view(node, ref) for node in nodes)
        if asset.id in scene.tables and not asset.is_source and not asset.turned_off
    ]
    found = CheckStates()
    try:
        defined = await _definitions.get(location, lambda: _defined(assets, location))
    except PhloApiError:
        logger.info("checks_not_listed", env=env, exc_info=True)
        return found
    latest = _latest_runs(scene)
    slots = asyncio.Semaphore(_AT_ONCE)

    async def one(asset: v1_assets.AssetView) -> list[CheckState] | None:
        definitions = defined.get(asset.id)
        if not definitions:
            return None if definitions is None else []
        names = tuple(definition.name for definition in definitions)
        key = (location, ref, asset.id)
        known = _read.get(key)
        run = latest.get(asset.id)
        if (
            known is not None
            and known.latest_run == run
            and known.names == names
            and scene.observed_at - known.at < _ASKED_AGAIN_AFTER
        ):
            return known.states
        async with slots:
            try:
                results, _, _ = await v1_assets._asset_check_execution_groups(
                    asset.id.split("/"),
                    list(names),
                    location,
                    asset.repository_name,
                    ref,
                    _RESULTS,
                )
            except PhloApiError:
                logger.info("checks_of_table_not_read", asset=asset.id, exc_info=True)
                return None
        states = [
            state
            for definition in definitions
            if (state := state_of(asset.id, definition, results[definition.name])) is not None
        ]
        _read[key] = _Read(run, scene.observed_at, names, states)
        return states

    for asset, states in zip(
        assets, await asyncio.gather(*(one(asset) for asset in assets)), strict=True
    ):
        if states is not None:
            found.known.add(asset.id)
            found.states.extend(states)
    return found
