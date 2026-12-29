"""The project's metrics by day, for Observatory's Home page.

Home shows the first metrics of ``domains/*/metrics/*.yml`` for the last four weeks, and the
first of them split by what it can be split by. Counting them reads whole tables,
so an answer is kept until a table behind them is loaded again.
"""

from __future__ import annotations

import datetime as dt
from collections.abc import Hashable, Iterable
from typing import Any

from fastapi import APIRouter, Request
from phlo.capabilities.read_only_query import (
    ReadOnlyQueryInvalid,
    ReadOnlyQueryLimitExceeded,
    ReadOnlyQueryRejected,
    ReadOnlyQueryUnavailable,
)
from phlo.config.project import project_timezone
from phlo.logging import get_logger
from phlo.security.policies_now import policies_for_reader
from phlo.security.reader import current_reader
from phlo.semantic.compiler import SemanticQuery
from phlo.semantic.definitions import SemanticLayer
from phlo.semantic.errors import SemanticError
from phlo.semantic.run import SemanticEngine, run_semantic_query
from pydantic import AwareDatetime, Field

from phlo_api.activity import inventory
from phlo_api.api import v1_semantic
from phlo_api.api.operation_controls import project_root
from phlo_api.api.v1 import _target
from phlo_api.api.v1_semantic import (
    SemanticCatalog,
    SemanticDimensionView,
    SemanticMetricView,
    SemanticQueryRequest,
)
from phlo_api.errors import BackendUnavailableError
from phlo_api.kept import Kept
from phlo_api.v1_contract import Environment, WireModel

router = APIRouter(tags=["v1 semantic layer"])
logger = get_logger(__name__)

SHOWN_METRICS = 4
SHOWN_DAYS = 28
SPLIT_DAYS = 7
SHOWN_SPLITS = 2
SHOWN_PARTS = 5
# Fewer parts than this say less than the number itself.
_FEWEST_PARTS = 3
_MOST_TRIED = 4
# A table that phlo does not load can change without phlo knowing.
_FRESH, _KEPT = 3600.0, 24 * 3600.0
_BY_DAY = frozenset({None, "hour", "day"})
_REFUSED = (SemanticError, ReadOnlyQueryInvalid, ReadOnlyQueryRejected, ReadOnlyQueryLimitExceeded)


class MetricDay(WireModel):
    day: dt.date
    # Nothing when the table has no row for that day.
    value: float | None


class DailyMetric(WireModel):
    name: str
    label: str | None
    description: str | None
    # Every day up to the newest one with a number, oldest first.
    days: list[MetricDay]
    # Why it could not be counted.
    said: str | None = None


class MetricPart(WireModel):
    name: str
    value: float


class MetricSplit(WireModel):
    """One metric of the last days, by one dimension, the largest part first."""

    metric: str
    label: str | None
    dimension: str
    dimension_label: str | None
    since: dt.date
    until: dt.date
    parts: list[MetricPart]


class SemanticByDay(WireModel):
    env: Environment
    # How many metrics the project has, shown here or not.
    total: int = Field(ge=0)
    # The day it was when these were counted, by the project's clock.
    today: dt.date
    counted_at: AwareDatetime
    metrics: list[DailyMetric]
    splits: list[MetricSplit]


# One per environment, thrown away once a table behind the metrics has been loaded.
_answers: dict[Hashable, tuple[Hashable, Kept[SemanticByDay]]] = {}


def forget() -> None:
    """Count again on the next request."""
    _answers.clear()


def _kept_for(place: Hashable, version: Hashable) -> Kept[SemanticByDay]:
    known = _answers.get(place)
    if known is None or known[0] != version:
        known = (version, Kept(fresh=_FRESH, kept=_KEPT))
        _answers[place] = known
    return known[1]


def _number(value: Any) -> float | None:
    try:
        return float(value) if value is not None else None
    except (TypeError, ValueError):
        return None


def _day(value: Any) -> dt.date | None:
    """The day of a value that an engine gave for a day: a date, a moment, or either as text."""
    try:
        return dt.date.fromisoformat(str(value)[:10])
    except ValueError:
        return None


def _day_dimension(
    metric: SemanticMetricView, dimensions: dict[str, SemanticDimensionView]
) -> str | None:
    """The date a metric is counted by: one of its own tables' before one that is joined."""
    times = [
        name
        for name in metric.dimensions
        if dimensions[name].type == "time" and dimensions[name].time_granularity in _BY_DAY
    ]
    own = [name for name in times if dimensions[name].model in metric.models]
    return next(iter(own or times), None)


def _between(dimension: str, since: dt.date | None, until: dt.date) -> tuple[str, ...]:
    # By day, because a day of the project can start at another hour than one in UTC.
    floor = (f"{dimension}__day >= DATE '{since}'",) if since else ()
    return (*floor, f"{dimension}__day <= DATE '{until}'")


class _Counting:
    """Counts metrics on one engine, one question at a time."""

    def __init__(self, layer: SemanticLayer, engine: SemanticEngine, today: dt.date) -> None:
        self.layer, self.engine, self.today = layer, engine, today

    async def _ask(self, query: SemanticQuery) -> list[dict[str, Any]]:
        _, answer = await run_semantic_query(
            self.layer, query, self.engine, row_limit=query.limit or SHOWN_DAYS
        )
        return answer["rows"]

    async def days(
        self, metrics: list[SemanticMetricView], dimension: str
    ) -> dict[str, list[MetricDay]]:
        by_day = f"{dimension}__day"
        rows = await self._ask(
            SemanticQuery(
                metrics=tuple(metric.name for metric in metrics),
                dimensions=(by_day,),
                # What is planned or mistyped for a later day is not the newest number.
                where=_between(dimension, None, self.today),
                order_by=(f"-{by_day}",),
                limit=SHOWN_DAYS,
            )
        )
        found = {day: row for row in rows if (day := _day(row.get(by_day))) is not None}
        return {metric.name: self._filled(found, metric.name) for metric in metrics}

    @staticmethod
    def _filled(found: dict[dt.date, dict[str, Any]], name: str) -> list[MetricDay]:
        counted = {
            day: value
            for day, row in found.items()
            if (value := _number(row.get(name))) is not None
        }
        if not counted:
            return []
        newest = max(counted)
        first = max(min(counted), newest - dt.timedelta(days=SHOWN_DAYS - 1))
        return [
            MetricDay(day=day, value=counted.get(day))
            for day in (first + dt.timedelta(days=n) for n in range((newest - first).days + 1))
        ]

    async def daily(
        self, metrics: list[SemanticMetricView], dimension: str
    ) -> tuple[dict[str, list[MetricDay]], dict[str, str]]:
        """The numbers of each metric, and why one has none."""
        try:
            return await self.days(metrics, dimension), {}
        except _REFUSED as exc:
            if len(metrics) == 1:
                logger.info("home_metric_refused", metric=metrics[0].name, exc_info=True)
                return {}, {metrics[0].name: str(exc)}
        # One that cannot be counted must not hide the others.
        numbers: dict[str, list[MetricDay]] = {}
        said: dict[str, str] = {}
        for metric in metrics:
            more, why = await self.daily([metric], dimension)
            numbers.update(more)
            said.update(why)
        return numbers, said

    async def splits(
        self,
        metric: SemanticMetricView,
        dimension: str,
        until: dt.date,
        dimensions: dict[str, SemanticDimensionView],
    ) -> list[MetricSplit]:
        since = until - dt.timedelta(days=SPLIT_DAYS - 1)
        found: list[MetricSplit] = []
        ways = [name for name in metric.dimensions if dimensions[name].type == "categorical"]
        for way in ways[:_MOST_TRIED]:
            try:
                rows = await self._ask(
                    SemanticQuery(
                        metrics=(metric.name,),
                        dimensions=(way,),
                        where=_between(dimension, since, until),
                        order_by=(f"-{metric.name}",),
                        limit=SHOWN_PARTS,
                    )
                )
            except _REFUSED:
                logger.info("home_split_refused", metric=metric.name, by=way, exc_info=True)
                continue
            parts = [
                MetricPart(name="Empty" if row.get(way) is None else str(row[way]), value=value)
                for row in rows
                if (value := _number(row.get(metric.name))) is not None
            ]
            if len(parts) >= _FEWEST_PARTS:
                found.append(
                    MetricSplit(
                        metric=metric.name,
                        label=metric.label,
                        dimension=way,
                        dimension_label=dimensions[way].label,
                        since=since,
                        until=until,
                        parts=parts,
                    )
                )
            if len(found) == SHOWN_SPLITS:
                break
        return found


async def _count(counting: _Counting, catalog: SemanticCatalog) -> SemanticByDay:
    dimensions = {item.name: item for item in catalog.dimensions}
    dated = [
        (metric, dimension)
        for metric in catalog.metrics
        if (dimension := _day_dimension(metric, dimensions)) is not None
    ][:SHOWN_METRICS]
    numbers: dict[str, list[MetricDay]] = {}
    said: dict[str, str] = {}
    try:
        for dimension in dict.fromkeys(dimension for _, dimension in dated):
            more, why = await counting.daily(
                [metric for metric, by in dated if by == dimension], dimension
            )
            numbers.update(more)
            said.update(why)
        first = next(((metric, by) for metric, by in dated if numbers.get(metric.name)), None)
        splits = (
            await counting.splits(first[0], first[1], numbers[first[0].name][-1].day, dimensions)
            if first is not None
            else []
        )
    except ReadOnlyQueryUnavailable as exc:
        raise BackendUnavailableError("The query engine is unavailable.") from exc
    return SemanticByDay(
        env=catalog.env,
        total=len(catalog.metrics),
        today=counting.today,
        counted_at=dt.datetime.now(dt.UTC),
        metrics=[
            DailyMetric(
                name=metric.name,
                label=metric.label,
                description=metric.description,
                days=numbers.get(metric.name, []),
                said=said.get(metric.name),
            )
            for metric, _ in dated
        ],
        splits=splits,
    )


def _short(relation: str) -> str:
    """``schema.table``, without the catalogue that some engines put before it."""
    return ".".join(relation.lower().split(".")[-2:])


async def _loaded_at(request: Request, env: Environment, relations: Iterable[str]) -> Hashable:
    """When the tables behind the metrics were last loaded."""
    wanted = {_short(relation) for relation in relations}
    tables = await inventory(request, env, _target(request, env), frozenset({"env"}))
    return tuple(
        sorted(
            (asset, table.updated_at)
            for asset, table in tables.items()
            if table.updated_at and table.relation and _short(table.relation) in wanted
        )
    )


@router.get("/semantic/by-day", response_model=SemanticByDay)
async def v1_semantic_by_day(request: Request, env: Environment) -> SemanticByDay:
    """The project's first metrics for each of the last days, and the first of them split up."""
    _target(request, env)
    root = project_root()
    today = dt.datetime.now(project_timezone(root)).date()
    layer = v1_semantic._layer()
    if layer is None or not layer.metrics:
        return SemanticByDay(
            env=env, total=0, today=today, counted_at=dt.datetime.now(dt.UTC), metrics=[], splits=[]
        )
    catalog = v1_semantic.catalog_of(layer, env)
    engine = v1_semantic._engine(request, env, None)
    try:
        hidden = policies_for_reader(root)
    except ValueError as exc:
        raise BackendUnavailableError("The project's access_policies are not valid.") from exc
    # People from whom something is hidden each get numbers of their own.
    reader = (current_reader(), hidden.model_dump_json()) if hidden is not None else None
    loaded_at = await _loaded_at(request, env, (model.table for model in layer.models))
    kept = _kept_for((root, env), (engine.name, engine.scope, repr(layer), today, loaded_at))

    async def work() -> SemanticByDay:
        asked = SemanticQueryRequest(metrics=[metric.name for metric in catalog.metrics][:50])
        v1_semantic._audit(request, env, engine.name, asked, "received")
        try:
            answer = await _count(_Counting(layer, engine, today), catalog)
        except BackendUnavailableError:
            v1_semantic._audit(request, env, engine.name, asked, "unavailable")
            raise
        v1_semantic._audit(request, env, engine.name, asked, "completed")
        return answer

    return await kept.get(reader, work)
