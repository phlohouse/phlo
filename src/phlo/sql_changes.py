"""Read what a SQL statement changes and what it reads, before anything runs it.

Only the statements listed here may change data. Whatever else the SQL does
(reads or writes a file, attaches a database, changes a setting, or cannot be
parsed) is refused, so a new kind of statement in a dialect stays refused
until somebody adds it here.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

import sqlglot
from sqlglot import exp
from sqlglot.errors import ErrorLevel, SqlglotError
from sqlglot.tokens import TokenType

from phlo.capabilities.read_only_query import ReadOnlyQueryInvalid, unreadable_sql
from phlo.capabilities.sql_write import ChangeKind, SqlChange
from phlo.sql_literals import with_exact_decimals

if TYPE_CHECKING:
    from collections.abc import Mapping

MAX_SQL_BYTES = 64 * 1024
# Where an engine looks for a table that a query names without its schema.
_DEFAULT_SCHEMA = {"duckdb": "main"}
# Dialects without schemas: the catalogue is the database that such a table is in.
_CATALOG_IS_SCHEMA = frozenset({"clickhouse"})
# Dialects in which `V` and `v` are two names.
_CASE_COUNTS = frozenset({"clickhouse"})
_FILES = (".parquet", ".csv", ".json", ".ndjson", ".xlsx")
_CREATED: dict[str, ChangeKind] = {
    "TABLE": "create_table",
    "VIEW": "create_view",
    "SCHEMA": "create_schema",
}
_ALTERED: dict[str, ChangeKind] = {"TABLE": "alter_table", "VIEW": "alter_view"}
_DROPPED: dict[str, ChangeKind] = {
    "TABLE": "drop_table",
    "VIEW": "drop_view",
    "SCHEMA": "drop_schema",
}
# How a new table is laid out. Not where its files go, which is the catalogue's to say.
_LAYOUT = frozenset({"format", "partitioning", "partitioned_by", "sorted_by", "format_version"})
_ALTERS = (
    exp.ColumnDef,
    exp.AlterColumn,
    exp.RenameColumn,
    exp.AlterRename,
    exp.Drop,
)
ALLOWED = (
    "CREATE, ALTER and DROP for tables, views and schemas, UNDROP TABLE, and INSERT, "
    "UPDATE, DELETE, MERGE and TRUNCATE"
)


# What rows can come from. A function in their place, such as DuckDB's query('...'),
# can read a table that nothing here would see.
_ROWS = (exp.Table, exp.Subquery, exp.Unnest, exp.Values, exp.Lateral)
_WRAPS_ROWS = (exp.Final, exp.MatchRecognize)
_OWN_VALUES = (exp.Subquery, exp.Unnest, exp.Explode, exp.Posexplode)
# Dialects in which `x IN name` reads the table `name`, and functions that take a table's name.
_IN_NAMES_A_TABLE = frozenset({"clickhouse"})
_TAKES_A_NAME = ("dictget", "dicthas", "dictis", "joinget")


def tables_read(sql: str, *, dialect: str, catalog: str) -> set[str]:
    """The tables and views that ``sql`` reads, as ``schema.name``.

    Raises ``ReadOnlyQueryInvalid`` when that cannot be told, as with a table function.
    """
    return {
        table_name(table, dialect=dialect, catalog=catalog)
        for statement in _parse(sql, dialect)
        for table in table_sources(statement, dialect)
        if not is_cte(table, dialect=dialect)
    }


def refuse_table_functions(statement: exp.Expr) -> None:
    """Refuse a function that stands where a table does, also behind ``LATERAL``."""
    for node in statement.find_all(exp.From, exp.Join, exp.Lateral, exp.Table):
        source = node.this
        if isinstance(node, exp.Table):
            fine = isinstance(source, exp.Identifier)
        elif isinstance(node, exp.Lateral):
            fine = isinstance(source, _OWN_VALUES)
        else:
            while isinstance(source, _WRAPS_ROWS):
                source = source.this
            # ARRAY JOIN takes the values of a column, and reads no table.
            fine = isinstance(source, _ROWS) or node.args.get("kind") == "ARRAY"
        if not fine:
            raise ReadOnlyQueryInvalid("Table functions are not allowed.")


def table_sources(statement: exp.Expr, dialect: str) -> list[exp.Table]:
    """Every table that ``statement`` names, wherever the dialect lets it stand."""
    refuse_table_functions(statement)
    found = list(statement.find_all(exp.Table))
    if dialect in _IN_NAMES_A_TABLE:
        for node in statement.find_all(exp.In):
            listed = node.expressions
            name = node.args.get("field") or (listed[0] if len(listed) == 1 else None)
            if isinstance(name, exp.Column):
                found.append(_table_at(node, name.table, name.name))
        for node in statement.find_all(exp.Anonymous):
            if not node.name.lower().startswith(_TAKES_A_NAME):
                continue
            name = node.expressions[0] if node.expressions else None
            if not isinstance(name, exp.Literal) or not name.is_string:
                raise ReadOnlyQueryInvalid(f"Write the name that {node.name} reads as text.")
            schema, _, table = name.name.rpartition(".")
            found.append(_table_at(node, schema, table))
    return found


def _table_at(node: exp.Expr, schema: str, name: str) -> exp.Table:
    table = exp.table_(name, db=schema or None, quoted=True)
    table.parent = node  # A WITH around the node can define the name.
    return table


def names_without_schema(sql: str, *, dialect: str) -> set[str]:
    """What a change reads by a bare name, which can be a data frame of a notebook."""
    if _as_drop(sql, dialect) is not None:
        return set()
    statements = _parse(sql, dialect)
    if len(statements) != 1 or isinstance(statements[0], exp.Query):
        return set()
    target = _what(statements[0])[1]
    return {table.name for table in statements[0].find_all(exp.Table) if _is_bare(table, target)}


def read_change(
    sql: str, *, dialect: str, catalog: str, given: Mapping[str, str] | None = None
) -> SqlChange | None:
    """What ``sql`` changes, or None when it is a query, which changes nothing.

    ``given`` holds queries for names that stand for rows and not for a table.
    Raises ``ReadOnlyQueryInvalid`` for anything that is neither.
    """
    if len(sql.encode("utf-8")) > MAX_SQL_BYTES:
        raise ReadOnlyQueryInvalid("SQL must be at most 64 KiB.")
    if (dropped := _as_drop(sql, dialect)) is not None:
        return _read_undrop(dropped, _Names(dialect=dialect, catalog=catalog), dialect)
    statements = _parse(sql, dialect)
    if not statements:
        raise ReadOnlyQueryInvalid("Write some SQL first.")
    if len(statements) > 1:
        raise ReadOnlyQueryInvalid("Run one statement at a time.")
    statement = statements[0]
    if isinstance(statement, exp.Query):
        return None
    kind, target = _what(statement)
    _refuse_inside(statement, kind)
    _put_in(statement, target, given or {}, dialect)
    names = _Names(dialect=dialect, catalog=catalog)
    text = _as_checked(statement, dialect)
    if kind in ("create_schema", "drop_schema"):
        return SqlChange(sql=text, kind=kind, target=names.schema(target))
    becomes = _new_name(statement, target, names)
    reads = {
        names.table(table)
        for table in table_sources(statement, dialect)
        if table is not target and not _names_the_new(table) and not is_cte(table, dialect=dialect)
    }
    filled_by = statement.expression if kind == "create_table" else None
    return SqlChange(
        sql=text,
        kind=kind,
        target=names.table(target),
        reads=frozenset(reads),
        becomes=becomes,
        query=filled_by.sql(dialect=dialect, pretty=True)
        if isinstance(filled_by, exp.Query)
        else None,
    )


def _as_drop(sql: str, dialect: str) -> str | None:
    """``UNDROP TABLE x`` as the ``DROP TABLE x`` that a parser knows; None for other SQL."""
    try:
        tokens = sqlglot.tokenize(sql, read=dialect)
    except SqlglotError as exc:
        raise ReadOnlyQueryInvalid(unreadable_sql(exc)) from exc
    if not tokens or tokens[0].token_type is TokenType.IDENTIFIER:
        return None
    first = tokens[0]
    if first.text.upper() != "UNDROP":
        return None
    # As long as before, so that a parser's complaint points at the right place.
    return f"{sql[: first.start]}  DROP{sql[first.end + 1 :]}"


def _read_undrop(dropped: str, names: _Names, dialect: str) -> SqlChange:
    statements = _parse(dropped, dialect)
    if len(statements) > 1:
        raise ReadOnlyQueryInvalid("Run one statement at a time.")
    statement = statements[0]
    tables = statement.args.get("tables") or [statement.this]
    if (
        not isinstance(statement, exp.Drop)
        or _kind(statement) != "TABLE"
        or not isinstance(tables[0], exp.Table)
    ):
        raise ReadOnlyQueryInvalid("Only a table can be brought back: UNDROP TABLE schema.table.")
    if len(tables) > 1:
        raise ReadOnlyQueryInvalid("Bring back one table at a time.")
    if any(value for key, value in statement.args.items() if key not in ("this", "tables", "kind")):
        raise ReadOnlyQueryInvalid("UNDROP TABLE takes the name of the table and nothing else.")
    name = names.table(tables[0])
    return SqlChange(
        sql=f"UNDROP TABLE {tables[0].sql(dialect=dialect)}", kind="undrop_table", target=name
    )


def _is_bare(table: exp.Table, target: exp.Table) -> bool:
    return (
        table is not target
        and isinstance(table.this, exp.Identifier)
        and not (table.db or table.catalog or is_cte(table) or _names_the_new(table))
    )


def _put_in(statement: exp.Expr, target: exp.Table, given: Mapping[str, str], dialect: str) -> None:
    """Replace each bare name in ``given`` by its query."""
    for table in list(statement.find_all(exp.Table)):
        if table.name in given and _is_bare(table, target):
            alias = table.args.get("alias") or exp.TableAlias(this=table.this.copy())
            query = sqlglot.parse_one(with_exact_decimals(given[table.name], dialect), read=dialect)
            table.replace(exp.Subquery(this=query, alias=alias))


def _as_checked(statement: exp.Expr, dialect: str) -> str:
    """The statement as it was checked, which is what runs.

    The parser can lose a part of the SQL without saying so. What it writes is
    read again, and a difference is refused, so nothing runs that differs from
    what was asked.
    """
    try:
        text = statement.sql(dialect=dialect, unsupported_level=ErrorLevel.RAISE)
        same = sqlglot.parse_one(text, read=dialect) == statement
    except SqlglotError as exc:
        raise ReadOnlyQueryInvalid("The engine does not support a part of this SQL.") from exc
    if not same:
        raise ReadOnlyQueryInvalid(
            "A part of this SQL could not be read exactly, so it was not run. "
            "Try to write it in a simpler way."
        )
    return text


def target_table(statement: exp.Expr) -> exp.Table:
    """The table, view or schema that a statement of :func:`read_change` changes."""
    return _what(statement)[1]


def _parse(sql: str, dialect: str) -> list[exp.Expr]:
    try:
        statements = sqlglot.parse(with_exact_decimals(sql, dialect), read=dialect)
        return [item for item in statements if item is not None]
    except SqlglotError as exc:
        raise ReadOnlyQueryInvalid(unreadable_sql(exc)) from exc


def _what(statement: exp.Expr) -> tuple[ChangeKind, exp.Table]:
    """The kind of a change and its target, or a refusal that says what is allowed."""
    kind: ChangeKind | None = None
    target: Any = statement.this
    if isinstance(statement, exp.Insert):
        kind = "insert"
    elif isinstance(statement, exp.Update):
        kind = "update"
    elif isinstance(statement, exp.Delete):
        kind = "delete"
    elif isinstance(statement, exp.Merge):
        kind = "merge"
    elif isinstance(statement, exp.TruncateTable):
        if len(statement.expressions) != 1:
            raise ReadOnlyQueryInvalid("Truncate one table at a time.")
        kind, target = "truncate", statement.expressions[0]
    elif isinstance(statement, exp.Create):
        kind = _CREATED.get(_kind(statement))
    elif isinstance(statement, exp.Alter):
        kind = _ALTERED.get(_kind(statement))
    elif isinstance(statement, exp.Drop):
        kind = _DROPPED.get(_kind(statement))
        dropped = statement.args.get("tables") or [statement.this]
        if kind is not None and len(dropped) != 1:
            raise ReadOnlyQueryInvalid("Drop one thing at a time.")
        target = dropped[0]
    if kind is None:
        raise ReadOnlyQueryInvalid(f"This statement is not allowed here. You can use {ALLOWED}.")
    if isinstance(target, exp.Schema):
        target = target.this
    if not isinstance(target, exp.Table):
        raise ReadOnlyQueryInvalid("The SQL does not name one table to change.")
    return kind, target


def _kind(statement: exp.Expr) -> str:
    return str(statement.args.get("kind") or "").upper()


def _refuse_inside(statement: exp.Expr, kind: ChangeKind) -> None:
    """Refuse the parts of a change that reach further than its one table."""
    for node in statement.walk():
        if node is statement:
            continue
        if isinstance(node, exp.Drop) and isinstance(node.parent, exp.Alter):
            if _kind(node) != "COLUMN":
                raise ReadOnlyQueryInvalid("ALTER can drop only a column.")
            continue
        in_merge = isinstance(node.parent, exp.When)
        if isinstance(node, (exp.Insert, exp.Update)) and in_merge:
            continue
        if isinstance(node, (exp.DDL, exp.DML, exp.Command, exp.Into, exp.Pragma)):
            if isinstance(node, exp.Query):
                continue
            raise ReadOnlyQueryInvalid("A change cannot hold another change inside it.")
    _refuse_form(statement, kind)


def _refuse_form(statement: exp.Expr, kind: ChangeKind) -> None:
    """Refuse the forms of an allowed statement that do more than change one table."""
    if statement.args.get("returning"):
        raise ReadOnlyQueryInvalid("RETURNING is not allowed. Query the table afterwards.")
    if isinstance(statement, exp.Insert) and (
        statement.args.get("overwrite") or statement.args.get("is_function")
    ):
        raise ReadOnlyQueryInvalid("INSERT can only add rows to a table.")
    if isinstance(statement, exp.Drop) and statement.args.get("cascade"):
        raise ReadOnlyQueryInvalid("CASCADE is not allowed. Drop what depends on it first.")
    if isinstance(statement, exp.Create):
        _refuse_in_create(statement, kind)
    if isinstance(statement, exp.Alter):
        for action in statement.args.get("actions") or ():
            if not isinstance(action, _ALTERS):
                raise ReadOnlyQueryInvalid(
                    "ALTER can add, change, rename or drop a column, or rename the table."
                )


def _refuse_in_create(statement: exp.Create, kind: ChangeKind) -> None:
    if statement.args.get("clone") or statement.args.get("clustered"):
        raise ReadOnlyQueryInvalid("This form of CREATE is not allowed here.")
    properties = statement.args.get("properties")
    for item in properties.expressions if properties else ():
        if isinstance(item, exp.TemporaryProperty):
            raise ReadOnlyQueryInvalid(
                "A temporary table is gone as soon as the statement ends. "
                "Create a table, or use WITH in your query."
            )
        # The parser has a type of its own for some options, such as LocationProperty.
        plain = type(item) is exp.Property
        name = item.this.name.lower() if plain else item.key.removesuffix("property")
        if isinstance(item, (exp.FileFormatProperty, exp.PartitionedByProperty)):
            continue
        if kind != "create_table" or not plain or name not in _LAYOUT:
            raise ReadOnlyQueryInvalid(
                f"The option {name!r} is not allowed here. A new table can set "
                "its format, partitioning and sorting."
            )


def _names_the_new(table: exp.Table) -> bool:
    return isinstance(table.parent, exp.AlterRename)


def _new_name(statement: exp.Expr, target: exp.Table, names: _Names) -> str | None:
    if not isinstance(statement, exp.Alter):
        return None
    for action in statement.args.get("actions") or ():
        if isinstance(action, exp.AlterRename):
            new = action.this
            if not isinstance(new, exp.Table):
                raise ReadOnlyQueryInvalid("The new name could not be read.")
            if not new.db:
                new = new.copy()
                new.set("db", target.args.get("db"))
            return names.table(new)
    return None


class _Names:
    """Names as ``schema.table``, kept inside the caller's catalogue."""

    def __init__(self, *, dialect: str, catalog: str) -> None:
        self.dialect = dialect
        self.catalog = catalog

    def table(self, table: exp.Table) -> str:
        if table.name.lower().endswith(_FILES) or "/" in table.name:
            raise ReadOnlyQueryInvalid("Reading or writing files is not allowed.")
        self._inside(table.catalog)
        name = table_name(table, dialect=self.dialect, catalog=self.catalog)
        if name.startswith("."):
            raise ReadOnlyQueryInvalid(f"Say which schema {table.name!r} is in, as schema.table.")
        return name

    def schema(self, table: exp.Table) -> str:
        # A schema's own name stands where a table's schema does, and its catalogue before it.
        self._inside(table.catalog)
        name = table.db or table.name
        if not name:
            raise ReadOnlyQueryInvalid("The SQL does not name a schema.")
        return name.lower()

    def _inside(self, catalog: str) -> None:
        if catalog and catalog.lower() != self.catalog.lower():
            raise ReadOnlyQueryInvalid(
                f"The SQL names the catalogue {catalog!r}, outside this environment. "
                f"Leave the catalogue out, or use {self.catalog!r}."
            )


def table_name(table: exp.Table, *, dialect: str, catalog: str) -> str:
    """The ``schema.name`` of a table, however the query spells it."""
    if not isinstance(table.this, exp.Identifier):
        raise ReadOnlyQueryInvalid("Table functions are not allowed.")
    default = catalog if dialect in _CATALOG_IS_SCHEMA else _DEFAULT_SCHEMA.get(dialect, "")
    schema = table.db
    if schema.lower() == catalog.lower() and not table.catalog and default:
        # DuckDB reads lake.orders as the table orders of the catalogue lake.
        schema = default
    # Iceberg's own tables about a table, such as orders$snapshots, hold facts of its rows.
    name = table.name.split("$", 1)[0] or table.name
    return f"{schema or default}.{name}".lower()


def is_cte(table: exp.Table, *, dialect: str = "") -> bool:
    """Whether a name is one that a WITH around it defines, and not a table.

    A CTE sees those before it. It sees itself only in the part of a recursive one that
    repeats: ``WITH RECURSIVE v AS (SELECT * FROM v)`` reads the table ``v``. Anything
    unclear counts as a table, so that its rules apply.
    """
    if table.db or table.catalog:
        return False

    def same(name: str) -> bool:
        if dialect in _CASE_COUNTS:
            return name == table.name
        return name.lower() == table.name.lower()

    inside: set[int] = {id(table)}
    node = table.parent
    while node is not None:
        inside.add(id(node))
        with_ = node.args.get("with_") or node.args.get("with")
        if isinstance(with_, exp.With):
            for cte in with_.expressions:
                # A CTE sees those before it, and not itself or later ones.
                within = id(cte) in inside
                sees_itself = with_.recursive and _continues(cte, inside)
                if within and not sees_itself:
                    break
                if same(cte.alias_or_name):
                    return True
                if within:
                    break
        node = node.parent
    return False


def _continues(cte: exp.CTE, inside: set[int]) -> bool:
    """Whether a name stands where a recursive CTE reads itself: after its UNION.

    Anywhere else, its own name is that of a table.
    """
    body = cte.this.unnest() if isinstance(cte.this, exp.Subquery) else cte.this
    return isinstance(body, exp.Union) and id(body.expression) in inside
