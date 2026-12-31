"""The graphs on Observatory's Home page, as the project chooses them in ``observatory/home.yml``.

Each graph is one metric, by day or split by something::

    graphs:
      - metric: revenue
      - metric: average_order_value
        by: customers__city
        days: 30
        order: largest
        most: 10
      - metric: orders
        by: order_status
        share: true

Without the file, or without ``graphs`` in it, Observatory picks some from the project's metrics.
An empty list shows none.
"""

from __future__ import annotations

from collections.abc import Sequence
from pathlib import Path
from typing import Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator

from phlo.config.yaml_blocks import render_changes
from phlo.description_files import PlannedFile
from phlo.exceptions import PhloConfigError
from phlo.semantic.compiler import SemanticCompiler, SemanticQuery, resolve_dimension
from phlo.semantic.definitions import NAME_PATTERN, SemanticLayer
from phlo.semantic.errors import SemanticError
from phlo.yaml_reader import load_yaml

FILE = "observatory/home.yml"
MOST_GRAPHS = 24
MOST_DAYS = 366
# One bar for each day has to stay wide enough to see.
MOST_DAILY_BARS = 92
MOST_PARTS = 50

Order = Literal["largest", "smallest", "name"]
# What can be added up over groups of rows, so that a part of it is a share of the whole.
_ADDS_UP = frozenset({"sum", "count", "sum_boolean"})


class HomeGraph(BaseModel):
    """One graph. What is left out, Observatory works out from the numbers."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    metric: str = Field(pattern=NAME_PATTERN)
    # A dimension to split the metric by. Without it, there is one number for each day.
    by: str | None = Field(default=None, min_length=1, max_length=200)
    # What to call it, in place of the metric's own label.
    title: str | None = Field(default=None, min_length=1, max_length=80)
    # The last days to count.
    days: int | None = Field(default=None, ge=1, le=MOST_DAYS, strict=True)
    order: Order | None = None
    # How many parts to show.
    most: int | None = Field(default=None, ge=1, le=MOST_PARTS, strict=True)
    # Each part as a percentage of the whole.
    share: bool = Field(default=False, strict=True)

    @model_validator(mode="after")
    def _only_what_counts(self) -> HomeGraph:
        if self.by is None:
            unused = [name for name in ("order", "most", "share") if getattr(self, name)]
            if unused:
                raise ValueError(f"{', '.join(unused)} only counts together with by")
            if self.days is not None and self.days > MOST_DAILY_BARS:
                raise ValueError(f"a graph by day shows at most {MOST_DAILY_BARS} days")
        return self


class _File(BaseModel):
    model_config = ConfigDict(extra="forbid")

    graphs: list[HomeGraph] | None = Field(default=None, max_length=MOST_GRAPHS)


def text_of(root: Path) -> str:
    """The file as it is now, and nothing where there is none."""
    try:
        return (root / FILE).read_text(encoding="utf-8")
    except FileNotFoundError:
        return ""
    except UnicodeDecodeError as exc:
        raise _unreadable("It is not UTF-8 text. Save it as UTF-8.") from exc


def graphs_in(text: str) -> list[HomeGraph] | None:
    """The graphs that ``text`` chooses, or None when it leaves that to Observatory.

    Raises PhloConfigError when it cannot be read.
    """
    try:
        return _File.model_validate(load_yaml(text) or {}).graphs
    except yaml.YAMLError as exc:
        raise _unreadable(f"It is not valid YAML: {exc}") from exc
    except ValidationError as exc:
        error = exc.errors()[0]
        place = ".".join(str(part) for part in error["loc"])
        said = str(error["msg"]).removeprefix("Value error, ")
        raise _unreadable(f"{place}: {said}" if place else said) from exc


def chosen_graphs(root: Path) -> list[HomeGraph] | None:
    """The graphs that the project chose, or None when it leaves that to Observatory."""
    return graphs_in(text_of(root))


def adds_up(layer: SemanticLayer, name: str) -> bool:
    """Whether the parts of a metric make up the whole, which those of an average do not."""
    metric = layer.metric(name)
    if metric is None or metric.type != "simple" or metric.measure is None:
        return False
    found = layer.measure(metric.measure.name)
    return found is not None and found[1].agg in _ADDS_UP


def wrong_with(layer: SemanticLayer | None, graph: HomeGraph) -> str | None:
    """Why the project's metrics cannot fill this graph, or None when they can."""
    if layer is None or layer.metric(graph.metric) is None:
        return f"There is no metric called {graph.metric}."
    if graph.by is None:
        return None
    try:
        if resolve_dimension(layer, graph.by).is_time:
            return f"{graph.by} is a date. Leave out by to show {graph.metric} for each day."
        SemanticCompiler(layer).compile(
            SemanticQuery(metrics=(graph.metric,), dimensions=(graph.by,))
        )
    except SemanticError as exc:
        return f"{graph.metric} cannot be split by {graph.by}: {exc}."
    if graph.share and not adds_up(layer, graph.metric):
        return f"{graph.metric} does not add up, so its parts are no share of a whole."
    return None


def check_graphs(root: Path, layer: SemanticLayer | None) -> None:
    """Raise PhloConfigError for a graph that the project's metrics cannot fill."""
    for graph in chosen_graphs(root) or []:
        if wrong := wrong_with(layer, graph):
            raise _unreadable(wrong)


def plan_graphs(root: Path, graphs: Sequence[HomeGraph] | None) -> PlannedFile:
    """The file with these graphs in it, or with none so that Observatory picks them."""
    before = text_of(root)
    graphs_in(before)
    said = {} if graphs is None else {"graphs": [_said(graph) for graph in graphs]}
    text = render_changes(before, said) if said else _without_graphs(before)
    return PlannedFile(FILE, text)


def _without_graphs(text: str) -> str:
    # A file that says nothing leaves the choice to Observatory. A change cannot take one away.
    kept = [line for line in render_changes(text, {}).splitlines() if line.startswith("#")]
    return "\n".join(kept or ["# Observatory picks the graphs on Home."]) + "\n"


def _said(graph: HomeGraph) -> dict[str, object]:
    return graph.model_dump(exclude_defaults=True)


def _unreadable(why: str) -> PhloConfigError:
    return PhloConfigError(message=f"The graphs in {FILE} cannot be read", suggestions=[why])


__all__ = [
    "FILE",
    "MOST_DAILY_BARS",
    "MOST_DAYS",
    "MOST_GRAPHS",
    "MOST_PARTS",
    "HomeGraph",
    "Order",
    "adds_up",
    "check_graphs",
    "chosen_graphs",
    "graphs_in",
    "plan_graphs",
    "text_of",
    "wrong_with",
]
