"""Semantic SQL: ask the semantic layer with a SELECT over ``semantic.metrics``.

``SELECT status, ordered_at__month, revenue FROM semantic.metrics
WHERE status <> 'cancelled' ORDER BY revenue DESC LIMIT 10`` asks for the
``revenue`` metric grouped by two dimensions. The select list names metrics
and dimensions (``AS`` renames them), ``WHERE`` filters by dimensions before
aggregating, ``HAVING`` filters the result, ``GROUP BY`` is implied, and
``ORDER BY`` / ``LIMIT`` apply to the result. ``semantic.<model>`` reads the
same as ``semantic.metrics``.

Places that run a person's SQL (the Query page, notebook SQL cells) call
:func:`rewrite_semantic_sql` first, so the semantic layer answers there the
same way it answers the API.
"""

from __future__ import annotations

import sqlglot
from sqlglot import exp
from sqlglot.errors import ParseError

from phlo.semantic.compiler import CompiledQuery, SemanticCompiler, SemanticQuery
from phlo.semantic.definitions import SemanticLayer
from phlo.semantic.errors import SemanticQueryError
from phlo.semantic.expressions import render

SEMANTIC_SCHEMA = "semantic"
SEMANTIC_TABLE = "metrics"


def _semantic_tables(tree: exp.Expr) -> list[exp.Table]:
    return [
        table
        for table in tree.find_all(exp.Table)
        if table.db.lower() == SEMANTIC_SCHEMA and not table.catalog
    ]


def parse_semantic_sql(
    sql: str, layer: SemanticLayer, *, dialect: str | None = None
) -> SemanticQuery | None:
    """Read a semantic SELECT; ``None`` when the SQL does not read ``semantic.*``."""
    try:
        statements = [item for item in sqlglot.parse(sql, read=dialect) if item is not None]
    except ParseError:
        return None
    if len(statements) != 1:
        return None
    statement = statements[0]
    tables = _semantic_tables(statement)
    if not tables:
        return None
    source = statement.args.get("from_") or statement.args.get("from")
    if (
        not isinstance(statement, exp.Select)
        or len(tables) != 1
        or source is None
        or source.this is not tables[0]
        or statement.args.get("joins")
        or statement.args.get("with_") is not None
    ):
        raise SemanticQueryError(
            "semantic queries read one table: SELECT … FROM semantic.metrics, "
            "with no joins, subqueries or WITH"
        )
    table = tables[0].name.lower()
    if table != SEMANTIC_TABLE and layer.model(table) is None:
        raise SemanticQueryError(
            f"unknown semantic table {table!r}; read semantic.{SEMANTIC_TABLE}"
        )

    metrics, dimensions, aliases = _projections(statement, layer, table)
    where = statement.args.get("where")
    having = statement.args.get("having")
    order = statement.args.get("order")
    order_by: list[str] = []
    for item in order.expressions if order is not None else []:
        target = item.this
        if not isinstance(target, exp.Column):
            raise SemanticQueryError("order by the names of selected metrics and dimensions")
        order_by.append(("-" if item.args.get("desc") else "") + target.name)
    limit = statement.args.get("limit")
    count = None
    if limit is not None:
        value = limit.expression
        if not isinstance(value, exp.Literal) or not value.is_int:
            raise SemanticQueryError("LIMIT must be a whole number")
        count = int(value.this)
    return SemanticQuery(
        metrics=tuple(metrics),
        dimensions=tuple(dimensions),
        where=(render(where.this),) if where is not None else (),
        having=(render(having.this),) if having is not None else (),
        order_by=tuple(order_by),
        limit=count,
        aliases=tuple(aliases),
    )


def _projections(
    statement: exp.Select, layer: SemanticLayer, table: str
) -> tuple[list[str], list[str], list[tuple[str, str]]]:
    """Split the select list into metrics, dimensions and output renames."""
    metrics: list[str] = []
    dimensions: list[str] = []
    aliases: list[tuple[str, str]] = []
    for projection in statement.expressions:
        alias = None
        node = projection
        if isinstance(node, exp.Alias):
            alias = node.alias
            node = node.this
        if isinstance(node, exp.Star):
            raise SemanticQueryError(
                "name the metrics and dimensions to select; SELECT * is not supported"
            )
        if not isinstance(node, exp.Column):
            raise SemanticQueryError(
                "select metric and dimension names only; put calculations in a derived metric"
            )
        name = f"{node.table}__{node.name}" if node.table else node.name
        if node.table == table:
            name = node.name
        (metrics if layer.metric(name) is not None else dimensions).append(name)
        if alias and alias != name:
            aliases.append((name, alias))
    return metrics, dimensions, aliases


def rewrite_semantic_sql(
    sql: str, layer: SemanticLayer | None, *, dialect: str | None
) -> CompiledQuery | None:
    """Compile a semantic SELECT to ``dialect``; ``None`` for any other SQL.

    With no semantic layer in the project the SQL is left alone, so a real
    schema named ``semantic`` still reads as usual.
    """
    if layer is None:
        return None
    query = parse_semantic_sql(sql, layer, dialect=dialect)
    if query is None:
        return None
    return SemanticCompiler(layer).compile(query, dialect)
