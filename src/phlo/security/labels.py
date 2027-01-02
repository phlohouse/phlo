"""The project's ``labels``: what someone said about columns, such as that one is personal.

They are in ``access/tables/`` or ``phlo.yaml``, a list with one entry for each table:

    labels:
      - table: sales.customers
        columns:
          email: personal
          phone: [personal, contact]

A column that a model makes from a labelled one has the label too, without an entry of
its own. ``without`` says which labels stop at a column, such as one with only hashes.
A label hides nothing until a rule in ``access_policies`` names it
(:class:`~phlo.security.access_policy.LabelAccessPolicy`).
"""

from __future__ import annotations

from collections.abc import Iterable, Iterator, Mapping
from dataclasses import dataclass, field
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator, model_validator

from phlo.column_origins import ALL, Made, Origin
from phlo.model_columns import ModelColumns
from phlo.security.access_policy import label_name

LABELS_KEY = "labels"
PERSONAL = "personal"


class TableLabels(BaseModel):
    """What one entry says about the columns of one table."""

    model_config = ConfigDict(extra="forbid", strict=True)

    table: str = Field(description="schema.table that the columns are in.")
    columns: dict[str, list[str]] = Field(
        default_factory=dict, description="Column name to its label, or to several."
    )
    without: dict[str, list[str]] = Field(
        default_factory=dict,
        description="Column name to the labels that it does not get from what it is made from.",
    )

    @field_validator("table")
    @classmethod
    def _table(cls, value: str) -> str:
        parts = value.split(".")
        if len(parts) != 2 or not all(part.strip() for part in parts):
            raise ValueError(f"{value!r} must be schema.table")
        return value

    @field_validator("columns", "without", mode="before")
    @classmethod
    def _one_or_several(cls, value: Any) -> Any:
        if not isinstance(value, Mapping):
            return value
        return {
            column: [labels] if isinstance(labels, str) else labels
            for column, labels in value.items()
        }

    @field_validator("columns", "without")
    @classmethod
    def _names(cls, value: dict[str, list[str]]) -> dict[str, list[str]]:
        for column, labels in value.items():
            if not labels:
                raise ValueError(f"{column} has no label; take its line out")
            for label in labels:
                label_name(label)
        return value

    @model_validator(mode="after")
    def _says_something(self) -> TableLabels:
        if not self.columns and not self.without:
            raise ValueError("set columns and/or without")
        return self


@dataclass(frozen=True, slots=True)
class Labels:
    """All entries together, by ``(table, column)`` in lower case."""

    given: Mapping[tuple[str, str], frozenset[str]] = field(default_factory=dict)
    stopped: Mapping[tuple[str, str], frozenset[str]] = field(default_factory=dict)

    def __bool__(self) -> bool:
        return bool(self.given)


def parse_labels(project_config: Mapping[str, Any]) -> Labels:
    """The project's labels. Raises ``ValueError`` naming the entry that is wrong."""
    raw = project_config.get(LABELS_KEY)
    if raw is None:
        return Labels()
    if not isinstance(raw, list):
        raise ValueError(
            f"{LABELS_KEY}: must be a list of tables, for example "
            "[{table: sales.customers, columns: {email: personal}}]"
        )
    given: dict[tuple[str, str], frozenset[str]] = {}
    stopped: dict[tuple[str, str], frozenset[str]] = {}
    for index, item in enumerate(raw):
        try:
            entry = TableLabels.model_validate(item)
        except ValidationError as exc:
            table = item.get("table") if isinstance(item, Mapping) else None
            about = f" ({table})" if isinstance(table, str) else ""
            raise ValueError(
                "; ".join(
                    f"{'.'.join(map(str, (LABELS_KEY, index, *error['loc'])))}{about}: "
                    f"{error['msg'].removeprefix('Value error, ')}"
                    for error in exc.errors()
                )
            ) from None
        for found, columns in ((given, entry.columns), (stopped, entry.without)):
            for column, labels in columns.items():
                key = (entry.table.lower(), column.lower())
                found[key] = found.get(key, frozenset()) | frozenset(labels)
    return Labels(given, stopped)


# The labels of some columns of one table: for each, where it comes from. ``None`` is
# what someone wrote about the column itself.
OfTable = dict[str, dict[str, Origin | None]]


@dataclass(frozen=True, slots=True)
class Unsure:
    """A table that is made from labelled columns in a way that phlo cannot follow."""

    table: str
    why: str
    # The labelled columns that it reads, as ``schema.table.column``.
    reads: tuple[str, ...]
    labels: tuple[str, ...]

    @property
    def said(self) -> str:
        """What this means, for someone to read."""
        return (
            f"phlo cannot follow columns into {self.table}: {self.why}. There it goes by "
            "the names of the columns only, so look at that table yourself."
        )


@dataclass(frozen=True, slots=True)
class Followed:
    """Every column that has a label, in the table it was said of and all made from it."""

    tables: Mapping[str, OfTable]
    # Columns that a table can still have from before its model changed or went, with labels.
    earlier: Mapping[str, Mapping[str, frozenset[str]]] = field(default_factory=dict)
    unsure: tuple[Unsure, ...] = ()

    def of(self, table: str, column: str) -> dict[str, Origin | None]:
        """The labels of one column."""
        return self.tables.get(table.lower(), {}).get(column.lower(), {})


# Labels by table and column.
Before = Mapping[str, Mapping[str, frozenset[str]]]


def follow(
    labels: Labels, models: Mapping[str, ModelColumns], before: Before | None = None
) -> Followed:
    """Go from each labelled column to all that are made from it.

    ``before`` has the labels that columns had, which their tables can still have.
    """
    return _Follower(labels, models, before or {}).all()


class _Follower:
    def __init__(self, labels: Labels, models: Mapping[str, ModelColumns], before: Before) -> None:
        self._labels = labels
        self._models = models
        self._before = before
        self._in_use = frozenset(label for given in labels.given.values() for label in given)
        self._found: dict[str, OfTable] = {}
        self._earlier: dict[str, dict[str, frozenset[str]]] = {}
        self._unsure: dict[str, Unsure] = {}

    def all(self) -> Followed:
        said = {table for table, _ in self._labels.given}
        for table in sorted({*said, *self._models, *self._before}):
            self._of(table)
        built = {
            table
            for table in {*self._found, *self._earlier}
            if table not in self._models or self._models[table].built
        }
        return Followed(
            tables={table: self._found[table] for table in sorted(built) if self._found.get(table)},
            earlier={
                table: self._earlier[table] for table in sorted(built) if self._earlier.get(table)
            },
            unsure=tuple(self._unsure[table] for table in sorted(self._unsure)),
        )

    def _of(self, table: str) -> OfTable:
        if table in self._found:
            return self._found[table]
        # A model that reads itself finds what there is so far.
        found: OfTable = {}
        self._found[table] = found
        for (where, column), labels in self._labels.given.items():
            if where == table:
                found[column] = dict.fromkeys(labels)
        model = self._models.get(table)
        if model is not None:
            made_from = (
                self._same_names(model) if model.made is None else self._inherited(model.made)
            )
            for column, label, origin in made_from:
                if label not in self._labels.stopped.get((table, column), ()):
                    found.setdefault(column, {}).setdefault(label, origin)
        self._earlier[table] = self._left_over(table, model)
        return found

    def _inherited(self, made: Made) -> Iterator[tuple[str, str, Origin]]:
        for column, origins in made.columns.items():
            for origin in sorted(origins):
                yield from ((column, *one) for one in self._behind(origin))
        for one in made.through:
            for column, labels in list(self._of(one.table).items()):
                if column not in one.without:
                    for label in labels:
                        yield column, label, Origin(one.table, column)

    def _behind(self, origin: Origin) -> Iterator[tuple[str, Origin]]:
        # A model can still read a column that the one before it does not make anymore.
        for name, labels in self._all_of(origin.table):
            if origin.column in (ALL, name):
                for label in labels:
                    yield label, Origin(origin.table, name)

    def _all_of(self, table: str) -> list[tuple[str, Iterable[str]]]:
        """The labels of each column that the table can have, those left over included."""
        return [*self._of(table).items(), *self._earlier.get(table, {}).items()]

    def _same_names(self, model: ModelColumns) -> Iterator[tuple[str, str, Origin]]:
        """A guess for a model that cannot be followed, which is reported too."""
        behind = [
            (Origin(table, column), labels)
            for table in model.reads
            for column, labels in self._of(table).items()
        ]
        if behind:
            self._unsure[model.table] = Unsure(
                table=model.table,
                why=str(model.why),
                reads=tuple(f"{origin.table}.{origin.column}" for origin, _ in behind),
                labels=tuple(sorted({label for _, labels in behind for label in labels})),
            )
        for origin, labels in behind:
            for label in labels:
                yield origin.column, label, origin

    def _left_over(self, table: str, model: ModelColumns | None) -> dict[str, frozenset[str]]:
        """Labelled columns that the table can have from before, and its model does not make.

        The table keeps them until it is built again, and what is hidden counts at once.
        They are those that had a label, and the old names of labelled columns it is made from.
        """
        behind: list[tuple[str, Iterable[str]]] = [
            (column, labels & self._in_use)
            for column, labels in self._before.get(table, {}).items()
        ]
        for read in _once(model.reads if model is not None else ()):
            behind += self._all_of(read)
        made = model.made.columns if model is not None and model.made is not None else {}
        left: dict[str, frozenset[str]] = {}
        for column, labels in behind:
            stopped = self._labels.stopped.get((table, column), frozenset())
            still = frozenset(labels) - stopped
            if still and column not in made and column not in self._found[table]:
                left[column] = left.get(column, frozenset()) | still
        return left


def _once(names: Iterable[str]) -> Iterable[str]:
    return dict.fromkeys(names)
