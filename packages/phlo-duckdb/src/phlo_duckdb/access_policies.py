"""DuckDB enforcement of the engine-agnostic ``access_policies`` (column masks, row filters).

DuckDB runs in-process and has no users, so it goes by who phlo says reads
(:mod:`phlo.security.reader`). It enforces the policies where phlo serves the
lakehouse to people: the read-only path behind notebook SQL cells and asset previews,
and the engine's ``preview`` behind Observatory's table pages. Where nobody is
known there, every policy applies, whomever it is for. Pipelines, quality checks
and ``phlo duckdb query`` keep reading the raw tables, as Trino's pipeline
identities do.

A query is rewritten before it runs: every reference to a protected table,
directly or through a lakehouse view, becomes a subquery that applies the row
filter to the raw rows and shows each masked column's expression instead.
Names resolve the way DuckDB resolves them, so ``customers``,
``sales.customers`` and ``lake.sales.customers`` are all caught; a name this
module cannot place in the lakehouse is refused rather than read unmasked.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any, Protocol

import sqlglot
from phlo.capabilities.read_only_query import ReadOnlyQueryInvalid, unreadable_sql
from phlo.security.access_policy import (
    KEY,
    AccessPolicies,
    TableAccessPolicy,
    policy_for_table,
)
from phlo.security.policies_now import project_policies
from phlo.security.reader import current_reader
from phlo.sql_changes import is_cte, refuse_table_functions, target_table
from sqlglot import exp
from sqlglot.errors import SqlglotError

if TYPE_CHECKING:
    from phlo.capabilities.sql_write import SqlChange

DIALECT = "duckdb"
_MAX_VIEW_DEPTH = 16
# Catalogue schemas DuckDB resolves outside the lakehouse; they describe, not hold, data.
_SYSTEM_SCHEMAS = frozenset({"information_schema", "pg_catalog"})


class AccessPolicyViolation(ValueError):
    """The query cannot be run with the configured policies applied."""


def _check_expression(text: str, what: str) -> None:
    try:
        parsed = sqlglot.parse(f"SELECT {text}", read=DIALECT)
    except SqlglotError as exc:
        first = str(exc).splitlines()[0]
        raise ValueError(f"{what} {text!r} is not valid DuckDB SQL: {first}") from None
    select = parsed[0] if len(parsed) == 1 else None
    if (
        not isinstance(select, exp.Select)
        or len(select.expressions) != 1
        or any(select.args.get(key) for key in ("from_", "from", "where", "group", "limit"))
    ):
        raise ValueError(f"{what} {text!r} must be a single SQL expression")


def check_duckdb_sql(policies: AccessPolicies) -> None:
    """Check each mask and filter parses as one DuckDB SQL expression.

    Table allow-lists are refused: DuckDB has no users, so it cannot limit one
    person to some tables, and reading past an allow-list would fail open.
    """
    if policies.allow_lists:
        raise ValueError(
            f"{KEY}: DuckDB has no users, so it cannot enforce per-user table "
            "allow-lists; use an engine with sign-in such as Trino"
        )
    for index, entry in enumerate(policies.tables):
        for column, expression in entry.column_masks.items():
            try:
                _check_expression(expression, f"the mask for {column}")
            except ValueError as exc:
                raise ValueError(f"{KEY}.{index}.column_masks.{column}: {exc}") from None
        if entry.row_filter is not None:
            try:
                _check_expression(entry.row_filter, "row_filter")
            except ValueError as exc:
                raise ValueError(f"{KEY}.{index}.row_filter: {exc}") from None


class DuckDBAccessPolicyEnforcer:
    """The ``access_policy_enforcer`` capability for DuckDB."""

    def validate(self, policies: AccessPolicies) -> None:
        check_duckdb_sql(policies)


def configured_policies() -> AccessPolicies | None:
    """What is hidden from whoever reads now; invalid policies raise, so reads fail closed."""
    policies = project_policies()
    if policies is None:
        return None
    check_duckdb_sql(policies)
    return policies.for_reader(current_reader())


def _quote(identifier: str) -> str:
    return '"' + identifier.replace('"', '""') + '"'


class _Cursor(Protocol):
    def fetchall(self) -> list[Any]: ...


class _Connection(Protocol):
    def execute(self, query: str, parameters: Any = ...) -> _Cursor: ...


@dataclass
class LakeLayout:
    """What a connection can see, read once per query, to resolve names like DuckDB."""

    catalog: str
    current_schema: str
    schemas: frozenset[str]
    views: dict[tuple[str, str], str]
    relations: frozenset[tuple[str, str]]
    _conn: _Connection | None = None
    _columns: dict[tuple[str, str], list[str]] = field(default_factory=dict)

    @classmethod
    def read(cls, conn: _Connection, catalog: str) -> LakeLayout:
        current_schema = conn.execute("SELECT current_schema()").fetchall()[0][0]
        schemas = frozenset(
            row[0]
            for row in conn.execute(
                "SELECT schema_name FROM duckdb_schemas() WHERE database_name = ?", [catalog]
            ).fetchall()
        )
        views = {
            (row[0], row[1]): row[2]
            for row in conn.execute(
                "SELECT schema_name, view_name, sql FROM duckdb_views() "
                "WHERE database_name = ? AND NOT internal",
                [catalog],
            ).fetchall()
        }
        tables = {
            (row[0], row[1])
            for row in conn.execute(
                "SELECT schema_name, table_name FROM duckdb_tables() WHERE database_name = ?",
                [catalog],
            ).fetchall()
        }
        return cls(
            catalog=catalog,
            current_schema=str(current_schema),
            schemas=schemas,
            views=views,
            relations=frozenset(tables | set(views)),
            _conn=conn,
        )

    def columns(self, schema: str, table: str) -> list[str]:
        key = (schema, table)
        if key not in self._columns:
            if self._conn is None:
                raise AccessPolicyViolation(f"The columns of {schema}.{table} are unknown.")
            # DESCRIBE binds the relation, so a lazily listed catalog (an
            # attached Iceberg REST catalog shows one placeholder column in
            # duckdb_columns()) reports its real columns.
            target = ".".join(_quote(part) for part in (self.catalog, schema, table))
            self._columns[key] = [
                str(row[0]) for row in self._conn.execute(f"DESCRIBE {target}").fetchall()
            ]
        return self._columns[key]


def _find(layout: LakeLayout, schema: str, name: str) -> tuple[str, str] | None:
    for candidate in layout.relations:
        if candidate[0].lower() == schema.lower() and candidate[1].lower() == name.lower():
            return candidate
    return None


def _resolve(table: exp.Table, layout: LakeLayout, default_schema: str) -> tuple[str, str] | None:
    """Return the lakehouse (schema, name) ``table`` reads, ``None`` when it is not in the lakehouse."""
    catalog, schema, name = table.catalog, table.db, table.name
    if catalog:
        if catalog.lower() != layout.catalog.lower():
            raise AccessPolicyViolation(
                f"Query references catalogue {catalog!r}, outside the lakehouse."
            )
        return _find(layout, schema, name)
    if schema:
        lowered = schema.lower()
        if lowered == layout.catalog.lower():
            return _find(layout, "main", name)
        if lowered in {item.lower() for item in layout.schemas}:
            return _find(layout, schema, name)
        if lowered in _SYSTEM_SCHEMAS:
            return None
        # Anything else is another database: duckdb_databases() does not list
        # them all (DuckLake's catalogue, __ducklake_metadata_<alias>, is hidden).
        raise AccessPolicyViolation(
            f"Query references {schema!r}, which is not a schema of the lakehouse."
        )
    for candidate_schema in (default_schema, layout.current_schema):
        found = _find(layout, candidate_schema, name)
        if found is not None:
            return found
    return None


# What can follow a table's name in a query. It works on what is shown of the
# table, not on the raw rows: PIVOT could give a hidden column another name.
_AFTER_THE_NAME = ("pivots", "laterals", "joins", "sample")


def _put_instead(table: exp.Table, query: exp.Query) -> exp.Subquery:
    """Put ``query`` where ``table`` stands, with its alias and all that followed its name.

    What followed is moved and not copied, since a join can hold other protected tables.
    """
    shown = exp.Subquery(
        this=query,
        alias=table.args.get("alias")
        or exp.TableAlias(this=exp.to_identifier(table.name, quoted=True)),
    )
    for part in _AFTER_THE_NAME:
        if value := table.args.get(part):
            table.set(part, None)
            shown.set(part, value)
    return shown


def _masked_query(
    table: exp.Table,
    entry: TableAccessPolicy,
    resolved: tuple[str, str],
    layout: LakeLayout,
) -> exp.Query:
    raw = exp.Table(
        this=exp.to_identifier(resolved[1], quoted=True),
        db=exp.to_identifier(resolved[0], quoted=True),
        catalog=exp.to_identifier(layout.catalog, quoted=True),
    )
    if version := table.args.get("when"):
        raw.set("when", version.copy())
    masks = {column.lower(): text for column, text in entry.column_masks.items()}
    projections: list[exp.Expr] = []
    for column in layout.columns(*resolved):
        mask = masks.get(column.lower())
        if mask is None:
            projections.append(exp.column(column, quoted=True))
        else:
            projections.append(
                exp.alias_(sqlglot.parse_one(mask, read=DIALECT), column, quoted=True)
            )
    if not projections:
        raise AccessPolicyViolation(f"{resolved[0]}.{resolved[1]} has no readable columns.")
    select = exp.select(*projections).from_(raw)
    if entry.row_filter is not None:
        select = select.where(sqlglot.parse_one(entry.row_filter, read=DIALECT))
    return select


def _view_query(sql: str, schema: str, name: str) -> exp.Query:
    try:
        statement = sqlglot.parse_one(sql, read=DIALECT)
    except SqlglotError as exc:
        raise AccessPolicyViolation(f"The view {schema}.{name} could not be read.") from exc
    query = statement.expression if isinstance(statement, exp.Create) else None
    if not isinstance(query, exp.Query):
        raise AccessPolicyViolation(f"The view {schema}.{name} could not be read.")
    columns = statement.this.expressions if isinstance(statement.this, exp.Schema) else []
    if columns:
        raise AccessPolicyViolation(
            f"The view {schema}.{name} renames its columns, so its masks cannot be applied."
        )
    return query


def _call_columns_by_table(statement: exp.Expr, table: exp.Table, schema: str) -> None:
    """Write ``sales.customers.id`` as ``customers.id``, since a subquery has no schema."""
    if table.args.get("alias") is not None:
        return
    for column in statement.find_all(exp.Column):
        if (
            column.table.lower() == table.name.lower()
            and column.args.get("db") is not None
            and column.db.lower() == schema.lower()
        ):
            column.set("db", None)
            column.set("catalog", None)


def _refuse_older(table: exp.Table, why: str) -> None:
    """Refuse an older version of ``table``, for which no rule can be found.

    The rules go by the names that tables have now, and a view has only its text of today.
    """
    if table.args.get("when") is not None:
        raise AccessPolicyViolation(
            f"An older version of {table.name!r} cannot be read while some columns or rows are "
            f"hidden, because it {why}."
        )


def _rewrite(
    statement: exp.Expr,
    policies: AccessPolicies | None,
    layout: LakeLayout,
    default_schema: str,
    depth: int,
    target: exp.Table | None = None,
) -> tuple[exp.Expr, bool]:
    """Rewrite ``statement`` in place; return it and whether a policy applied.

    ``target`` is the table that a change writes to, which is not read through a policy.
    """
    if depth > _MAX_VIEW_DEPTH:
        raise AccessPolicyViolation("Views nest too deeply to apply access policies.")
    protected_names = {entry.table_name.lower() for entry in policies.tables} if policies else set()
    applied = False
    replacements: list[tuple[exp.Table, str, exp.Query]] = []
    if policies is not None:
        try:
            refuse_table_functions(statement)
        except ReadOnlyQueryInvalid as exc:
            raise AccessPolicyViolation(
                "Table functions cannot be read with access policies."
            ) from exc
    for table in list(statement.find_all(exp.Table)):
        if table is target:
            continue
        if not isinstance(table.this, exp.Identifier):
            continue  # only without policies, and the connection itself has file access off
        if is_cte(table):
            if table.name.lower() in protected_names:
                raise AccessPolicyViolation(
                    f"The query names a CTE {table.name!r} like a protected table; rename it."
                )
            continue
        resolved = _resolve(table, layout, default_schema)
        if resolved is None:
            if policies is not None:
                _refuse_older(table, "was dropped or renamed since")
            continue
        entry = policy_for_table(policies, *resolved, catalog=layout.catalog)
        if entry is not None:
            replacements.append((table, resolved[0], _masked_query(table, entry, resolved, layout)))
            continue
        view_sql = layout.views.get(resolved)
        if view_sql is None or policies is None:
            continue
        body, touched = _rewrite(
            _view_query(view_sql, *resolved), policies, layout, resolved[0], depth + 1
        )
        if touched:
            _refuse_older(table, "is a view of a table with hidden columns or rows")
            assert isinstance(body, exp.Query)
            replacements.append((table, resolved[0], body))
    for table, schema, query in replacements:
        applied = True
        _call_columns_by_table(statement, table, schema)
        # SUMMARIZE and DESCRIBE take a query as it is, without a name.
        bare = isinstance(table.parent, exp.Summarize | exp.Describe)
        table.replace(query if bare else _put_instead(table, query))
    return statement, applied


def apply_access_policies(sql: str, policies: AccessPolicies | None, layout: LakeLayout) -> str:
    """Return ``sql`` with every protected table read through its masks and filter.

    Without policies the SQL is returned unchanged, but every table name must
    still resolve inside the lakehouse: a two-part name such as
    ``__ducklake_metadata_lake.ducklake_inlined_data_1`` would otherwise read
    another attached database, such as the DuckLake catalogue itself.
    """
    try:
        statements = [s for s in sqlglot.parse(sql, read=DIALECT) if s is not None]
    except SqlglotError as exc:
        raise AccessPolicyViolation(unreadable_sql(exc)) from exc
    if len(statements) != 1:
        raise AccessPolicyViolation("Only one query can be read with access policies.")
    statement, applied = _rewrite(statements[0], policies, layout, layout.current_schema, 0)
    return statement.sql(dialect=DIALECT) if applied else sql


def apply_to_change(change: SqlChange, policies: AccessPolicies | None, layout: LakeLayout) -> str:
    """Return the SQL of ``change``, reading protected tables through their masks and filter.

    A copy of a protected table so holds only what its reader may see. A table
    with hidden columns or rows cannot be changed at all: whoever changes it
    would act on data that they cannot see.
    """
    if change.of_schema:
        return change.sql
    statement = sqlglot.parse_one(change.sql, read=DIALECT)
    target = target_table(statement)
    found = _resolve(target, layout, layout.current_schema)
    if found is not None and policy_for_table(policies, *found, catalog=layout.catalog):
        raise AccessPolicyViolation(
            f"Some columns or rows of {found[0]}.{found[1]} are hidden from you, so you cannot "
            "change it."
        )
    # A view keeps the SQL that was asked: its readers get the policies when they read it.
    applies = None if change.kind == "create_view" else policies
    changed, applied = _rewrite(statement, applies, layout, layout.current_schema, 0, target=target)
    return changed.sql(dialect=DIALECT) if applied else change.sql
