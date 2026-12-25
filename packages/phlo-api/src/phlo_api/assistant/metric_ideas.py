"""Metrics worth having for one table, checked against what the project counts already."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from phlo.capabilities.model_providers import ModelUnavailable
from phlo.semantic.definitions import (
    Dimension,
    Measure,
    Metric,
    SemanticLayer,
    SemanticModel,
)
from phlo.semantic.errors import SemanticError
from phlo.semantic.expressions import column_names
from pydantic import ValidationError

from phlo_api.assistant.asking import TEXT, Asking, answer_shape, many
from phlo_api.assistant.schema_text import known_tables, semantic_layer
from phlo_api.assistant.sql import schema_words

_MOST = 6
_AGGREGATIONS = ("sum", "count", "count_distinct", "avg", "min", "max", "sum_boolean")
_SHAPE = answer_shape(
    counted=many(
        answer_shape(
            name=TEXT,
            label=TEXT,
            description=TEXT,
            agg={"type": "string", "enum": list(_AGGREGATIONS)},
            expr=TEXT,
        )
    ),
    divided=many(answer_shape(name=TEXT, label=TEXT, description=TEXT, top=TEXT, bottom=TEXT)),
    split_by=many(
        answer_shape(
            name=TEXT, description=TEXT, kind={"type": "string", "enum": ["categorical", "time"]}
        )
    ),
)
_TASK = """You define the business numbers of a company, from one table of its data lakehouse.
In "counted", put up to 4 numbers that add up or count something in the table. "agg" is how, and \
"expr" is a column or a simple SQL expression over columns of this table, without the aggregation. \
To count rows, use count with the expression 1. A row can be a total already, such as the sales \
of one day: then add up its column with the number of orders, and do not count its rows.
In "divided", put up to 2 numbers that divide one number by another, such as an average per order \
or a share. "top" and "bottom" are names of numbers in "counted" or ones the project already has. \
Both are sums or counts, never averages, and the description must say the same as top divided by \
bottom. Leave it out when one of the two is missing.
In "split_by", put up to 5 columns that people will want to split the numbers by. "name" is the \
column. Use time only for dates and times.
Names are short, in lower case with underscores. A label is a few plain words. A description is one \
short sentence that says what is counted and what is not. Do not repeat a number or a split that \
the project already has."""


async def suggest_metrics(asking: Asking) -> dict[str, Any]:
    """Measures with their metrics, ratios, and ways to split them."""
    await asking.doing("Looking at the table")
    # Whether the person may see the project's metrics at all.
    await asking.lookups.get("semantic")
    table = await asking.lookups.table(asking.given["asset_id"])
    known = next(
        (
            item
            for item in await known_tables(asking.lookups)
            if item.name.lower() == (table["relation"] or "").lower()
        ),
        None,
    )
    if known is None or not known.columns:
        raise ModelUnavailable("This table cannot be queried, so there is nothing to count yet.")
    layer = semantic_layer() or SemanticLayer(models=(), metrics=())
    asking.show("names", "types", "descriptions", "the metrics you have")
    await asking.doing("Drafting metrics")
    own = next((item for item in layer.models if item.table.lower() == known.name.lower()), None)
    has = [f"  {metric.name}" for metric in layer.metrics]
    splits = [f"  {item.name}" for item in own.dimensions] if own else []
    text = "\n\n".join(
        [
            schema_words([known]),
            *(["The project already has these numbers:\n" + "\n".join(has)] if has else []),
            *(["And these ways to split them:\n" + "\n".join(splits)] if splits else []),
        ]
    )
    answer = await asking.ask_for(_TASK, text, _SHAPE)
    draft = _Draft(layer, own, known.columns)
    engine = await asking.lookups.engine()
    for item in _items(answer["counted"])[:_MOST]:
        problem = draft.count(item)
        if problem is None and engine.get("can_explain"):
            value = draft.items[-1]["measure"]
            problem = await asking.lookups.explain(f"select {_try(value)} from {known.name}")
            if problem:
                draft.items[-1]["problem"] = "The query engine cannot count it this way."
                draft.drop(draft.items[-1])
    for item in _items(answer["divided"])[:_MOST]:
        draft.divide(item)
    for item in _items(answer["split_by"])[:_MOST]:
        draft.split(item)
    return {"items": draft.items, "splits": draft.splits}


def _try(measure: Mapping[str, Any]) -> str:
    value, agg = measure.get("expr") or "1", measure["agg"]
    if agg == "count_distinct":
        return f"count(distinct {value})"
    if agg == "sum_boolean":
        return f"sum(case when {value} then 1 else 0 end)"
    return f"{agg}({value})"


class _Draft:
    """What was suggested, each part checked on its own so that one mistake costs one line."""

    def __init__(
        self, layer: SemanticLayer, own: SemanticModel | None, columns: Mapping[str, str]
    ) -> None:
        self._columns = {name.lower(): kind for name, kind in columns.items()}
        self._metrics = {metric.name for metric in layer.metrics}
        self._taken = self._metrics | {
            part.name
            for model in layer.models
            for part in (*model.measures, *model.dimensions, *model.entities)
        }
        self._splits = {part.name for part in own.dimensions} if own else set()
        self._new: set[str] = set()
        averages = {
            part.name for model in layer.models for part in model.measures if part.agg == "avg"
        }
        self._averages = {
            metric.name
            for metric in layer.metrics
            if metric.measure and metric.measure.name in averages
        }
        self.items: list[dict[str, Any]] = []
        self.splits: list[dict[str, Any]] = []

    def count(self, item: Mapping[str, Any]) -> str | None:
        name, expr, agg = _text(item, "name"), _text(item, "expr") or "1", _text(item, "agg")
        if agg == "count" and expr in {"1", "*"} and (total := self._total(name)):
            agg, expr = "sum", total
        measure = {"name": name, "agg": agg, "expr": expr}
        said = {"label": _text(item, "label"), "description": _text(item, "description")}
        metric = {"name": name, **said, "type": "simple", "measure": name}
        problem = self._name(name) or self._unknown(expr)
        if problem is None:
            problem = _refused(Measure, measure) or _refused(Metric, metric)
        self.items.append(
            {
                **said,
                "name": name,
                "how": _try(measure),
                "measure": measure,
                "metric": metric,
                "needs": [],
                "problem": problem,
            }
        )
        if problem is None:
            self._new.add(name)
            if measure["agg"] == "avg":
                self._averages.add(name)
        return problem

    def _total(self, name: str) -> str | None:
        """The column that has this count already, as "orders" has for a number of daily orders."""
        return next(
            (
                column
                for column, kind in self._columns.items()
                if {column, column.removesuffix("s")} & set(name.lower().split("_"))
                and kind.lower().startswith(("bigint", "int", "smallint", "decimal", "hugeint"))
            ),
            None,
        )

    def drop(self, item: Mapping[str, Any]) -> None:
        """It cannot be counted after all, so nothing may be divided by it."""
        self._new.discard(item["name"])

    def divide(self, item: Mapping[str, Any]) -> None:
        name, top, bottom = (_text(item, key) for key in ("name", "top", "bottom"))
        said = {"label": _text(item, "label"), "description": _text(item, "description")}
        metric = {"name": name, **said, "type": "ratio", "numerator": top, "denominator": bottom}
        problem = self._name(name)
        missing = [part for part in (top, bottom) if part not in self._metrics | self._new]
        if problem is None and missing:
            problem = f"There is no number called {missing[0]}, so this can’t be counted yet."
        averages = [part for part in (top, bottom) if part in self._averages]
        if problem is None and averages:
            problem = f"{averages[0]} is an average already, so dividing with it says nothing."
        self.items.append(
            {
                **said,
                "name": name,
                "how": f"{top} ÷ {bottom}",
                "measure": None,
                "metric": metric,
                "needs": [part for part in dict.fromkeys((top, bottom)) if part in self._new],
                "problem": problem or _refused(Metric, metric),
            }
        )

    def split(self, item: Mapping[str, Any]) -> None:
        name = _text(item, "name").lower()
        if name in self._splits or name not in self._columns:
            return
        kind = self._columns[name].lower()
        # The type of the column says better than the model whether it is a time.
        time = kind.startswith(("date", "timestamp"))
        dimension: dict[str, Any] = {"name": name, "description": _text(item, "description")}
        if time:
            dimension |= {"type": "time", "time_granularity": "day"}
        if self._name(name) is None and _refused(Dimension, dimension) is None:
            self._splits.add(name)
            self.splits.append(
                {"name": name, "description": dimension["description"], "dimension": dimension}
            )

    def _name(self, name: str) -> str | None:
        if name in self._taken | self._new:
            return f"There is a {name} already."
        return None

    def _unknown(self, expr: str) -> str | None:
        try:
            names = column_names(expr)
        except SemanticError:
            return "How it is counted is not valid SQL."
        gone = [name for name in names if name.lower() not in self._columns]
        return f"The table has no {gone[0]} column, so this can’t be counted yet." if gone else None


def _refused(kind: type[Dimension | Measure | Metric], data: Mapping[str, Any]) -> str | None:
    try:
        kind.model_validate(data)
    except ValidationError as exc:
        where = ".".join(str(part) for part in exc.errors()[0]["loc"]) or "definition"
        return f"Its {where} is not one that can be used."
    return None


def _items(value: Any) -> list[Mapping[str, Any]]:
    return [item for item in value if isinstance(item, Mapping)] if isinstance(value, list) else []


def _text(item: Mapping[str, Any], key: str) -> str:
    return " ".join(str(item.get(key) or "").split())


__all__ = ["suggest_metrics"]
