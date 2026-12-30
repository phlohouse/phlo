"""SQL fragments in semantic definitions and queries, parsed with sqlglot.

Definition fragments (a dimension's ``expr``) are project code, written in
portable SQL and transpiled to each engine's dialect. Query filters come from
whoever asks, so they are held to a small grammar: comparisons, boolean logic,
literals, casts and date arithmetic over dimension names. Anything else
(functions, subqueries, table references) is refused before SQL is built.
"""

from __future__ import annotations

import re
from typing import TYPE_CHECKING

import sqlglot
from sqlglot import exp
from sqlglot.errors import ParseError, SqlglotError

from phlo.semantic.errors import SemanticQueryError

if TYPE_CHECKING:
    from collections.abc import Callable

_FILTER_NODES: tuple[type[exp.Expr], ...] = (
    exp.Column,
    exp.Identifier,
    exp.Literal,
    exp.Boolean,
    exp.Null,
    exp.And,
    exp.Or,
    exp.Not,
    exp.Paren,
    exp.EQ,
    exp.NEQ,
    exp.GT,
    exp.GTE,
    exp.LT,
    exp.LTE,
    exp.In,
    exp.Between,
    exp.Is,
    exp.Like,
    exp.ILike,
    exp.Neg,
    exp.Add,
    exp.Sub,
    exp.Mul,
    exp.Div,
    exp.Cast,
    exp.DataType,
    exp.Interval,
    exp.Var,
    exp.Tuple,
    exp.CurrentDate,
    exp.CurrentTimestamp,
)
_WRITTEN_TIME = re.compile(r"(\d{4}-\d\d-\d\d)(?:[ T](\d\d:\d\d:\d\d))?")
_DBT_DIMENSION = re.compile(r"\{\{\s*Dimension\(\s*['\"]([a-z0-9_]+)['\"]\s*\)\s*\}\}")
_DBT_TIME_DIMENSION = re.compile(
    r"\{\{\s*TimeDimension\(\s*['\"]([a-z0-9_]+)['\"]\s*(?:,\s*['\"]([a-z]+)['\"]\s*)?\)\s*\}\}"
)
_DBT_ENTITY = re.compile(r"\{\{\s*Entity\(\s*['\"]([a-z0-9_]+)['\"]\s*\)\s*\}\}")


def parse(sql: str, *, what: str, dialect: str | None = None) -> exp.Expr:
    """Parse one SQL expression or raise ``SemanticQueryError`` naming ``what``."""
    try:
        tree = sqlglot.parse_one(sql, read=dialect)
    except (ParseError, SqlglotError) as exc:
        raise SemanticQueryError(f"{what} is not valid SQL: {sql!r}") from exc
    if tree is None:
        raise SemanticQueryError(f"{what} is empty")
    return tree


def column_names(sql: str) -> list[str]:
    """Unqualified column names in a fragment, in order of first use."""
    names: list[str] = []
    for column in parse(sql, what="expression").find_all(exp.Column):
        if column.name not in names:
            names.append(column.name)
    return names


def check_expression(sql: str, *, what: str) -> None:
    """Refuse a definition that is no plain expression over the columns of one row."""
    try:
        found = sqlglot.parse_one(f"SELECT (\n{sql}\n)").expressions
    except SqlglotError as exc:
        raise SemanticQueryError(f"{what} is not valid SQL: {sql!r}") from exc
    if (
        len(found) != 1
        or not isinstance(found[0], exp.Paren)
        or isinstance(found[0].this, (exp.Alias, exp.Star))
    ):
        raise SemanticQueryError(f"{what} is not an expression: {sql!r}")
    if found[0].find(exp.AggFunc, exp.Window, exp.Query) is not None:
        raise SemanticQueryError(
            f"{what} has an aggregate, a window function or a subquery in it: {sql!r}. "
            "Say how to add rows up with the agg of a measure"
        )


def undbt(sql: str) -> str:
    """Rewrite dbt's ``{{ Dimension('a__b') }}`` filter syntax to plain names."""
    sql = _DBT_TIME_DIMENSION.sub(
        lambda match: match.group(1) + (f"__{match.group(2)}" if match.group(2) else ""), sql
    )
    sql = _DBT_DIMENSION.sub(lambda match: match.group(1), sql)
    return _DBT_ENTITY.sub(lambda match: match.group(1), sql)


def qualify(sql: str, alias: str) -> exp.Expr:
    """Parse a definition fragment and point its bare columns at ``alias``."""
    tree = parse(sql, what="definition expression")

    def point(node: exp.Expr) -> exp.Expr:
        if isinstance(node, exp.Column) and not node.table:
            return exp.column(node.this.copy(), table=exp.to_identifier(alias, quoted=True))
        return node

    return tree.transform(point)


def restricted_filter(
    sql: str,
    resolve: Callable[[str], exp.Expr],
    *,
    what: str = "filter",
    dialect: str | None = None,
) -> exp.Expr:
    """Parse a filter, check it against the filter grammar and swap each column
    for ``resolve(name)``. ``table.column`` is read as ``table__column``."""
    tree = parse(undbt(sql), what=what, dialect=dialect)
    for node in tree.walk():
        if not isinstance(node, _FILTER_NODES):
            raise SemanticQueryError(
                f"{what} {sql!r} uses {type(node).__name__.lower()}; filters may only compare "
                "dimensions with values (=, <>, <, >, IN, BETWEEN, LIKE, IS NULL, AND, OR, NOT)"
            )
        if isinstance(node, exp.Column) and node.args.get("catalog") is not None:
            raise SemanticQueryError(f"{what} {sql!r} names a column with too many parts")

    def swap(node: exp.Expr) -> exp.Expr:
        if isinstance(node, exp.Column):
            name = f"{node.table}__{node.name}" if node.table else node.name
            return exp.Paren(this=resolve(name))
        return node

    swapped = tree.transform(swap)
    for node in list(swapped.find_all(exp.Binary, exp.Between, exp.In)):
        if _is_time(node.this) or _is_time(node.args.get("expression")):
            for value in list(node.iter_expressions()):
                if isinstance(value, exp.Literal) and (moment := _moment(value)) is not None:
                    value.replace(moment)
    return swapped


def _is_time(node: exp.Expr | None) -> bool:
    """Whether this is a time cut to an hour, a day or longer."""
    node = node.unnest() if node is not None else None
    return isinstance(node, exp.TimestampTrunc) or (
        isinstance(node, exp.Cast) and node.is_type("timestamp")
    )


def _moment(value: exp.Literal) -> exp.Expr | None:
    """A date written as text, as the time that it is. Some engines do not compare the two."""
    found = _WRITTEN_TIME.fullmatch(value.this) if value.is_string else None
    if found is None:
        return None
    return exp.cast(exp.Literal.string(f"{found[1]} {found[2] or '00:00:00'}"), "timestamp")


def render(tree: exp.Expr) -> str:
    """Render in sqlglot's portable dialect, the form compiled queries are built in."""
    return tree.sql()
