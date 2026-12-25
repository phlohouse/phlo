"""The tables of the lakehouse as a model reads them: names, types and what they are."""

from __future__ import annotations

import asyncio
import re
from collections import Counter
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field

from phlo.descriptions import project_descriptions
from phlo.semantic.definitions import SemanticLayer, project_semantic_layer
from phlo.semantic.errors import SemanticError

from phlo_api import engine_columns
from phlo_api.api.operation_controls import project_root
from phlo_api.api.v1 import _targets
from phlo_api.assistant.lookups import LookupRefused, Lookups
from phlo_api.errors import PhloApiError

_WORD = re.compile(r"[a-z0-9]+")
# What fits in the memory of a small model, with room for the answer.
_MOST_TABLES = 12
_MOST_COLUMNS = 260
_LAYERS: Mapping[str, float] = {
    "gold": 1.5,
    "marts": 1.5,
    "silver": 0.5,
    "raw": -1.0,
    "bronze": -1.0,
}
# Columns that phlo and its tools add to a table for themselves.
_OF_TOOLS = ("_dlt_", "_phlo_")


@dataclass(frozen=True)
class KnownTable:
    """A table that the person asking may know of."""

    name: str
    # Column names with their types.
    columns: Mapping[str, str]
    description: str | None = None
    words: Mapping[str, str] = field(default_factory=dict)

    def text(self) -> str:
        """The table as the model reads it."""
        head = f"table {self.name}" + (
            f"  -- {_line(self.description)}" if self.description else ""
        )
        lines = [
            f"  {column} {kind}"
            + (f"  -- {_line(said)}" if (said := self.words.get(column.lower())) else "")
            for column, kind in self.columns.items()
        ]
        return "\n".join([head, *lines])


async def known_tables(lookups: Lookups) -> list[KnownTable]:
    """Every table that the person may know of, with its columns."""
    catalog = await lookups.get("query/catalog")
    names = [
        f"{schema['name']}.{table}"
        for item in catalog["catalogs"]
        for schema in item["schemas"]
        for table in schema["tables"]
    ]
    try:
        held = await asyncio.shield(
            engine_columns.read_columns(lookups.env, _targets()[lookups.env])
        )
    except PhloApiError as exc:
        raise LookupRefused(exc.message) from exc
    said = await asyncio.to_thread(project_descriptions, project_root())
    found = []
    for name in names:
        words = said.get(name.lower())
        columns = held.get(name.lower(), {})
        found.append(
            KnownTable(
                name=name,
                columns={
                    column: kind
                    for column, kind in columns.items()
                    if not column.startswith(_OF_TOOLS)
                },
                description=words.description if words else None,
                words=words.columns if words else {},
            )
        )
    return found


def pick_tables(
    tables: Sequence[KnownTable], question: str, first: Iterable[str] = ()
) -> list[KnownTable]:
    """The tables that ``question`` is most likely about. Those in ``first`` always count."""
    needed = {name.lower() for name in first}
    scores = _scores(tables, question)
    ranked = sorted(
        tables, key=lambda table: (table.name.lower() not in needed, -scores[table.name])
    )
    picked: list[KnownTable] = []
    columns = 0
    for table in ranked[:_MOST_TABLES]:
        columns += len(table.columns)
        if picked and columns > _MOST_COLUMNS and table.name.lower() not in needed:
            break
        picked.append(table)
    return picked


def has_it_all(tables: Sequence[KnownTable], question: str) -> str:
    """Names one table that has every column the question speaks of, if there is one.

    A small model otherwise joins tables that it does not need.
    """
    columns = {
        table.name: {word: column for column in table.columns for word in _words(column)}
        for table in tables
    }
    spoken = {word for word in _words(question) if any(word in held for held in columns.values())}
    if not spoken:
        return ""
    scores = _scores(tables, question)
    whole = [name for name, held in columns.items() if spoken <= set(held)]
    if not whole:
        return ""
    best = max(whole, key=lambda name: scores[name])
    held = ", ".join(sorted({columns[best][word] for word in spoken}))
    return f"{best} has {held} by itself, so you may need no other table."


def _scores(tables: Sequence[KnownTable], question: str) -> dict[str, float]:
    asked = set(_words(question))
    holds = {
        table.name: (
            set(_words(table.name.partition(".")[2])),
            {word for column in table.columns for word in _words(column)},
            set(_words(" ".join([table.description or "", *table.words.values()]))),
        )
        for table in tables
    }
    # A word that nearly every table has says little about which one is meant.
    common = Counter(word for parts in holds.values() for word in set().union(*parts))
    scores = {}
    for name, (own, columns, said) in holds.items():
        score = _LAYERS.get(name.partition(".")[0].lower(), 0.0)
        for word in asked:
            weight = 1.0 / (1 + common[word] / 10)
            score += weight * (4 * (word in own) + 2 * (word in columns) + (word in said))
        scores[name] = score
    return scores


def _words(text: str) -> list[str]:
    return [
        word.removesuffix("s") if len(word) > 3 else word for word in _WORD.findall(text.lower())
    ]


def _line(text: str | None) -> str:
    return " ".join((text or "").split())


def semantic_layer() -> SemanticLayer | None:
    """The project's metrics, or None when there are none that can be read."""
    try:
        return project_semantic_layer(project_root())
    except SemanticError:
        return None


def row_keys(layer: SemanticLayer | None) -> dict[str, str]:
    """The column that is different in each row, by table, where the project says so."""
    return {
        model.table.lower(): key.sql.lower()
        for model in (layer.models if layer else ())
        if (key := model.primary_entity) is not None
    }


def metrics_text(layer: SemanticLayer | None, tables: Iterable[str]) -> str:
    """How the project counts things, for the metrics that read one of ``tables``."""
    if layer is None:
        return ""
    known = {name.lower() for name in tables}
    lines = []
    for metric in layer.metrics:
        found = layer.measure(metric.measure.name) if metric.measure else None
        if found is None or found[0].table.lower() not in known:
            continue
        model, measure = found
        where = f" where {metric.filter}" if metric.filter else ""
        about = f"  -- {_line(metric.description)}" if metric.description else ""
        lines.append(
            f"  {metric.name} = {measure.agg}({measure.sql}) from {model.table}{where}{about}"
        )
    joins = [
        f"  {model.table}.{entity.sql} = {other.table}.{key.sql}"
        for model in layer.models
        for entity in model.entities
        if entity.type == "foreign"
        and (other := layer.model_for_entity(entity.name)) is not None
        and (key := other.primary_entity) is not None
        and {model.table.lower(), other.table.lower()} <= known
    ]
    parts = []
    if lines:
        parts.append("How this project counts things:\n" + "\n".join(lines))
    if joins:
        parts.append("How the tables belong together:\n" + "\n".join(joins))
    return "\n\n".join(parts)
