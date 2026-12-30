"""Semantic layer definitions: the ``domains/*/metrics/*.yml`` files of a project.

The files follow the shape of dbt's semantic models and metrics (entities,
dimensions, measures; simple, ratio and derived metrics), so definitions read
the same to anyone who knows dbt, with one difference: a semantic model names
the relation it reads with ``table: schema.table`` instead of ``ref()``, because
phlo projects do not have to use dbt.

Loading only parses and cross-checks the definitions. It never touches an
engine; :mod:`phlo.semantic.compiler` turns a query into SQL.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any, Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator

from phlo.project_layout import METRICS, folders_of
from phlo.semantic.errors import SemanticDefinitionError, SemanticError
from phlo.semantic.expressions import check_expression, column_names
from phlo.yaml_reader import load_yaml

if TYPE_CHECKING:
    from pathlib import Path

NAME_PATTERN = r"^[a-z][a-z0-9_]{0,62}$"
_NAME = re.compile(NAME_PATTERN)
_RELATION = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*(\.[A-Za-z_][A-Za-z0-9_]*){0,2}$")

# What else dbt allows in the file. phlo leaves it to dbt.
_DBT_KEYS = frozenset(
    {
        "version",
        "models",
        "seeds",
        "snapshots",
        "sources",
        "macros",
        "analyses",
        "exposures",
        "groups",
        "saved_queries",
        "unit_tests",
        "data_tests",
        "tests",
        "functions",
        "anchors",
    }
)

TimeGrain = Literal["hour", "day", "week", "month", "quarter", "year"]
TIME_GRAINS: tuple[str, ...] = ("hour", "day", "week", "month", "quarter", "year")
Aggregation = Literal["sum", "count", "count_distinct", "avg", "min", "max", "sum_boolean"]


class _Definition(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class Entity(_Definition):
    """A key of a semantic model. A foreign entity joins to the model whose
    primary entity has the same name."""

    name: str = Field(pattern=NAME_PATTERN)
    type: Literal["primary", "unique", "foreign"]
    expr: str | None = None
    description: str | None = None

    @property
    def sql(self) -> str:
        return self.expr or self.name


class Dimension(_Definition):
    """A column (or SQL expression) to group and filter by."""

    name: str = Field(pattern=NAME_PATTERN)
    type: Literal["categorical", "time"] = "categorical"
    expr: str | None = None
    label: str | None = None
    description: str | None = None
    time_granularity: TimeGrain | None = None

    @model_validator(mode="before")
    @classmethod
    def _flatten_type_params(cls, data: Any) -> Any:
        if isinstance(data, Mapping) and isinstance(data.get("type_params"), Mapping):
            data = dict(data)
            params = data.pop("type_params")
            if "time_granularity" in params:
                data.setdefault("time_granularity", params["time_granularity"])
        return data

    @model_validator(mode="after")
    def _grain_only_for_time(self) -> Dimension:
        if self.time_granularity is not None and self.type != "time":
            raise ValueError(f"dimension {self.name!r}: only time dimensions have a granularity")
        return self

    @property
    def sql(self) -> str:
        return self.expr or self.name


class Measure(_Definition):
    """An aggregation over a column (or SQL expression) of one semantic model."""

    name: str = Field(pattern=NAME_PATTERN)
    agg: Aggregation
    expr: str | None = None
    label: str | None = None
    description: str | None = None

    @property
    def sql(self) -> str:
        if self.expr:
            return self.expr
        return "1" if self.agg == "count" else self.name


class SemanticModel(_Definition):
    """One relation in the lakehouse and what can be measured and grouped on it."""

    name: str = Field(pattern=NAME_PATTERN)
    table: str = Field(pattern=_RELATION.pattern)
    description: str | None = None
    label: str | None = None
    entities: tuple[Entity, ...] = ()
    dimensions: tuple[Dimension, ...] = ()
    measures: tuple[Measure, ...] = ()

    @model_validator(mode="before")
    @classmethod
    def _explain_ref(cls, data: Any) -> Any:
        if isinstance(data, Mapping) and "model" in data and "table" not in data:
            raise ValueError(
                "name the relation with table: schema.table (phlo semantic models do not "
                "read dbt ref() expressions)"
            )
        if isinstance(data, Mapping) and "defaults" in data:
            # dbt's agg_time_dimension default; phlo groups by time explicitly.
            data = {key: value for key, value in data.items() if key != "defaults"}
        return data

    @model_validator(mode="after")
    def _unique_names(self) -> SemanticModel:
        _unique(self.name, "entity", [entity.name for entity in self.entities])
        _unique(self.name, "dimension", [dimension.name for dimension in self.dimensions])
        _unique(self.name, "measure", [measure.name for measure in self.measures])
        if sum(entity.type == "primary" for entity in self.entities) > 1:
            raise ValueError(f"semantic model {self.name!r} has more than one primary entity")
        return self

    @property
    def primary_entity(self) -> Entity | None:
        return next((entity for entity in self.entities if entity.type == "primary"), None)

    def dimension(self, name: str) -> Dimension | None:
        return next((item for item in self.dimensions if item.name == name), None)


class MetricInput(_Definition):
    """A metric used inside a ratio or derived metric, optionally filtered."""

    name: str = Field(pattern=NAME_PATTERN)
    filter: str | None = None
    alias: str | None = Field(default=None, pattern=NAME_PATTERN)

    @model_validator(mode="before")
    @classmethod
    def _from_name(cls, data: Any) -> Any:
        return {"name": data} if isinstance(data, str) else data


class Metric(_Definition):
    """A named business number: one measure (simple), a ratio of two metrics,
    or an expression over other metrics (derived)."""

    name: str = Field(pattern=NAME_PATTERN)
    type: Literal["simple", "ratio", "derived"]
    label: str | None = None
    description: str | None = None
    filter: str | None = None
    measure: MetricInput | None = None
    numerator: MetricInput | None = None
    denominator: MetricInput | None = None
    expr: str | None = None
    metrics: tuple[MetricInput, ...] = ()

    @model_validator(mode="before")
    @classmethod
    def _flatten_type_params(cls, data: Any) -> Any:
        if not isinstance(data, Mapping):
            return data
        data = dict(data)
        params = data.pop("type_params", None)
        if isinstance(params, Mapping):
            for key, value in params.items():
                data.setdefault(key, value)
        if isinstance(data.get("filter"), list):
            data["filter"] = " AND ".join(f"({item})" for item in data["filter"])
        if data.get("type") in {"cumulative", "conversion"}:
            raise ValueError(
                f"metric {data.get('name')!r}: {data['type']} metrics are not supported; "
                "use simple, ratio or derived"
            )
        return data

    @model_validator(mode="after")
    def _type_fields(self) -> Metric:
        needed = {
            "simple": ("measure",),
            "ratio": ("numerator", "denominator"),
            "derived": ("expr",),
        }[self.type]
        missing = [name for name in needed if getattr(self, name) is None]
        if missing:
            raise ValueError(f"{self.type} metric {self.name!r} needs {', '.join(missing)}")
        known = {*needed, "metrics"} if self.type == "derived" else {*needed}
        unread = [
            name
            for name in ("measure", "numerator", "denominator", "expr", "metrics")
            if getattr(self, name) and name not in known
        ]
        if unread:
            raise ValueError(f"{self.type} metric {self.name!r} cannot have {', '.join(unread)}")
        return self


class _SemanticFile(_Definition):
    semantic_models: tuple[SemanticModel, ...] = ()
    metrics: tuple[Metric, ...] = ()


@dataclass(frozen=True)
class SemanticLayer:
    """Every semantic model and metric of a project, cross-checked."""

    models: tuple[SemanticModel, ...]
    metrics: tuple[Metric, ...]
    sources: tuple[str, ...] = field(default=())
    # The file that each one is in, by its name.
    model_sources: Mapping[str, str] = field(default_factory=dict)
    metric_sources: Mapping[str, str] = field(default_factory=dict)

    def __post_init__(self) -> None:
        _unique("project", "semantic model", [model.name for model in self.models])
        _unique("project", "metric", [metric.name for metric in self.metrics])
        _unique(
            "project",
            "measure",
            [measure.name for model in self.models for measure in model.measures],
        )
        primaries = [
            entity.name for model in self.models if (entity := model.primary_entity) is not None
        ]
        _unique("project", "primary entity", primaries)
        dimension_names = {
            name
            for model in self.models
            for name in (
                *(dimension.name for dimension in model.dimensions),
                *(entity.name for entity in model.entities),
            )
        }
        for metric in self.metrics:
            if metric.name in dimension_names:
                raise SemanticDefinitionError(
                    f"metric {metric.name!r} has the same name as a dimension or entity; "
                    "queries could not tell them apart"
                )
            for reference in metric_references(metric):
                if metric.type == "simple":
                    if self.measure(reference) is None:
                        raise SemanticDefinitionError(
                            f"metric {metric.name!r} names unknown measure {reference!r}"
                        )
                elif self.metric(reference) is None:
                    raise SemanticDefinitionError(
                        f"metric {metric.name!r} names unknown metric {reference!r}"
                    )
        for metric in self.metrics:
            self._check_cycle(metric.name, ())
        self._check_expressions()

    def _check_expressions(self) -> None:
        for model in self.models:
            for part in (*model.entities, *model.dimensions, *model.measures):
                check_expression(part.sql, what=f"{model.name}.{part.name}")
        for metric in self.metrics:
            if metric.type != "derived":
                continue
            assert metric.expr is not None
            check_expression(metric.expr, what=f"metric {metric.name!r}")
            _unique(
                f"metric {metric.name!r}",
                "input",
                [item.alias or item.name for item in metric.metrics],
            )

    def _check_cycle(self, name: str, path: tuple[str, ...]) -> None:
        if name in path:
            raise SemanticDefinitionError(
                f"metrics refer to each other in a cycle: {' -> '.join((*path, name))}"
            )
        metric = self.metric(name)
        if metric is None or metric.type == "simple":
            return
        for reference in metric_references(metric):
            self._check_cycle(reference, (*path, name))

    def model(self, name: str) -> SemanticModel | None:
        return next((model for model in self.models if model.name == name), None)

    def metric(self, name: str) -> Metric | None:
        return next((metric for metric in self.metrics if metric.name == name), None)

    def measure(self, name: str) -> tuple[SemanticModel, Measure] | None:
        for model in self.models:
            for measure in model.measures:
                if measure.name == name:
                    return model, measure
        return None

    def model_for_entity(self, entity: str) -> SemanticModel | None:
        return next(
            (
                model
                for model in self.models
                if model.primary_entity is not None and model.primary_entity.name == entity
            ),
            None,
        )

    def to_dict(self) -> dict[str, Any]:
        """A JSON-ready description of the layer for catalogues and APIs."""
        return {
            "models": [model.model_dump(exclude_none=True) for model in self.models],
            "metrics": [metric.model_dump(exclude_none=True) for metric in self.metrics],
        }


def metric_references(metric: Metric) -> list[str]:
    """The measure that a simple metric adds up, or the metrics that another one is made of."""
    if metric.type == "simple":
        assert metric.measure is not None
        return [metric.measure.name]
    if metric.type == "ratio":
        assert metric.numerator is not None and metric.denominator is not None
        return [metric.numerator.name, metric.denominator.name]
    assert metric.expr is not None
    aliases = {item.alias or item.name: item.name for item in metric.metrics}
    used = [aliases.get(name, name) for name in column_names(metric.expr)]
    return list(dict.fromkeys([*used, *aliases.values()]))


def _unique(owner: str, kind: str, names: Iterable[str]) -> None:
    seen: set[str] = set()
    for name in names:
        if name in seen:
            raise SemanticDefinitionError(f"{owner}: {kind} {name!r} is defined more than once")
        seen.add(name)


def metric_files(project_root: Path) -> list[Path]:
    """Every file with metrics, in each domain's ``metrics/``."""
    return [
        path
        for folder in folders_of(project_root, METRICS)
        for path in sorted(folder.rglob("*"))
        if path.suffix in {".yml", ".yaml"} and path.is_file()
    ]


def load_semantic_layer(project_root: Path) -> SemanticLayer | None:
    """Load the metrics of every domain under ``project_root``; ``None`` when the project has none.

    Raises: SemanticDefinitionError naming the file when a definition is invalid.
    """
    files = metric_files(project_root)
    if not files:
        return None
    models: list[SemanticModel] = []
    metrics: list[Metric] = []
    model_sources: dict[str, str] = {}
    metric_sources: dict[str, str] = {}
    for path in files:
        relative = path.relative_to(project_root).as_posix()
        try:
            raw = load_yaml(path.read_text(encoding="utf-8")) or {}
        except yaml.YAMLError as exc:
            raise SemanticDefinitionError(f"{relative}: not valid YAML: {exc}") from exc
        if not isinstance(raw, Mapping):
            raise SemanticDefinitionError(f"{relative}: expected a mapping at the top level")
        content = {key: raw[key] for key in ("semantic_models", "metrics") if key in raw}
        if unknown := [str(key) for key in raw if key not in content and key not in _DBT_KEYS]:
            raise SemanticDefinitionError(
                f"{relative}: unknown key {', '.join(unknown)}; "
                "phlo reads semantic_models and metrics"
            )
        try:
            parsed = _SemanticFile.model_validate(content)
        except ValidationError as exc:
            raise SemanticDefinitionError(f"{relative}: {_first_error(exc)}") from exc
        models.extend(parsed.semantic_models)
        metrics.extend(parsed.metrics)
        model_sources |= {model.name: relative for model in parsed.semantic_models}
        metric_sources |= {metric.name: relative for metric in parsed.metrics}
    try:
        return SemanticLayer(
            models=tuple(models),
            metrics=tuple(metrics),
            sources=tuple(path.relative_to(project_root).as_posix() for path in files),
            model_sources=model_sources,
            metric_sources=metric_sources,
        )
    except SemanticError as exc:
        raise SemanticDefinitionError(f"{METRICS}: {exc}") from exc


def _first_error(exc: ValidationError) -> str:
    error = exc.errors()[0]
    location = ".".join(str(part) for part in error["loc"])
    message = str(error["msg"]).removeprefix("Value error, ")
    return f"{location}: {message}" if location else message


_CACHE: dict[Path, tuple[tuple[tuple[str, int, int], ...], SemanticLayer | None]] = {}


def _signature(root: Path) -> tuple[tuple[str, int, int], ...]:
    entries = []
    for path in metric_files(root):
        stat = path.stat()
        entries.append((str(path), stat.st_mtime_ns, stat.st_size))
    return tuple(entries)


def project_semantic_layer(project_root: Path) -> SemanticLayer | None:
    """The project's layer, reloaded only when one of its files changes.

    Raises: SemanticDefinitionError when a definition is invalid.
    """
    root = project_root.resolve()
    signature = _signature(root)
    cached = _CACHE.get(root)
    if cached is not None and cached[0] == signature:
        return cached[1]
    layer = load_semantic_layer(root) if signature else None
    _CACHE[root] = (signature, layer)
    return layer
