"""The graphs on Observatory's Home page: which ones, and what is in them.

The project chooses them in ``observatory/home.yml`` (:mod:`phlo.home_graphs`). Until it does,
Home shows its first metrics for the last four weeks, and two ways to split them. Counting
reads whole tables, so an answer is kept until a table behind it is loaded again.
"""

from __future__ import annotations

import asyncio
import datetime as dt
import hashlib
from collections.abc import Hashable, Iterable, Sequence
from dataclasses import dataclass
from typing import Any

from fastapi import APIRouter, Query, Request
from phlo.capabilities.read_only_query import (
    ReadOnlyQueryInvalid,
    ReadOnlyQueryLimitExceeded,
    ReadOnlyQueryRejected,
    ReadOnlyQueryUnavailable,
)
from phlo.config.project import project_timezone
from phlo.exceptions import PhloConfigError
from phlo.home_graphs import (
    MOST_GRAPHS,
    HomeGraph,
    Order,
    adds_up,
    graphs_in,
    plan_graphs,
    text_of,
    wrong_with,
)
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
from phlo_api.api.v1_descriptions import SavedDescriptions, save_files
from phlo_api.api.v1_semantic import (
    SemanticCatalog,
    SemanticDimensionView,
    SemanticMetricView,
    SemanticQueryRequest,
)
from phlo_api.errors import BackendUnavailableError, ConflictError, UnprocessableInputError
from phlo_api.kept import Kept
from phlo_api.v1_contract import Environment, WireModel

router = APIRouter(tags=["v1 home"])
logger = get_logger(__name__)

# What Home picks when nobody chose.
_PICKED_METRICS = 4
_PICKED_SPLITS = 2
# Fewer parts than this say less than the number itself.
_FEWEST_PARTS = 3
_MOST_TRIED = 4

DAILY_DAYS = 28
SPLIT_DAYS = 7
SHOWN_PARTS = 5
# As many as a month has days: hours, weekdays and months fit too.
SHOWN_STEPS = 31
# To put parts in order by their name, all of them have to be read.
_READ_PARTS = 400
# A table that phlo does not load can change without phlo knowing.
_FRESH, _KEPT = 3600.0, 24 * 3600.0
_BY_DAY = frozenset({None, "hour", "day"})
_REFUSED = (SemanticError, ReadOnlyQueryInvalid, ReadOnlyQueryRejected, ReadOnlyQueryLimitExceeded)


class MetricDay(WireModel):
    day: dt.date
    # Nothing when the table has no row for that day.
    value: float | None


class MetricPart(WireModel):
    name: str
    # Nothing for a step that has no rows, such as an hour at night.
    value: float | None


class HomeGraphView(WireModel):
    """One graph with its numbers: ``by_day`` without a split, and ``parts`` with one."""

    # As it is, or would be, in the project's file.
    graph: HomeGraph
    label: str | None
    description: str | None
    by_label: str | None
    # The parts of an average, or of a percentage, do not add up to the whole.
    adds_up: bool
    # What counts where the graph does not say. No days means all there are.
    days: int | None
    order: Order | None
    most: int | None
    since: dt.date | None
    until: dt.date | None
    # Every day up to the newest one with a number, oldest first.
    by_day: list[MetricDay]
    parts: list[MetricPart]
    # The parts follow on each other, such as the hours of a day.
    steps: bool
    # There are more parts than are shown.
    more: bool
    # Why it could not be counted.
    said: str | None


class HomeGraphs(WireModel):
    env: Environment
    # Whether the project chose these. Otherwise phlo did.
    chosen: bool
    # Names what the project's file says now, so that saving does not undo someone else's choice.
    revision: str
    # How many metrics the project has, shown here or not.
    total: int = Field(ge=0)
    # The day it was when these were counted, by the project's clock.
    today: dt.date
    counted_at: AwareDatetime
    graphs: list[HomeGraphView]


class NewHomeGraphs(WireModel):
    # None leaves the choice to phlo.
    graphs: list[HomeGraph] | None = Field(max_length=MOST_GRAPHS)
    # From the answer that the choice was made on.
    revision: str = Field(max_length=64)


# One per environment, thrown away once a table behind the metrics has been loaded.
_answers: dict[Hashable, tuple[Hashable, Kept[HomeGraphs]]] = {}


def forget() -> None:
    """Count again on the next request."""
    _answers.clear()


def _kept_for(place: Hashable, version: Hashable) -> Kept[HomeGraphs]:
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


def _part_name(value: Any) -> str:
    if value is None:
        return "Empty"
    # Some engines give an hour as 7.0.
    return str(int(value)) if isinstance(value, float) and value.is_integer() else str(value)


def _step(part: MetricPart) -> float | None:
    """The number that a part is named after, such as the hour 7."""
    try:
        return float(part.name)
    except ValueError:
        return None


def _in_order(parts: list[MetricPart]) -> tuple[list[MetricPart], bool]:
    """The parts by their name, and whether they are steps: numbers that follow on each other."""
    named = [part for part in parts if part.name != "Empty"]
    empty = [part for part in parts if part.name == "Empty"]
    steps = {number: part for part in named if (number := _step(part)) is not None}
    if len(steps) < len(named) or not steps:
        return [*sorted(named, key=lambda part: part.name.casefold()), *empty], False
    first, last = min(steps), max(steps)
    whole = all(number.is_integer() for number in steps)
    # An hour without rows is a gap, and not left out.
    if whole and last - first < 2 * SHOWN_STEPS:
        return [
            steps.get(number) or MetricPart(name=str(number), value=None)
            for number in range(int(first), int(last) + 1)
        ] + empty, True
    return [*(steps[number] for number in sorted(steps)), *empty], True


@dataclass(frozen=True)
class _Split:
    parts: list[MetricPart]
    order: Order
    most: int
    steps: bool
    more: bool


class _Counting:
    """Counts graphs on one engine, one question at a time."""

    def __init__(
        self, layer: SemanticLayer, engine: SemanticEngine, today: dt.date, catalog: SemanticCatalog
    ) -> None:
        self.layer, self.engine, self.today = layer, engine, today
        self.metrics = {item.name: item for item in catalog.metrics}
        self.dimensions = {item.name: item for item in catalog.dimensions}
        self.dates = {item.name: _day_dimension(item, self.dimensions) for item in catalog.metrics}
        self.newest: dict[str, dt.date | None] = {}

    async def _ask(self, query: SemanticQuery) -> list[dict[str, Any]]:
        _, answer = await run_semantic_query(
            self.layer, query, self.engine, row_limit=query.limit or 1
        )
        return answer["rows"]

    async def _days(
        self, metrics: Sequence[str], dimension: str, count: int
    ) -> dict[str, list[MetricDay]]:
        by_day = f"{dimension}__day"
        rows = await self._ask(
            SemanticQuery(
                metrics=tuple(metrics),
                dimensions=(by_day,),
                # What is planned or mistyped for a later day is not the newest number.
                where=_between(dimension, None, self.today),
                order_by=(f"-{by_day}",),
                limit=count,
            )
        )
        found = {day: row for row in rows if (day := _day(row.get(by_day))) is not None}
        return {name: self._filled(found, name, count) for name in metrics}

    @staticmethod
    def _filled(found: dict[dt.date, dict[str, Any]], name: str, count: int) -> list[MetricDay]:
        counted = {
            day: value
            for day, row in found.items()
            if (value := _number(row.get(name))) is not None
        }
        if not counted:
            return []
        newest = max(counted)
        first = max(min(counted), newest - dt.timedelta(days=count - 1))
        return [
            MetricDay(day=day, value=counted.get(day))
            for day in (first + dt.timedelta(days=n) for n in range((newest - first).days + 1))
        ]

    async def daily(
        self, metrics: Sequence[str], dimension: str, count: int
    ) -> tuple[dict[str, list[MetricDay]], dict[str, str]]:
        """The numbers of each metric, and why one has none."""
        try:
            numbers = await self._days(metrics, dimension, count)
        except _REFUSED as exc:
            if len(metrics) == 1:
                logger.info("home_metric_refused", metric=metrics[0], exc_info=True)
                return {}, {metrics[0]: str(exc)}
        else:
            for name, days in numbers.items():
                self.newest[name] = days[-1].day if days else None
            return numbers, {}
        # One that cannot be counted must not hide the others.
        numbers, said = {}, {}
        for metric in metrics:
            more, why = await self.daily([metric], dimension, count)
            numbers.update(more)
            said.update(why)
        return numbers, said

    async def _newest(self, metric: str, dimension: str) -> dt.date | None:
        if metric not in self.newest:
            days = (await self._days([metric], dimension, DAILY_DAYS))[metric]
            self.newest[metric] = days[-1].day if days else None
        return self.newest[metric]

    async def _parts(
        self, metric: str, by: str, where: tuple[str, ...], order_by: str
    ) -> list[MetricPart]:
        rows = await self._ask(
            SemanticQuery(
                metrics=(metric,),
                dimensions=(by,),
                where=where,
                # Equal ones stay in the same place each time.
                order_by=(order_by,) if order_by == by else (order_by, by),
                limit=_READ_PARTS,
            )
        )
        return [
            MetricPart(name=_part_name(row.get(by)), value=value)
            for row in rows
            if (value := _number(row.get(metric))) is not None
        ]

    async def _split(self, graph: HomeGraph, by: str, where: tuple[str, ...]) -> _Split:
        smallest = graph.order == "smallest"
        parts = await self._parts(
            graph.metric, by, where, graph.metric if smallest else f"-{graph.metric}"
        )
        order = graph.order
        every = len(parts) < _READ_PARTS
        steps = False
        if order in (None, "name"):
            if order == "name" and not every:
                parts = await self._parts(graph.metric, by, where, by)
            named, steps = _in_order(parts)
            # Numbers that are many are more likely names, such as those of shops.
            if order is None and every and steps and len(named) <= SHOWN_STEPS + 1:
                order = "name"
            if order == "name":
                parts = named
            else:
                order, steps = "largest", False
        most = graph.most or (SHOWN_STEPS if order == "name" else SHOWN_PARTS)
        if graph.share:
            parts = await self._shares(graph.metric, where, parts)
        return _Split(
            parts=parts[:most],
            order=order or "largest",
            most=most,
            steps=steps,
            more=len(parts) > most,
        )

    async def _shares(
        self, metric: str, where: tuple[str, ...], parts: list[MetricPart]
    ) -> list[MetricPart]:
        rows = await self._ask(SemanticQuery(metrics=(metric,), where=where, limit=1))
        whole = _number(rows[0].get(metric)) if rows else None
        if any((part.value or 0) < 0 for part in parts):
            raise SemanticError(f"Some parts of {metric} are below 0, so they are no shares.")
        return [
            MetricPart(
                name=part.name,
                value=100 * part.value / whole if whole and part.value is not None else None,
            )
            for part in parts
        ]

    def _view(self, graph: HomeGraph, **found: Any) -> HomeGraphView:
        metric = self.metrics.get(graph.metric)
        by = self.dimensions.get(graph.by or "")
        return HomeGraphView.model_validate(
            {
                "graph": graph,
                "label": metric.label if metric else None,
                "description": metric.description if metric else None,
                "by_label": by.label if by else None,
                "adds_up": adds_up(self.layer, graph.metric),
                "days": graph.days or (SPLIT_DAYS if graph.by else DAILY_DAYS),
                "order": graph.order,
                "most": graph.most,
                "since": None,
                "until": None,
                "by_day": [],
                "parts": [],
                "steps": False,
                "more": False,
                "said": None,
                **found,
            }
        )

    async def split(self, graph: HomeGraph) -> HomeGraphView:
        """The parts of a graph's metric over its last days."""
        assert graph.by is not None
        dimension = self.dates.get(graph.metric)
        since = until = None
        try:
            if dimension is not None:
                until = await self._newest(graph.metric, dimension)
                if until is None:
                    return self._view(graph)
                since = until - dt.timedelta(days=(graph.days or SPLIT_DAYS) - 1)
            elif graph.days is not None:
                return self._view(graph, said="It has no date to count the last days by.")
            where = _between(dimension, since, until) if dimension and until else ()
            found = await self._split(graph, graph.by, where)
        except _REFUSED as exc:
            logger.info("home_split_refused", metric=graph.metric, by=graph.by, exc_info=True)
            return self._view(graph, said=str(exc))
        return self._view(
            graph,
            days=(graph.days or SPLIT_DAYS) if dimension else None,
            since=since,
            until=until,
            order=found.order,
            most=found.most,
            parts=found.parts,
            steps=found.steps,
            more=found.more,
        )

    async def count(self, graphs: Sequence[HomeGraph]) -> list[HomeGraphView]:
        """Each graph with its numbers, or with why it has none."""
        views: dict[int, HomeGraphView] = {}
        together: dict[tuple[str, int], list[int]] = {}
        for at, graph in enumerate(graphs):
            if wrong := wrong_with(self.layer, graph):
                views[at] = self._view(graph, said=wrong)
            elif graph.by is None:
                if (dimension := self.dates.get(graph.metric)) is None:
                    views[at] = self._view(graph, said="It has no date to count it by.")
                else:
                    together.setdefault((dimension, graph.days or DAILY_DAYS), []).append(at)
        # Metrics by the same date are one question.
        for (dimension, count), places in together.items():
            names = list(dict.fromkeys(graphs[at].metric for at in places))
            numbers, said = await self.daily(names, dimension, count)
            for at in places:
                name = graphs[at].metric
                views[at] = self._view(
                    graphs[at], by_day=numbers.get(name, []), said=said.get(name)
                )
        for at, graph in enumerate(graphs):
            if at not in views:
                views[at] = await self.split(graph)
        return [views[at] for at in range(len(graphs))]

    async def pick(self) -> list[HomeGraphView]:
        """What to show when nobody chose: the first metrics, and the first of them split up."""
        dated = [name for name, dimension in self.dates.items() if dimension is not None]
        views = await self.count([HomeGraph(metric=name) for name in dated[:_PICKED_METRICS]])
        first = next((view.graph.metric for view in views if view.by_day), None)
        if first is None:
            return views
        ways = [
            name
            for name in self.metrics[first].dimensions
            if self.dimensions[name].type == "categorical"
        ]
        splits: list[HomeGraphView] = []
        for way in ways[:_MOST_TRIED]:
            view = await self.split(HomeGraph(metric=first, by=way))
            if not view.steps and not view.adds_up and view.parts:
                view = await self._shared_out(dated, way) or view
            if sum(part.value is not None for part in view.parts) >= _FEWEST_PARTS:
                splits.append(view)
            if len(splits) == _PICKED_SPLITS:
                break
        return [*views, *splits]

    async def _shared_out(self, dated: list[str], way: str) -> HomeGraphView | None:
        """How the rows behind an average are divided, which says more than an average of each."""
        whole = [
            name
            for name in dated
            if way in self.metrics[name].dimensions and adds_up(self.layer, name)
        ]
        # A number of rows before an amount.
        name = min(whole, key=lambda name: not self._counts_rows(name), default=None)
        if name is None:
            return None
        view = await self.split(HomeGraph(metric=name, by=way, share=True))
        return view if view.said is None else None

    def _counts_rows(self, name: str) -> bool:
        metric = self.layer.metric(name)
        found = self.layer.measure(metric.measure.name) if metric and metric.measure else None
        return found is not None and found[1].agg == "count"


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


def _revision(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()[:16]


def _project_file() -> tuple[str, list[HomeGraph] | None]:
    try:
        text = text_of(project_root())
        return _revision(text), graphs_in(text)
    except PhloConfigError as exc:
        raise UnprocessableInputError(" ".join([f"{exc.message}.", *exc.suggestions])) from exc


async def _counted(
    request: Request,
    env: Environment,
    graphs: list[HomeGraph] | None,
    *,
    revision: str,
    chosen: bool,
) -> HomeGraphs:
    root = project_root()
    today = dt.datetime.now(project_timezone(root)).date()
    layer = v1_semantic._layer() or SemanticLayer(models=(), metrics=())
    catalog = v1_semantic.catalog_of(layer, env)
    about = {"env": env, "chosen": chosen, "total": len(catalog.metrics), "today": today}
    # There is nothing to count, so it needs no engine.
    if graphs == [] or (graphs is None and not layer.metrics):
        now = dt.datetime.now(dt.UTC)
        return HomeGraphs.model_validate(
            {**about, "revision": revision, "counted_at": now, "graphs": []}
        )
    engine = v1_semantic._engine(request, env, None)
    try:
        hidden = policies_for_reader(root)
    except ValueError as exc:
        raise BackendUnavailableError("The project's access_policies are not valid.") from exc
    # People from whom something is hidden each get numbers of their own.
    reader = (current_reader(), hidden.model_dump_json()) if hidden is not None else None
    loaded_at = await _loaded_at(request, env, (model.table for model in layer.models))
    kept = _kept_for((root, env), (engine.name, engine.scope, repr(layer), today, loaded_at))

    async def work() -> HomeGraphs:
        names = (
            [graph.metric for graph in graphs]
            if graphs is not None
            else [metric.name for metric in layer.metrics]
        )
        asked = SemanticQueryRequest(metrics=list(dict.fromkeys(names))[:50])
        v1_semantic._audit(request, env, engine.name, asked, "received")
        counting = _Counting(layer, engine, today, catalog)
        try:
            views = await (counting.pick() if graphs is None else counting.count(graphs))
        except ReadOnlyQueryUnavailable as exc:
            v1_semantic._audit(request, env, engine.name, asked, "unavailable")
            raise BackendUnavailableError("The query engine is unavailable.") from exc
        v1_semantic._audit(request, env, engine.name, asked, "completed")
        return HomeGraphs.model_validate(
            {
                **about,
                "revision": revision,
                "counted_at": dt.datetime.now(dt.UTC),
                "graphs": views,
            }
        )

    answer = await kept.get((reader, None if graphs is None else tuple(graphs)), work)
    # The numbers stay when only the file around them changed.
    return answer.model_copy(update={"revision": revision, "chosen": chosen})


@router.get("/home/graphs", response_model=HomeGraphs)
async def v1_home_graphs(request: Request, env: Environment) -> HomeGraphs:
    """The graphs on Home with their numbers: the project's choice, or what phlo picks."""
    _target(request, env)
    revision, graphs = await asyncio.to_thread(_project_file)
    return await _counted(request, env, graphs, revision=revision, chosen=graphs is not None)


@router.post("/home/graphs/try", response_model=HomeGraphView)
async def v1_home_graph_try(
    request: Request, body: HomeGraph, env: Environment = Query()
) -> HomeGraphView:
    """One graph with its numbers, to look at before it goes on Home."""
    _target(request, env)
    answer = await _counted(request, env, [body], revision="", chosen=False)
    return answer.graphs[0]


@router.post("/home/graphs", response_model=SavedDescriptions)
async def v1_home_graphs_save(
    request: Request, body: NewHomeGraphs, env: Environment = Query()
) -> SavedDescriptions:
    """Choose the graphs on Home for everyone in the project, or leave the choice to phlo."""
    layer = v1_semantic._layer()
    for graph in body.graphs or []:
        if wrong := wrong_with(layer, graph):
            raise UnprocessableInputError(wrong)
    revision, _ = await asyncio.to_thread(_project_file)
    if revision != body.revision:
        raise ConflictError(
            "Someone changed the graphs on Home in the meantime. Open them again to see how."
        )
    note = "Choose the graphs on Home" if body.graphs is not None else "Let phlo pick Home's graphs"
    return await save_files(
        request, env, "home", note, lambda root: [plan_graphs(root, body.graphs)]
    )
