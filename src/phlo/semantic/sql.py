"""Semantic SQL: ask the semantic layer with a SELECT over ``semantic.metrics``.

``SELECT status, ordered_at__month, revenue FROM semantic.metrics
WHERE status <> 'cancelled' ORDER BY revenue DESC LIMIT 10`` asks for the
``revenue`` metric grouped by two dimensions. The select list names metrics
and dimensions (``AS`` renames them), ``WHERE`` filters by dimensions before
aggregating, ``HAVING`` filters the result, ``GROUP BY`` is implied, and
``ORDER BY`` / ``LIMIT`` / ``OFFSET`` apply to the result. ``semantic.<model>``
reads the same as ``semantic.metrics``. A clause that would mean anything else
is refused, never left out.

Places that run a person's SQL (the Query page, notebook SQL cells) call
:func:`rewrite_semantic_sql` first, so the semantic layer answers there the
same way it answers the API.
"""

from __future__ import annotations

from dataclasses import replace
from itertools import pairwise

import sqlglot
from sqlglot import exp
from sqlglot.dialects.dialect import Dialect
from sqlglot.errors import ParseError

from phlo.semantic.compiler import CompiledQuery, SemanticCompiler, SemanticQuery
from phlo.semantic.definitions import SemanticLayer
from phlo.semantic.errors import SemanticQueryError
from phlo.semantic.expressions import render

SEMANTIC_SCHEMA = "semantic"
SEMANTIC_TABLE = "metrics"
_CLAUSES = frozenset(
    {"expressions", "distinct", "from_", "where", "group", "having", "order", "limit", "offset"}
)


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

    _refuse_other_clauses(statement, tables[0])
    _plain_names(statement, tables[0].alias)
    query = _projections(statement, layer, table)
    _check_group(statement, query, table)
    where = statement.args.get("where")
    having = statement.args.get("having")
    order = statement.args.get("order")
    # Read from the words: in the tree, it can also be what the engine does by itself.
    words = [token.text.upper() for token in Dialect.get_or_raise(dialect).tokenize(sql)]
    if ("NULLS", "FIRST") in pairwise(words):
        raise SemanticQueryError("NULLS FIRST is not supported; empty values come last")
    order_by: list[str] = []
    for item in order.expressions if order is not None else []:
        target = item.this
        if not isinstance(target, exp.Column):
            raise SemanticQueryError("order by the names of selected metrics and dimensions")
        order_by.append(("-" if item.args.get("desc") else "") + target.name)
    return replace(
        query,
        where=(render(where.this),) if where is not None else (),
        having=(render(having.this),) if having is not None else (),
        order_by=tuple(order_by),
        limit=_whole_number(statement, "limit"),
        offset=_whole_number(statement, "offset") or 0,
    )


def _refuse_other_clauses(statement: exp.Select, table: exp.Table) -> None:
    others = [
        key.strip("_").upper()
        for node, known in ((statement, _CLAUSES), (table, {"this", "db", "alias"}))
        for key, value in node.args.items()
        if value and key not in known
    ]
    if (distinct := statement.args.get("distinct")) is not None and distinct.args.get("on"):
        others.append("DISTINCT ON")
    if others:
        raise SemanticQueryError(
            f"semantic queries cannot use {', '.join(sorted(others))}; they take WHERE, HAVING, "
            "ORDER BY, LIMIT and OFFSET"
        )


def _plain_names(statement: exp.Select, alias: str) -> None:
    """Write names as the definitions do: in lower case, and without the table's own alias."""
    for column in statement.find_all(exp.Column):
        if alias and column.table.lower() == alias.lower():
            column.set("table", None)
        for part in (column.this, column.args.get("table")):
            if isinstance(part, exp.Identifier) and not part.quoted:
                part.set("this", part.name.lower())


def _check_group(statement: exp.Select, query: SemanticQuery, table: str) -> None:
    """GROUP BY is implied. One that is written has to say the same."""
    group = statement.args.get("group")
    if group is None or group.args.get("all"):
        return
    names = {alias: name for name, alias in query.aliases}
    by: set[str] = set()
    for item in group.expressions:
        if isinstance(item, exp.Literal) and item.is_int and 0 < int(item.this) <= len(query.shown):
            by.add(query.shown[int(item.this) - 1])
        else:
            name = _reference(item, table) if isinstance(item, exp.Column) else item.sql()
            by.add(names.get(name, name))
    if by != set(query.dimensions):
        raise SemanticQueryError(
            "GROUP BY is implied: the rows are grouped by the selected dimensions. "
            "Leave it out, or name exactly those"
        )


def _reference(column: exp.Column, table: str) -> str:
    qualified = column.table and column.table != table
    return f"{column.table}__{column.name}" if qualified else column.name


def _whole_number(statement: exp.Select, clause: str) -> int | None:
    node = statement.args.get(clause)
    if node is None:
        return None
    value = node.args.get("count") or node.expression
    options = node.args.get("limit_options")
    if (
        not isinstance(value, exp.Literal)
        or not value.is_int
        or node.args.get("expressions")
        or (options is not None and (options.args.get("percent") or options.args.get("with_ties")))
    ):
        raise SemanticQueryError(f"{clause.upper()} must be a whole number of rows")
    return int(value.this)


def _projections(statement: exp.Select, layer: SemanticLayer, table: str) -> SemanticQuery:
    """Read the select list: metrics, dimensions and output renames."""
    metrics: list[str] = []
    dimensions: list[str] = []
    shown: list[str] = []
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
        name = _reference(node, table)
        (metrics if layer.metric(name) is not None else dimensions).append(name)
        shown.append(name)
        if alias and alias != name:
            aliases.append((name, alias))
    return SemanticQuery(
        metrics=tuple(metrics),
        dimensions=tuple(dimensions),
        aliases=tuple(aliases),
        shown=tuple(shown),
    )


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
