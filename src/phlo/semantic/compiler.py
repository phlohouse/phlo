"""Compile a semantic query (metrics by dimensions) to one engine's SQL.

The compiler knows no engine. It builds the query in sqlglot's portable SQL
and transpiles it to the ``dialect`` the caller names, which is the
``sql_dialect`` the selected query engine declares. Each semantic model that
supplies a requested metric is aggregated on its own, joining only
many-to-one (foreign entity to primary entity) so rows never fan out; when
metrics come from several models, their aggregates are joined on the
requested dimensions.
"""

from __future__ import annotations

import re
from collections import deque
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Literal

import sqlglot
from sqlglot import exp
from sqlglot.errors import SqlglotError

from phlo.semantic.definitions import (
    TIME_GRAINS,
    Dimension,
    Entity,
    Measure,
    Metric,
    MetricInput,
    SemanticLayer,
    SemanticModel,
)
from phlo.semantic.errors import SemanticDefinitionError, SemanticQueryError
from phlo.semantic.expressions import (
    parse,
    qualify,
    render,
    restricted_filter,
)

if TYPE_CHECKING:
    from collections.abc import Collection, Iterable, Sequence

MAX_ITEMS = 50
_COUNTS = frozenset({"count", "count_distinct", "sum_boolean"})
_OUTPUT_NAME = re.compile(r"^[a-z][a-z0-9_]{0,127}$")


@dataclass(frozen=True)
class SemanticQuery:
    """Metrics grouped by dimensions.

    ``dimensions`` take ``name``, ``model__name`` (``model`` may also be the
    model's primary entity) and, for time dimensions, a trailing grain such as
    ``ordered_at__month``. ``where`` filters rows by dimensions before
    aggregating; ``having`` filters the result by output column names.
    ``order_by`` items are output names, ``-name`` or ``name desc`` for
    descending. ``aliases`` renames output columns. ``shown`` lists the metrics
    and dimensions in the order of the result's columns: by default the
    dimensions come first.
    """

    metrics: tuple[str, ...] = ()
    dimensions: tuple[str, ...] = ()
    where: tuple[str, ...] = ()
    having: tuple[str, ...] = ()
    order_by: tuple[str, ...] = ()
    limit: int | None = None
    aliases: tuple[tuple[str, str], ...] = ()
    offset: int = 0
    shown: tuple[str, ...] = ()

    def output_name(self, item: str) -> str:
        return dict(self.aliases).get(item, item)


@dataclass(frozen=True)
class OutputColumn:
    """One column of a compiled query's result."""

    name: str
    kind: Literal["dimension", "metric"]
    reference: str
    label: str | None = None
    description: str | None = None


@dataclass(frozen=True)
class CompiledQuery:
    """SQL for one engine, and what its columns are."""

    sql: str
    dialect: str | None
    columns: tuple[OutputColumn, ...]
    models: tuple[str, ...]
    # Time dimensions cut to a day or longer, as (model, dimension).
    calendar_times: tuple[tuple[str, str], ...] = ()
    # Models joined by their primary key.
    joined: tuple[str, ...] = ()


@dataclass(frozen=True)
class ResolvedDimension:
    """A dimension reference resolved to the model and definition it names."""

    reference: str
    model: SemanticModel
    name: str
    sql: str
    is_time: bool
    grain: str | None
    definition: Dimension | Entity


@dataclass
class _Leaf:
    alias: str
    model: SemanticModel
    measure: Measure
    filters: tuple[str, ...]


def _is_a_number_but_zero(node: exp.Expr) -> bool:
    return isinstance(node, exp.Literal) and not node.is_string and float(node.this) != 0


@dataclass
class _Plan:
    leaves: dict[tuple[str, str, tuple[str, ...]], _Leaf] = field(default_factory=dict)

    def leaf(self, model: SemanticModel, measure: Measure, filters: tuple[str, ...]) -> _Leaf:
        key = (model.name, measure.name, tuple(sorted(set(filters))))
        if key not in self.leaves:
            self.leaves[key] = _Leaf(f"leaf_{len(self.leaves)}", model, measure, key[2])
        return self.leaves[key]


def _quote(name: str) -> str:
    return exp.to_identifier(name, quoted=True).sql()


def resolve_dimension(layer: SemanticLayer, reference: str) -> ResolvedDimension:
    """Resolve ``name``, ``model__name`` or ``…__grain`` to one dimension.

    A bare name must be unique across the layer; otherwise qualify it with
    the model (or its primary entity) name.
    """
    parts = reference.split("__")
    if not 1 <= len(parts) <= 3 or not all(parts):
        raise SemanticQueryError(f"dimension {reference!r} is not a dimension reference")
    attempts: list[tuple[list[str], str | None]] = []
    if len(parts) > 1 and parts[-1] in TIME_GRAINS:
        attempts.append((parts[:-1], parts[-1]))
    if len(parts) <= 2:
        attempts.append((parts, None))
    for names, grain in attempts:
        found = _find_dimension(layer, names)
        if found is None:
            continue
        model, definition = found
        is_time = isinstance(definition, Dimension) and definition.type == "time"
        if grain is not None and not is_time:
            continue
        if grain is None and isinstance(definition, Dimension):
            grain = definition.time_granularity
        return ResolvedDimension(
            reference=reference,
            model=model,
            name=definition.name,
            sql=definition.sql,
            is_time=is_time,
            grain=grain,
            definition=definition,
        )
    raise SemanticQueryError(
        f"unknown dimension {reference!r}; known dimensions: "
        + ", ".join(available_dimensions(layer))
    )


def _find_dimension(
    layer: SemanticLayer, names: list[str]
) -> tuple[SemanticModel, Dimension | Entity] | None:
    if len(names) == 2:
        qualifier, name = names
        model = layer.model(qualifier) or layer.model_for_entity(qualifier)
        if model is None:
            return None
        return _model_dimension(model, name)
    (name,) = names
    owner = layer.model_for_entity(name)
    if owner is not None and owner.primary_entity is not None:
        return owner, owner.primary_entity
    matches = [
        (model, found) for model in layer.models if (found := model.dimension(name)) is not None
    ]
    if len(matches) > 1:
        options = ", ".join(f"{model.name}__{name}" for model, _ in matches)
        raise SemanticQueryError(f"dimension {name!r} is ambiguous; use one of {options}")
    return matches[0] if matches else None


def _model_dimension(
    model: SemanticModel, name: str
) -> tuple[SemanticModel, Dimension | Entity] | None:
    dimension = model.dimension(name)
    if dimension is not None:
        return model, dimension
    entity = next((item for item in model.entities if item.name == name), None)
    if entity is not None and entity.type != "foreign":
        return model, entity
    return None


def available_dimensions(layer: SemanticLayer) -> list[str]:
    """Every dimension reference that resolves, qualified where a bare name is ambiguous."""
    # A bare name is a primary entity before it is a dimension.
    counts: dict[str, int] = {}
    for model in layer.models:
        if model.primary_entity is not None:
            counts[model.primary_entity.name] = counts.get(model.primary_entity.name, 0) + 1
        for dimension in model.dimensions:
            counts[dimension.name] = counts.get(dimension.name, 0) + 1
    names: list[str] = []
    for model in layer.models:
        if model.primary_entity is not None:
            names.append(model.primary_entity.name)
        for dimension in model.dimensions:
            if counts[dimension.name] == 1:
                names.append(dimension.name)
            else:
                names.append(f"{model.name}__{dimension.name}")
    return names


def join_path(
    layer: SemanticLayer, base: SemanticModel, target: SemanticModel
) -> list[tuple[SemanticModel, Entity, SemanticModel]] | None:
    """The many-to-one joins from ``base`` to ``target``, or None when unreachable."""
    if base.name == target.name:
        return []
    queue: deque[tuple[SemanticModel, list[tuple[SemanticModel, Entity, SemanticModel]]]] = deque(
        [(base, [])]
    )
    seen = {base.name}
    while queue:
        model, path = queue.popleft()
        for entity in model.entities:
            if entity.type != "foreign":
                continue
            other = layer.model_for_entity(entity.name)
            if other is None or other.name in seen:
                continue
            step = [*path, (model, entity, other)]
            if other.name == target.name:
                return step
            seen.add(other.name)
            queue.append((other, step))
    return None


class SemanticCompiler:
    """Compile :class:`SemanticQuery` objects against one :class:`SemanticLayer`.

    ``zoned`` are the time dimensions, as (model, dimension), whose values have a time zone.
    Their days, weeks and longer are those of ``timezone``; an hour is the same everywhere.
    """

    def __init__(
        self,
        layer: SemanticLayer,
        *,
        timezone: str = "UTC",
        zoned: Collection[tuple[str, str]] = (),
    ) -> None:
        self.layer = layer
        self._timezone = timezone
        self._zoned = zoned
        self._calendar_times: dict[tuple[str, str], None] = {}
        self._joined: dict[str, None] = {}

    def compile(self, query: SemanticQuery, dialect: str | None = None) -> CompiledQuery:
        layer = self.layer
        self._calendar_times, self._joined = {}, {}
        dimensions = self._check(query)

        plan = _Plan()
        metric_sql = {
            metric.name: self._metric_sql(plan, metric, ())
            for metric in (layer.metric(name) for name in query.metrics)
            if metric is not None
        }
        bases: list[SemanticModel] = []
        for leaf in plan.leaves.values():
            if all(model.name != leaf.model.name for model in bases):
                bases.append(leaf.model)
        if not bases:
            bases = [self._dimension_base(dimensions)]

        ctes = []
        for base in bases:
            ctes.append(self._aggregate(base, dimensions, plan, query.where))
        dim_columns = [f"d_{index}" for index in range(len(dimensions))]
        source, keys = _combine(bases, dim_columns, ctes)
        if len(bases) > 1:
            metric_sql = {
                name: _with_zero_counts(sql, plan.leaves.values())
                for name, sql in metric_sql.items()
            }
        value_sql = {
            dimension.reference: keys[column]
            for column, dimension in zip(dim_columns, dimensions, strict=True)
        } | metric_sql
        shown = query.shown or (*query.dimensions, *query.metrics)
        selected = [f"{value_sql[item]} AS {_quote(query.output_name(item))}" for item in shown]
        ctes.append(f"{_quote('semantic_query')} AS (SELECT {', '.join(selected)} FROM {source})")

        output_names = [query.output_name(item) for item in shown]
        outer = f"WITH {', '.join(ctes)} SELECT * FROM {_quote('semantic_query')}"
        having = [self._having(item, output_names) for item in query.having]
        if having:
            outer += " WHERE " + " AND ".join(having)
        order = self._order(query, output_names, dimensions)
        if order:
            outer += " ORDER BY " + ", ".join(order)
        if query.limit is not None:
            outer += f" LIMIT {int(query.limit)}"
        if query.offset:
            outer += f" OFFSET {int(query.offset)}"
        try:
            sql = sqlglot.transpile(outer, write=dialect)[0]
        except SqlglotError as exc:
            raise SemanticQueryError(f"the query cannot be written for {dialect}: {exc}") from exc

        columns = {
            dimension.reference: OutputColumn(
                name=query.output_name(dimension.reference),
                kind="dimension",
                reference=dimension.reference,
                label=getattr(dimension.definition, "label", None),
                description=dimension.definition.description,
            )
            for dimension in dimensions
        }
        for name in query.metrics:
            metric = layer.metric(name)
            assert metric is not None
            columns[name] = OutputColumn(
                name=query.output_name(name),
                kind="metric",
                reference=name,
                label=metric.label,
                description=metric.description,
            )
        return CompiledQuery(
            sql=sql,
            dialect=dialect,
            columns=tuple(columns[item] for item in shown),
            models=tuple(base.name for base in bases),
            calendar_times=tuple(self._calendar_times),
            joined=tuple(self._joined),
        )

    def _check(self, query: SemanticQuery) -> list[ResolvedDimension]:
        """Refuse malformed queries; return the resolved dimensions."""
        layer = self.layer
        if not query.metrics and not query.dimensions:
            raise SemanticQueryError("ask for at least one metric or dimension")
        if len(query.metrics) + len(query.dimensions) > MAX_ITEMS:
            raise SemanticQueryError(f"a query may ask for at most {MAX_ITEMS} items")
        if query.limit is not None and query.limit < 0:
            raise SemanticQueryError("limit must not be negative")
        if query.offset < 0:
            raise SemanticQueryError("offset must not be negative")
        for name in query.metrics:
            if layer.metric(name) is None:
                raise SemanticQueryError(
                    f"unknown metric {name!r}; known metrics: "
                    + ", ".join(metric.name for metric in layer.metrics)
                )
        dimensions = [resolve_dimension(layer, reference) for reference in query.dimensions]
        outputs = [query.output_name(item) for item in (*query.dimensions, *query.metrics)]
        for name in outputs:
            if not _OUTPUT_NAME.match(name):
                raise SemanticQueryError(f"output column name {name!r} is not a plain name")
        if len(set(outputs)) != len(outputs):
            raise SemanticQueryError("every requested metric and dimension must be distinct")
        return dimensions

    # -- metrics -------------------------------------------------------------

    def _metric_sql(self, plan: _Plan, metric: Metric, filters: tuple[str, ...]) -> str:
        if metric.filter:
            filters = (*filters, metric.filter)
        if metric.type == "simple":
            assert metric.measure is not None
            found = self.layer.measure(metric.measure.name)
            assert found is not None
            model, measure = found
            extra = (metric.measure.filter,) if metric.measure.filter else ()
            leaf = plan.leaf(model, measure, (*filters, *extra))
            return f"{_quote(f'm_{model.name}')}.{_quote(leaf.alias)}"
        if metric.type == "ratio":
            assert metric.numerator is not None and metric.denominator is not None
            numerator = self._input_sql(plan, metric.numerator, filters)
            denominator = self._input_sql(plan, metric.denominator, filters)
            return f"CAST({numerator} AS DOUBLE) / NULLIF({denominator}, 0)"
        assert metric.expr is not None
        inputs = {item.alias or item.name: item for item in metric.metrics}
        tree = parse(metric.expr, what=f"metric {metric.name!r} expr")

        def swap(node: exp.Expr) -> exp.Expr:
            if isinstance(node, exp.Column):
                item = inputs.get(node.name) or MetricInput(name=node.name)
                return parse(f"({self._input_sql(plan, item, filters)})", what="metric")
            if isinstance(node, exp.Div) and not _is_a_number_but_zero(node.expression):
                # As in a ratio, a division by zero has no result on any engine.
                node.set("expression", exp.func("NULLIF", node.expression, exp.Literal.number(0)))
            return node

        return render(tree.transform(swap))

    def _input_sql(self, plan: _Plan, item: MetricInput, filters: tuple[str, ...]) -> str:
        metric = self.layer.metric(item.name)
        if metric is None:
            raise SemanticQueryError(f"unknown metric {item.name!r}")
        extra = (item.filter,) if item.filter else ()
        return self._metric_sql(plan, metric, (*filters, *extra))

    # -- per-model aggregation ----------------------------------------------

    def _dimension_base(self, dimensions: list[ResolvedDimension]) -> SemanticModel:
        for candidate in dimensions:
            if all(
                join_path(self.layer, candidate.model, other.model) is not None
                for other in dimensions
            ):
                return candidate.model
        raise SemanticQueryError(
            "these dimensions do not share a semantic model to read them from; "
            "join their models with entities"
        )

    def _dimension_sql(
        self, base: SemanticModel, dimension: ResolvedDimension, joins: dict[str, list]
    ) -> exp.Expr:
        path = join_path(self.layer, base, dimension.model)
        if path is None:
            raise SemanticQueryError(
                f"dimension {dimension.reference!r} cannot be reached from semantic model "
                f"{base.name!r}: no foreign entity leads to {dimension.model.name!r}"
            )
        if path and dimension.definition is dimension.model.primary_entity:
            # The foreign key says it already, also where the other table lacks that row.
            left, entity, _ = path.pop()
            tree = qualify(entity.sql, left.name)
        else:
            tree = qualify(dimension.sql, dimension.model.name)
        for step in path:
            joins.setdefault(step[2].name, list(step))
        if dimension.grain is not None:
            place = (dimension.model.name, dimension.name)
            zoned = dimension.grain != "hour" and place in self._zoned
            if dimension.grain != "hour":
                self._calendar_times[place] = None
            if zoned:
                zone = exp.Literal.string(self._timezone)
                tree = exp.AtTimeZone(this=exp.paren(tree), zone=zone)
            tree = exp.TimestampTrunc(this=tree, unit=exp.var(dimension.grain.upper()))
            if zoned:
                # The start of a day there, without its zone, reads the same on every engine.
                tree = exp.cast(exp.cast(tree, "date"), "timestamp")
        return tree

    def _aggregate(
        self,
        base: SemanticModel,
        dimensions: list[ResolvedDimension],
        plan: _Plan,
        where: tuple[str, ...],
    ) -> str:
        joins: dict[str, list] = {}

        def resolve(name: str) -> exp.Expr:
            return self._dimension_sql(base, resolve_dimension(self.layer, name), joins)

        selected = [
            f"{render(self._dimension_sql(base, dimension, joins))} AS {_quote(f'd_{index}')}"
            for index, dimension in enumerate(dimensions)
        ]
        for leaf in plan.leaves.values():
            if leaf.model.name != base.name:
                continue
            conditions = [render(restricted_filter(item, resolve)) for item in leaf.filters]
            selected.append(f"{_aggregation(leaf, base, conditions)} AS {_quote(leaf.alias)}")
        predicates = [render(restricted_filter(item, resolve, what="where")) for item in where]

        sql = f"SELECT {', '.join(selected)} FROM {_relation(base)}"
        for name, (left, entity, right) in joins.items():
            self._joined[name] = None
            primary = right.primary_entity
            assert primary is not None
            sql += (
                f" LEFT JOIN {_relation(right)} ON "
                f"{render(qualify(entity.sql, left.name))} = {render(qualify(primary.sql, name))}"
            )
        if predicates:
            sql += " WHERE " + " AND ".join(f"({item})" for item in predicates)
        if dimensions:
            sql += " GROUP BY " + ", ".join(str(index + 1) for index in range(len(dimensions)))
        return f"{_quote(f'm_{base.name}')} AS ({sql})"

    # -- result ---------------------------------------------------------------

    def _having(self, sql: str, outputs: list[str]) -> str:
        def resolve(name: str) -> exp.Expr:
            if name not in outputs:
                raise SemanticQueryError(
                    f"having can only filter on the query's own columns: {', '.join(outputs)}"
                )
            return exp.column(exp.to_identifier(name, quoted=True))

        return render(restricted_filter(sql, resolve, what="having"))

    def _order(
        self, query: SemanticQuery, outputs: list[str], dimensions: list[ResolvedDimension]
    ) -> list[str]:
        # NULLS LAST everywhere, so every engine orders the same way.
        if not query.order_by:
            return [
                f"{_quote(query.output_name(dimension.reference))} NULLS LAST"
                for dimension in dimensions
            ]
        order: list[str] = []
        for item in query.order_by:
            text = item.strip()
            descending = text.startswith("-") or text.lower().endswith(" desc")
            name = text.removeprefix("-").removesuffix(" desc").removesuffix(" DESC")
            name = name.removesuffix(" asc").removesuffix(" ASC").strip()
            if name not in outputs:
                raise SemanticQueryError(
                    f"order by {name!r}: order by one of the query's columns: {', '.join(outputs)}"
                )
            order.append(_quote(name) + (" DESC" if descending else "") + " NULLS LAST")
        return order


def time_types_sql(layer: SemanticLayer, model: str, names: Sequence[str]) -> str:
    """No rows, with a column for each of these time dimensions of a model, for their types."""
    found = layer.model(model)
    assert found is not None
    columns = []
    for index, name in enumerate(names):
        dimension = found.dimension(name)
        assert dimension is not None
        columns.append(f"{render(qualify(dimension.sql, model))} AS {_quote(f't_{index}')}")
    return f"SELECT {', '.join(columns)} FROM {_relation(found)} LIMIT 0"


def duplicate_key_sql(layer: SemanticLayer, model: str) -> str:
    """One value that several rows of a model have as their primary key."""
    found = layer.model(model)
    assert found is not None and found.primary_entity is not None
    key = render(qualify(found.primary_entity.sql, model))
    return (
        f"SELECT {key} AS {_quote('duplicate')} FROM {_relation(found)} "
        f"WHERE {key} IS NOT NULL GROUP BY 1 HAVING COUNT(*) > 1 LIMIT 1"
    )


def check_metrics(layer: SemanticLayer) -> None:
    """Raise ``SemanticDefinitionError`` for a metric that cannot be asked for.

    Loading does not see that, such as a filter on a dimension that is not there.
    """
    compiler = SemanticCompiler(layer)
    for metric in layer.metrics:
        try:
            compiler.compile(SemanticQuery(metrics=(metric.name,)))
        except SemanticQueryError as exc:
            raise SemanticDefinitionError(f"metric {metric.name!r}: {exc}") from exc


@dataclass(frozen=True)
class DatasetColumn:
    """A column of a semantic model's flattened dataset."""

    name: str
    is_time: bool = False
    groupable: bool = True
    label: str | None = None
    description: str | None = None


@dataclass(frozen=True)
class DatasetMetric:
    """A metric written as an aggregate over a dataset's own columns."""

    name: str
    expression: str
    label: str | None = None
    description: str | None = None


@dataclass(frozen=True)
class SemanticDataset:
    """One semantic model flattened for a BI tool: a SELECT that exposes every
    reachable dimension and each measure's input, and the metrics that can be
    computed from that model alone."""

    model: SemanticModel
    sql: str
    dialect: str | None
    columns: tuple[DatasetColumn, ...]
    metrics: tuple[DatasetMetric, ...]
    skipped: tuple[tuple[str, str], ...]
    main_time_column: str | None = None


def measure_column(measure: Measure) -> str:
    """The dataset column that carries a measure's input value."""
    return f"_measure_{measure.name}"


def build_dataset(
    layer: SemanticLayer, model: SemanticModel, dialect: str | None = None
) -> SemanticDataset:
    """Flatten ``model`` for a BI tool whose SQL dialect is ``dialect``.

    Metrics whose measures live in other models, or whose filters need a
    dimension this model cannot reach, are listed in ``skipped`` with the reason.
    """
    compiler = SemanticCompiler(layer)
    joins: dict[str, list] = {}
    reachable: dict[str, ResolvedDimension] = {}
    for reference in available_dimensions(layer):
        dimension = resolve_dimension(layer, reference)
        if join_path(layer, model, dimension.model) is not None:
            reachable[reference] = dimension
    selected: list[str] = []
    columns: list[DatasetColumn] = []
    main_time = None
    for reference, dimension in reachable.items():
        raw = ResolvedDimension(
            reference=reference,
            model=dimension.model,
            name=dimension.name,
            sql=dimension.sql,
            is_time=dimension.is_time,
            grain=None,
            definition=dimension.definition,
        )
        tree = compiler._dimension_sql(model, raw, joins)
        selected.append(f"{render(tree)} AS {_quote(reference)}")
        columns.append(
            DatasetColumn(
                name=reference,
                is_time=dimension.is_time,
                label=getattr(dimension.definition, "label", None),
                description=dimension.definition.description,
            )
        )
        if dimension.is_time and main_time is None and dimension.model.name == model.name:
            main_time = reference
    for measure in model.measures:
        selected.append(
            f"{render(qualify(measure.sql, model.name))} AS {_quote(measure_column(measure))}"
        )
        columns.append(
            DatasetColumn(
                name=measure_column(measure),
                groupable=False,
                description=f"Input of measure {measure.name}",
            )
        )
    sql = f"SELECT {', '.join(selected)} FROM {_relation(model)}"
    for name, (left, entity, right) in joins.items():
        primary = right.primary_entity
        assert primary is not None
        sql += (
            f" LEFT JOIN {_relation(right)} ON "
            f"{render(qualify(entity.sql, left.name))} = {render(qualify(primary.sql, name))}"
        )

    def column_for(name: str) -> exp.Expr:
        dimension = resolve_dimension(layer, name)
        reference = next(
            (
                key
                for key, item in reachable.items()
                if item.model.name == dimension.model.name and item.name == dimension.name
            ),
            None,
        )
        if reference is None:
            raise SemanticQueryError(
                f"its filter needs dimension {name!r}, which {model.name!r} cannot reach"
            )
        tree: exp.Expr = exp.column(exp.to_identifier(reference, quoted=True))
        if dimension.grain is not None:
            tree = exp.TimestampTrunc(this=tree, unit=exp.var(dimension.grain.upper()))
        return tree

    metrics: list[DatasetMetric] = []
    skipped: list[tuple[str, str]] = []
    for metric in layer.metrics:
        plan = _Plan()
        expression = compiler._metric_sql(plan, metric, ())
        foreign = sorted({leaf.model.name for leaf in plan.leaves.values()} - {model.name})
        if foreign:
            if any(leaf.model.name == model.name for leaf in plan.leaves.values()):
                skipped.append((metric.name, f"it also needs measures of {', '.join(foreign)}"))
            continue
        try:
            for leaf in plan.leaves.values():
                conditions = [render(restricted_filter(item, column_for)) for item in leaf.filters]
                value = _quote(measure_column(leaf.measure))
                aggregate = _aggregate_sql(leaf.measure.agg, value, conditions)
                expression = expression.replace(
                    f"{_quote(f'm_{model.name}')}.{_quote(leaf.alias)}", f"({aggregate})"
                )
        except SemanticQueryError as exc:
            skipped.append((metric.name, str(exc)))
            continue
        metrics.append(
            DatasetMetric(
                name=metric.name,
                expression=sqlglot.transpile(expression, write=dialect)[0],
                label=metric.label,
                description=metric.description,
            )
        )
    return SemanticDataset(
        model=model,
        sql=sqlglot.transpile(sql, write=dialect)[0],
        dialect=dialect,
        columns=tuple(columns),
        metrics=tuple(metrics),
        skipped=tuple(skipped),
        main_time_column=main_time,
    )


def _combine(
    bases: list[SemanticModel], dim_columns: list[str], ctes: list[str]
) -> tuple[str, dict[str, str]]:
    """FROM clause over the per-model aggregates, and where each dimension is read.

    Several models are joined on a union of their dimension keys, so a value
    present in only one of them is still reported.
    """
    if len(bases) == 1:
        source = _quote(f"m_{bases[0].name}")
        keys = {name: f"{source}.{_quote(name)}" for name in dim_columns}
    elif dim_columns:
        union = " UNION ".join(
            f"SELECT {', '.join(_quote(name) for name in dim_columns)} "
            f"FROM {_quote(f'm_{base.name}')}"
            for base in bases
        )
        ctes.append(f"{_quote('keys')} AS ({union})")
        source = _quote("keys") + "".join(
            f" LEFT JOIN {_quote(f'm_{base.name}')} ON "
            + " AND ".join(
                f"{_quote('keys')}.{_quote(name)} IS NOT DISTINCT FROM "
                f"{_quote(f'm_{base.name}')}.{_quote(name)}"
                for name in dim_columns
            )
            for base in bases
        )
        keys = {name: f"{_quote('keys')}.{_quote(name)}" for name in dim_columns}
    else:
        source = " CROSS JOIN ".join(_quote(f"m_{base.name}") for base in bases)
        keys = {}
    return source, keys


def _with_zero_counts(sql: str, leaves: Iterable[_Leaf]) -> str:
    """``sql`` with 0 for a count of a model that has no rows for a value of the dimensions."""
    for leaf in leaves:
        if leaf.measure.agg in _COUNTS:
            column = f"{_quote(f'm_{leaf.model.name}')}.{_quote(leaf.alias)}"
            sql = sql.replace(column, f"COALESCE({column}, 0)")
    return sql


def _relation(model: SemanticModel) -> str:
    return ".".join(_quote(part) for part in model.table.split(".")) + " AS " + _quote(model.name)


def _aggregation(leaf: _Leaf, model: SemanticModel, conditions: list[str]) -> str:
    return _aggregate_sql(
        leaf.measure.agg, render(qualify(leaf.measure.sql, model.name)), conditions
    )


def _aggregate_sql(agg: str, value: str, conditions: list[str]) -> str:
    condition = " AND ".join(f"({item})" for item in conditions)
    if agg == "sum_boolean":
        test = f"({value})" + (f" AND {condition}" if condition else "")
        return f"SUM(CASE WHEN {test} THEN 1 ELSE 0 END)"
    if condition:
        value = f"CASE WHEN {condition} THEN {value} END"
    if agg == "count_distinct":
        return f"COUNT(DISTINCT {value})"
    return f"{agg.upper()}({value})"
