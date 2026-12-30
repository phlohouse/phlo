"""Run a report's SQL on the project's query engine, under somebody's access rules.

An engine with a read-only path (the one behind the Query page) runs it there,
and applies ``access_policies`` for whoever reads. An orchestrator often has only
the engine itself, which reads as phlo and hides nothing. There the SQL is
checked and rewritten first, so that every restricted table in it is what that
person may see of it.
"""

from __future__ import annotations

import asyncio
import re
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from typing import TYPE_CHECKING, Any

import sqlglot
from sqlglot import exp
from sqlglot.errors import SqlglotError

from phlo.capabilities.interfaces import TabularQueryEngine
from phlo.capabilities.read_only_query import (
    ReadOnlyQueryBudget,
    ReadOnlyQueryEngine,
    ReadOnlyQueryInvalid,
    ReadOnlyQueryLimitExceeded,
    ReadOnlyQueryUnavailable,
    unreadable_sql,
)
from phlo.capabilities.report_renderers import QueryAnswer
from phlo.security.access_policy import AccessPolicies, policy_for_table
from phlo.security.policies_now import policies_for_reader
from phlo.security.reader import current_reader
from phlo.sql_changes import is_cte, table_name, table_sources, tables_read
from phlo.sql_literals import with_exact_decimals
from phlo.sql_text import strip_sql_literals_and_comments

if TYPE_CHECKING:
    from pathlib import Path

#: What a page can hold. A report that needs more should aggregate in its SQL.
MAX_ROWS = 100_000
_BUDGET = ReadOnlyQueryBudget(
    rows=MAX_ROWS,
    response_bytes=64 * 1024 * 1024,
    page_bytes=64 * 1024 * 1024,
    seconds=300,
    admission_wait=30,
)
_PARAMETER = re.compile(r"\$([A-Za-z_][A-Za-z0-9_]*)")
_WRITES = (exp.DDL, exp.DML, exp.Command, exp.Into, exp.Pragma)

#: Refuses tables that a person may not read, by their names.
AllowTables = Callable[[Iterable[str]], None]


def with_values(
    sql: str, parameters: Mapping[str, Any], dialect: str
) -> tuple[str, frozenset[str]]:
    """``sql`` with each ``$name`` written as that parameter's value, and the names it had.

    A ``$name`` in a string, a quoted name or a comment is left as it is.
    """
    used: set[str] = set()
    parts: list[str] = []
    done = 0
    for match in _PARAMETER.finditer(strip_sql_literals_and_comments(sql)):
        name = match[1]
        # orders$snapshots is a table, and not the parameter $snapshots.
        if match.start() and (sql[match.start() - 1].isalnum() or sql[match.start() - 1] in "_$"):
            continue
        if name not in parameters:
            raise ReadOnlyQueryInvalid(f"The SQL uses ${name}, which is not one of the parameters.")
        used.add(name)
        parts += [sql[done : match.start()], _literal(parameters[name], dialect)]
        done = match.end()
    return "".join([*parts, sql[done:]]), frozenset(used)


def _literal(value: Any, dialect: str) -> str:
    if isinstance(value, (list, tuple)):
        return ", ".join(_literal(item, dialect) for item in value) or "NULL"
    if isinstance(value, datetime):
        kind = "TIMESTAMPTZ" if value.tzinfo else "TIMESTAMP"
        literal: exp.Expr = exp.cast(exp.Literal.string(value.isoformat(sep=" ")), kind)
    elif isinstance(value, date):
        literal = exp.cast(exp.Literal.string(value.isoformat()), "DATE")
    elif value is None or isinstance(value, (bool, int, float, Decimal, str)):
        literal = exp.convert(value)
    else:
        raise ReadOnlyQueryInvalid(f"A parameter cannot be a {type(value).__name__}.")
    return literal.sql(dialect=dialect)


@dataclass
class ReportQueries:
    """Runs one report's queries for one reader, and remembers what they read.

    ``scope`` is what the read-only path calls the environment's tables; without
    a ``reader_path`` it is empty and ``engine`` runs SQL that was rewritten here.
    A server gives its own ``loop``, because engines there share a limit on queries
    that belongs to it. ``run`` is then called from another thread.
    """

    name: str
    dialect: str
    root: Path
    allow: AllowTables
    engine: TabularQueryEngine | None = None
    reader_path: ReadOnlyQueryEngine | None = None
    scope: str = ""
    loop: asyncio.AbstractEventLoop | None = None
    tables: set[str] = field(default_factory=set)

    def run(self, name: str, sql: str, parameters: Mapping[str, Any]) -> QueryAnswer:
        """The rows of one query. Raises ValueError with what to change in it."""
        del name
        try:
            work = self._run(sql, parameters)
            if self.loop is not None:
                return asyncio.run_coroutine_threadsafe(work, self.loop).result()
            return asyncio.run(work)
        except (ReadOnlyQueryUnavailable, ReadOnlyQueryLimitExceeded) as exc:
            raise ValueError(str(exc)) from exc

    async def _run(self, sql: str, parameters: Mapping[str, Any]) -> QueryAnswer:
        bound, used = with_values(sql, parameters, self.dialect)
        if self.reader_path is not None:
            bound = await self._with_metrics(self.reader_path, bound)
            statement = self.reader_path.validate(bound, self.scope)
            self._require(statement)
            result = await self.reader_path.run(
                statement, scope=self.scope, limit=MAX_ROWS, budget=_BUDGET
            )
            columns = [column["name"] for column in result["columns"]]
            types = [str(column["type"]) for column in result["columns"]]
            rows = [[row[name] for name in columns] for row in result["rows"]]
            more = bool(result["has_more"])
        else:
            assert self.engine is not None
            statement = one_query(await self._with_metrics(_Direct(self), bound), self.dialect)
            self._require(statement)
            answer = await asyncio.to_thread(self.engine.query, self._for_reader(statement))
            columns, types = list(answer.columns), [str(item) for item in answer.column_types]
            rows = [list(row) for row in answer.rows[:MAX_ROWS]]
            more = len(answer.rows) > MAX_ROWS
        if more:
            raise ReadOnlyQueryInvalid(
                f"The query returns more than {MAX_ROWS:,} rows. Aggregate them, or add a LIMIT."
            )
        return QueryAnswer(columns, [_values(row, types) for row in rows], used)

    async def _with_metrics(self, path: ReadOnlyQueryEngine, sql: str) -> str:
        """Semantic SQL as the SQL of its metrics, as on the Query page."""
        from phlo.semantic.rewrite import rewrite_query_sql

        return await rewrite_query_sql(sql, path, self.scope, self.root, allowed=self._require)

    def _require(self, sql: str) -> None:
        read = tables_read(sql, dialect=self.dialect, catalog=self.scope)
        self.allow(read)
        self.tables |= read

    def _for_reader(self, sql: str) -> str:
        assert self.engine is not None
        return only_what_may_be_seen(
            sql, policies_for_reader(self.root), dialect=self.dialect, engine=self.engine
        )

    def sources(self) -> dict[str, Any]:
        """What the page's own record says that it was made from."""
        return {
            table: {"type": "table", "engine": self.name, "relation": table}
            for table in sorted(self.tables)
        }


class _Direct:
    """The engine of the orchestrator, as far as compiling a metric needs a read-only path."""

    def __init__(self, queries: ReportQueries) -> None:
        self.queries = queries
        self.sql_dialect = queries.dialect
        self.display_name = queries.name

    def scope(self, env: str, ref: str) -> str:
        return ""

    def validate(self, sql: str, scope: str) -> str:
        return one_query(sql, self.sql_dialect)

    async def run(self, sql: str, *, scope: str, limit: int, **_: Any) -> dict[str, Any]:
        engine = self.queries.engine
        assert engine is not None
        answer = await asyncio.to_thread(engine.query, self.queries._for_reader(sql))
        return {
            "columns": [
                {"name": name, "type": kind}
                for name, kind in zip(answer.columns, answer.column_types, strict=True)
            ],
            "rows": [dict(zip(answer.columns, row, strict=True)) for row in answer.rows[:limit]],
            "has_more": len(answer.rows) > limit,
        }


def one_query(sql: str, dialect: str) -> str:
    """``sql`` when it is one query that changes nothing, with a limit to its rows."""
    try:
        parsed = sqlglot.parse(with_exact_decimals(sql, dialect), read=dialect)
    except SqlglotError as exc:
        raise ReadOnlyQueryInvalid(unreadable_sql(exc)) from exc
    statements = [item for item in parsed if item is not None]
    if len(statements) != 1 or not isinstance(statements[0], exp.Query):
        raise ReadOnlyQueryInvalid("Only one read-only SQL query is allowed.")
    query = statements[0]
    for node in query.walk():
        if isinstance(node, _WRITES):
            raise ReadOnlyQueryInvalid(
                "SQL mutations are not allowed, including inside query expressions."
            )
        # Such as Snowflake's SYSTEM$ functions, which do things and do not read.
        if isinstance(node, exp.Anonymous) and "$" in node.name:
            raise ReadOnlyQueryInvalid(f"The function {node.name} is not allowed.")
    for table in table_sources(query, dialect):
        if table.catalog:
            raise ReadOnlyQueryInvalid(
                f"Leave the catalogue {table.catalog!r} out, for example "
                f"{table.db or 'schema'}.{table.name}."
            )
    if not query.args.get("limit") and not query.args.get("fetch"):
        # On the query itself: some engines forget the order of a subquery's rows.
        query.set("limit", exp.Limit(expression=exp.Literal.number(MAX_ROWS + 1)))
    return query.sql(dialect=dialect)


def only_what_may_be_seen(
    sql: str, policies: AccessPolicies | None, *, dialect: str, engine: TabularQueryEngine
) -> str:
    """``sql`` with every table that ``policies`` restrict read through its masks and row filter.

    ``policies`` are those that apply to whoever reads now. A view is read as phlo,
    which sees everything, so one that reads a restricted table is refused.
    """
    if policies is None:
        return sql
    statement = sqlglot.parse_one(sql, read=dialect)
    named = [
        (table, table_name(table, dialect=dialect, catalog=""))
        for table in table_sources(statement, dialect)
        if not is_cte(table, dialect=dialect)
    ]
    for _, name in named:
        schema, _, relation = name.rpartition(".")
        if policies.closed_to(current_reader(), schema or None, relation):
            raise ReadOnlyQueryInvalid(f"{name} is hidden from whoever this report is built for.")
    _refuse_views({name for _, name in named}, policies, dialect=dialect, engine=engine)
    for table, name in named:
        policy = policy_for_table(policies, *name.rsplit(".", 1))
        if policy is None:
            continue
        if {key for key, value in table.args.items() if value} - {"this", "db", "alias"}:
            raise ReadOnlyQueryInvalid(
                f"Some of {name} is hidden, so read it plainly, as FROM {name}."
            )
        if table.name.lower() != name.rpartition(".")[2] or table.parent is None:
            raise ReadOnlyQueryInvalid(f"Some of {name} is hidden, so {table.name} cannot be read.")
        columns = engine.query(f"SELECT * FROM {_quoted(name)} LIMIT 0").columns
        restricted = AccessPolicies(tables=[policy]).select_for_everyone(name, columns)
        seen = sqlglot.parse_one(restricted, read=dialect)
        table.replace(exp.Subquery(this=seen, alias=exp.TableAlias(this=_alias(table))))
    return statement.sql(dialect=dialect)


def _alias(table: exp.Table) -> exp.Identifier:
    return exp.to_identifier(table.alias_or_name, quoted=True)


def _quoted(name: str) -> str:
    return ".".join(f'"{part}"' for part in name.split("."))


def _refuse_views(
    names: set[str], policies: AccessPolicies, *, dialect: str, engine: TabularQueryEngine
) -> None:
    """Refuse a view that reads, itself or through other views, what some may not see."""
    hidden = {entry.table.lower() for entry in policies.tables}
    if not hidden and not policies.allow_lists:
        return
    waiting, looked = set(names), set()
    while waiting:
        looked |= waiting
        found = _definitions(waiting, engine, dialect)
        inside: set[str] = set()
        for view, text in found.items():
            read = _read_by_view(view, text, dialect)
            if read is None or read & hidden or _any_closed(read, policies):
                raise ReadOnlyQueryInvalid(
                    f"{view} is a view over tables with hidden columns or rows. Read the tables "
                    "themselves, so that what is hidden stays hidden."
                )
            inside |= read
        waiting = inside - looked


def _any_closed(read: set[str], policies: AccessPolicies) -> bool:
    reader = current_reader()
    return any(
        policies.closed_to(reader, name.rpartition(".")[0] or None, name.rpartition(".")[2])
        for name in read
    )


def _definitions(names: set[str], engine: TabularQueryEngine, dialect: str) -> dict[str, str]:
    wanted = ", ".join(exp.Literal.string(name).sql(dialect=dialect) for name in sorted(names))
    rows = engine.query(
        "SELECT table_schema, table_name, view_definition FROM information_schema.views "
        f"WHERE lower(table_schema || '.' || table_name) IN ({wanted})"
    ).rows
    return {f"{schema}.{name}".lower(): str(text or "") for schema, name, text in rows}


def _read_by_view(view: str, text: str, dialect: str) -> set[str] | None:
    """The tables in a view's definition, or None when that cannot be told."""
    try:
        parsed = sqlglot.parse_one(text, read=dialect)
        query = parsed.expression if isinstance(parsed, exp.Create) else parsed
        if not isinstance(query, exp.Query):
            return None
        schema = view.rpartition(".")[0]
        return {
            f"{table.db or schema}.{table.name}".lower()
            for table in table_sources(query, dialect)
            if not is_cte(table, dialect=dialect)
        }
    except (SqlglotError, ReadOnlyQueryInvalid):
        return None


def _values(row: Sequence[Any], types: Sequence[str]) -> list[Any]:
    return [_value(value, kind.lower()) for value, kind in zip(row, types, strict=True)]


def _value(value: Any, kind: str) -> Any:
    """A value as what its type says it is, where an engine answers with text."""
    if not isinstance(value, str):
        return value
    try:
        if kind.startswith(("decimal", "numeric")):
            return Decimal(value)
        if kind == "date":
            return date.fromisoformat(value[:10])
        if kind.startswith(("timestamp", "datetime")):
            text = value.replace(" UTC", "+00:00")
            return datetime.fromisoformat(text)
    except (ValueError, InvalidOperation):
        return value  # Such as a year with five digits, or another zone's name.
    return value


def tables_named(queries: ReportQueries, sql: str, parameters: Mapping[str, Any]) -> set[str]:
    """The tables that one query names, also behind a metric. Runs nothing.

    Raises ValueError when that cannot be told.
    """
    from phlo.semantic.compiler import SemanticCompiler
    from phlo.semantic.definitions import project_semantic_layer
    from phlo.semantic.errors import SemanticError
    from phlo.semantic.sql import parse_semantic_sql

    bound, _ = with_values(sql, parameters, queries.dialect)
    try:
        layer = project_semantic_layer(queries.root)
        asked = parse_semantic_sql(bound, layer, dialect=queries.dialect) if layer else None
        if layer is not None and asked is not None:
            bound = SemanticCompiler(layer).compile(asked, queries.dialect).sql
    except SemanticError as exc:
        raise ValueError(str(exc)) from exc
    return tables_read(bound, dialect=queries.dialect, catalog=queries.scope)


def queries_for(root: Path, *, env: str, ref: str | None, allow: AllowTables) -> ReportQueries:
    """The project's selected engine for a report's SQL, reading ``ref`` of ``env``."""
    from phlo.capabilities.refs import engine_on_ref
    from phlo.capabilities.resolver import resolve_capability

    found = resolve_capability("query_engine")
    if found is None:
        raise ReadOnlyQueryUnavailable(
            "No query engine is selected. Install one, or set "
            "capabilities.defaults.query_engine in phlo.yaml."
        )
    path = resolve_capability("read_only_query", found.name)
    if path is not None:
        try:
            scope = path.provider.scope(env, ref or "main")
        except ReadOnlyQueryUnavailable:
            # Its own sign-in can be the API's alone. The engine itself may do.
            scope = None
        if scope is not None:
            return ReportQueries(
                found.name,
                path.provider.sql_dialect,
                root,
                allow,
                reader_path=path.provider,
                scope=scope,
            )
    engine: Any = engine_on_ref(found.provider, found.name, ref)
    if not isinstance(engine, TabularQueryEngine):
        raise ReadOnlyQueryUnavailable(f"The {found.name!r} query engine cannot build a report.")
    return ReportQueries(found.name, dialect_of(found.name), root, allow, engine=engine)


def dialect_of(engine: str) -> str:
    """The SQL that ``engine`` reads, by what its plugins say or its own name."""
    from phlo.capabilities.registry import get_capability_registry
    from phlo.capabilities.resolver import resolve_capability

    path = resolve_capability("read_only_query", engine)
    if path is not None:
        return str(path.provider.sql_dialect)
    for spec in get_capability_registry().list("query_engine"):
        if spec.name == engine:
            return str((getattr(spec, "metadata", None) or {}).get("sql_dialect") or engine)
    return engine
