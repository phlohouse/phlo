"""Put answers into a query in place of its ``ai_*`` calls.

No engine knows these functions. For each call phlo reads the different texts
that the call would see, gets an answer for each, and joins the answers in::

    WITH phlo_answers_1 AS (SELECT '...' AS phlo_key, 'delivery' AS phlo_answer UNION ALL ...)
    SELECT phlo_answers_1.phlo_answer AS topic FROM reviews
    LEFT JOIN phlo_answers_1 ON phlo_answers_1.phlo_key = substr(sha256(body), 1, 16)

The engine makes the keys itself, both times, so phlo never has to hash or
compare a text the way that an engine does. Everything is built from the parsed
query and written in the engine's declared dialect.

Calls are answered one after the other. One that depends on another, such as a
call in SELECT below one in WHERE, only sees the rows that are left by then.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable, Iterator, Mapping
from dataclasses import dataclass

import sqlglot
from sqlglot import exp
from sqlglot.errors import SqlglotError
from sqlglot.optimizer.scope import traverse_scope

from phlo.ai_functions.calls import Asked, Call, calls_in, has_call
from phlo.capabilities.read_only_query import (
    ReadOnlyQueryInvalid,
    ReadOnlyQueryUnavailable,
    unreadable_sql,
)
from phlo.sql_literals import with_exact_decimals

# How many different texts one call can have. Their answers have to fit in one statement.
MOST_TEXTS = 30_000
# Trino refuses a statement of more than a million characters.
_LONGEST_SQL = 900_000
_KEY, _TEXT, _ANSWER = "phlo_key", "phlo_text", "phlo_answer"
_KEY_LETTERS = 16
# Marks a query whose LIMIT is seen to already.
_SETTLED = "phlo_settled"

# Runs a query as the person who asks, and gives at most so many rows.
Fetch = Callable[[str, int], Awaitable[Mapping[str, object]]]
# An answer for each text that has one.
Answer = Callable[[Asked, list[str]], Awaitable[Mapping[str, str | None]]]


@dataclass(frozen=True)
class _Place:
    """Where a call is: its SELECT, and the part of that SELECT."""

    select: exp.Select
    part: str


async def put_in_answers(sql: str, *, dialect: str, fetch: Fetch, answer: Answer) -> str:
    """``sql`` with the answers in place of every call.

    ``sql`` is a query, or an INSERT or CREATE TABLE that takes its rows from one.
    Raises ``ReadOnlyQueryInvalid`` for a call where phlo cannot tell which texts it sees.
    """
    try:
        statement = sqlglot.parse_one(with_exact_decimals(sql, dialect), read=dialect)
    except SqlglotError as exc:
        raise ReadOnlyQueryInvalid(unreadable_sql(exc)) from exc
    if not has_call(statement):
        return sql
    query = statement if isinstance(statement, exp.Query) else _source(statement)
    work = _Rewriting(query, dialect, fetch, answer)
    await work.run()
    if query is statement:
        statement = work.query
    else:
        statement.set("expression", work.query)
    done = statement.sql(dialect=dialect)
    if len(done) > _LONGEST_SQL:
        raise ReadOnlyQueryInvalid(
            "The answers for all these texts are too long for one statement. "
            "Do a part of the rows at a time."
        )
    return done


def _source(statement: exp.Expr) -> exp.Query:
    """The query that a change takes its rows from."""
    source = statement.args.get("expression")
    fills = isinstance(statement, exp.Insert) or (
        isinstance(statement, exp.Create) and str(statement.args.get("kind")).upper() == "TABLE"
    )
    if fills and isinstance(source, exp.Query):
        return source
    raise ReadOnlyQueryInvalid(
        "The ai_ functions work in a query, and in INSERT and CREATE TABLE with a SELECT. "
        "Put the answers in a table first, and use that table here."
    )


class _Rewriting:
    def __init__(self, query: exp.Query, dialect: str, fetch: Fetch, answer: Answer) -> None:
        # So that the outermost SELECT can be replaced like any other.
        self._holder = exp.Subquery(this=query.copy())
        self._dialect = dialect
        self._fetch = fetch
        self._answer = answer
        self._tables = 0
        # Names that the query uses itself, for its own tables and parts.
        self._taken = {
            node.alias_or_name.lower() for node in query.find_all(exp.Table, exp.CTE, exp.Subquery)
        } | {table.name.lower() for table in query.find_all(exp.Table)}
        self._ctes: list[exp.CTE] = []

    @property
    def query(self) -> exp.Query:
        return self._holder.this

    async def run(self) -> None:
        _name_columns(self.query, self._dialect)
        while calls := list(calls_in(self.query)):
            for call in calls:
                if self._lift(call):
                    # The tree is another one now.
                    break
                await self._settle_limits(call)
                if (texts := self._texts(call)) is not None:
                    await self._replace(call, texts)
                    break
            else:
                raise ReadOnlyQueryInvalid(
                    "These ai_ functions depend on each other in a way that phlo cannot follow. "
                    "Put one of them in a WITH before the other."
                )
        self._add_ctes(self.query)

    # -- which texts a call sees ---------------------------------------------------------

    def _texts(self, call: Call) -> exp.Query | None:
        """A query for the texts of ``call``, or None when another call has to go first."""
        if has_call(call.text):
            return None
        place = _place(call)
        _refuse_text(call)
        select = place.select
        self._refuse_correlated(select)
        rows = _rows_of(select, without_calls=place.part == "where")
        limit = self._limited(call, place)
        texts = rows.select(
            exp.alias_(_key(call.text), _KEY), exp.alias_(_as_text(call.text), _TEXT)
        )
        if limit is not None:
            order, count = limit
            if order is not None:
                texts.set("order", order)
            texts = texts.limit(count)
            texts = exp.select(_KEY, _TEXT).from_(texts.subquery("phlo_texts"))
        texts = texts.distinct()
        ctes = _visible_ctes(select, texts)
        if select.args.get("sample") or any(_is_drawn(part) for part in (rows, *ctes)):
            raise ReadOnlyQueryInvalid(
                "A sample has other rows each time that it is read, so phlo cannot tell which "
                "texts the ai_ function sees. Write ORDER BY random() LIMIT 100 in the SELECT "
                "with the function, or save the sample as a table first."
            )
        for cte in reversed(ctes):
            _add_cte(texts, cte.copy())
        return None if has_call(texts) else texts

    async def _settle_limits(self, call: Call) -> None:
        """Let every LIMIT that decides which rows ``call`` sees leave the same ones each time.

        The texts are read once for the answers and once with them. Without an order, or with
        rows that are equal in it, an engine may take other rows the second time.
        """
        if has_call(call.text):
            return
        select = _place(call).select
        rows = _rows_of(select, without_calls=False)
        parts = [select.args.get("from_"), select.args.get("where")]
        parts += [*(select.args.get("joins") or ()), *(select.args.get("laterals") or ())]
        parts += _visible_ctes(select, rows)
        for part in parts:
            for query in list(part.find_all(exp.Query)) if part is not None else ():
                if query.meta.get(_SETTLED) or has_call(query) or not _leaves_rows_out(query):
                    continue
                if (order := await self._full_order(query)) is not None:
                    query.set("order", order)
                query.meta[_SETTLED] = True

    async def _full_order(self, query: exp.Query) -> exp.Order | None:
        """The order of ``query``, and then all its columns; None when it cannot have that."""
        assert query.parent is not None
        ctes = _visible_ctes(query.parent, exp.select("*").from_(query.copy().subquery("phlo")))

        async def looked_at(rows: exp.Query) -> Mapping[str, object]:
            look = exp.select("*").from_(rows.copy().subquery("phlo_rows")).limit(0)
            for cte in reversed(ctes):
                _add_cte(look, cte.copy())
            return await self._fetch(look.sql(dialect=self._dialect), 1)

        try:
            count = len(query.selects)
            # Also `r.*`, which is a column whose name is a star.
            if any(item.is_star or item.find(exp.Columns) for item in query.selects):
                columns = (await looked_at(query)).get("columns")
                count = len(columns) if isinstance(columns, list) else 0
            given = query.args.get("order")
            order = given.copy() if given is not None else exp.Order(expressions=[])
            for number in range(1, count + 1):
                order.append("expressions", exp.Ordered(this=exp.Literal.number(number)))
            ordered = query.copy()
            ordered.set("order", order)
            await looked_at(ordered)
        except (ReadOnlyQueryInvalid, ReadOnlyQueryUnavailable):
            # Some types have no order, and a subquery can use the query around it.
            return None
        return order

    def _refuse_correlated(self, select: exp.Select) -> None:
        around_it = _names_around(select)
        for scope in traverse_scope(self.query):
            if scope.expression is not select:
                continue
            # A name without a table can be a column of this SELECT. The engine knows.
            # One with a name that nothing around it has is a field of a column.
            around = [
                column
                for column in scope.external_columns
                if column.table and column.table.lower() in around_it
            ]
            if around:
                column = around[0].sql(dialect=self._dialect)
                raise ReadOnlyQueryInvalid(
                    f"This subquery uses {column} of the query around it, so phlo cannot tell which "
                    "texts its ai_ function sees. Write it as a join."
                )

    def _limited(self, call: Call, place: _Place) -> tuple[exp.Order | None, int] | None:
        """The order and the number of the rows that a LIMIT leaves, when only those need answers."""
        select = place.select
        limit = select.args.get("limit")
        if not isinstance(limit, exp.Limit) or limit.args.get("limit_options"):
            return None
        count = _whole(limit.expression)
        offset = select.args.get("offset")
        skipped = _whole(offset.expression) if offset is not None else 0
        if count is None or skipped is None:
            return None
        if place.part != "expressions" or any(
            select.args.get(part) for part in ("distinct", "group", "having", "qualify")
        ):
            return None
        # With one of these, the first rows of the result are not simply the first rows read.
        for projection in select.expressions:
            if next(_own(projection, exp.AggFunc, exp.Window, exp.UDTF), None) is not None:
                return None
        order = _plain_order(select)
        if order is None and select.args.get("order"):
            return None
        return order, count + skipped

    # -- putting the answers in ----------------------------------------------------------

    async def _replace(self, call: Call, texts: exp.Query) -> None:
        self._add_ctes(texts)
        found = await self._fetch(texts.sql(dialect=self._dialect), MOST_TEXTS)
        if found["has_more"]:
            raise ReadOnlyQueryInvalid(
                f"This would ask about more than {MOST_TEXTS:,} different texts. "
                "Narrow it with WHERE, or do a part of the rows at a time."
            )
        by_key = _by_key(found)
        asked = [text for text in dict.fromkeys(by_key.values()) if text.strip()]
        answers = await self._answer(call.asked, asked) if asked else {}
        place = _place(call)
        select = place.select
        limited = self._limited(call, place) is not None
        name = self._table({key: answers.get(text) for key, text in by_key.items()})
        key = _key(call.text)
        same = [
            item
            for item in calls_in(select)
            if item.asked == call.asked
            and item.text == call.text
            and item.node.find_ancestor(exp.Query) is select
        ]
        joins = select.args.get("from_") is not None and not _takes_every_column(select)
        if joins:
            _join(select, name, key)
            value: exp.Expr = exp.column(_ANSWER, table=name)
            known: exp.Expr = exp.column(_KEY, table=name).is_(exp.null()).not_()
        else:
            value = (
                exp.select(exp.column(_ANSWER, table=name))
                .from_(name)
                .where(exp.EQ(this=exp.column(_KEY, table=name), expression=key.copy()))
                .subquery()
            )
            known = exp.In(this=key.copy(), query=exp.select(_KEY).from_(name).subquery())
        if call.asked.function == "ai_filter":
            value = exp.paren(exp.EQ(this=value, expression=exp.Literal.string("true")))
        if limited:
            # Any rows will do for a LIMIT without an order, so take those that were asked about.
            unknown = exp.Is(this=call.text.copy(), expression=exp.null())
            select.where(exp.or_(unknown, known), copy=False)
        if joins and any(_is_grouped(item, select) for item in same):
            # It is the same for all rows of a group, and the engine has to be told.
            select.args["group"].append("expressions", exp.column(_ANSWER, table=name))
        for item in same:
            item.node.replace(value.copy())

    def _table(self, answers: Mapping[str, str | None]) -> str:
        """Keep ``answers`` for the WITH of the whole query, and name them."""
        self._tables += 1
        while (name := f"phlo_answers_{self._tables}") in self._taken:
            self._tables += 1
        # In a fixed order, so that the same answers make the same statement.
        (key, first), *others = sorted((answers or {"": None}).items())
        # The first row names the columns and says their types, also when no text has an answer.
        rows: exp.Query = exp.select(
            exp.cast(exp.Literal.string(key), "varchar").as_(_KEY),
            exp.cast(_literal(first), "varchar").as_(_ANSWER),
        )
        if others:
            pairs = [(key, _literal(answer)) for key, answer in others]
            values: exp.Expr = exp.values(pairs, "phlo_more")
            values.args["alias"].set(
                "columns", [exp.to_identifier(_KEY), exp.to_identifier(_ANSWER)]
            )
            # ast-grep-ignore: no-tool-name-check, reason: an SQL dialect, not a tool
            if self._dialect == "clickhouse":
                # It has no VALUES in a FROM, and gives up on the thousands of UNIONs that
                # would stand in for it. It has this function.
                shape = f"{_KEY} String, {_ANSWER} Nullable(String)"
                tuples = [exp.Tuple(expressions=[exp.convert(k), v]) for k, v in pairs]
                values = exp.Table(
                    this=exp.Anonymous(this="values", expressions=[exp.convert(shape), *tuples])
                )
            rows = exp.union(rows, exp.select("*").from_(values), distinct=False)
        self._ctes.append(exp.CTE(this=rows, alias=exp.TableAlias(this=exp.to_identifier(name))))
        return name

    def _add_ctes(self, query: exp.Query) -> None:
        for cte in reversed(self._ctes):
            if any(table.name == cte.alias for table in query.find_all(exp.Table)):
                _add_cte(query, cte.copy())

    # -- a call over an aggregate --------------------------------------------------------

    def _lift(self, call: Call) -> bool:
        """Move a call over an aggregate to a SELECT around it, where the aggregate is a column."""
        if has_call(call.text):
            return False
        _refuse_text(call)
        if next(_own(call.text, exp.AggFunc), None) is None:
            return False
        place = _place(call)
        select = place.select
        hint = ReadOnlyQueryInvalid(
            "An ai_ function over an aggregate has to be a column of its own. Put the aggregate in "
            "a WITH, and use the function on its result."
        )
        if place.part != "expressions" or _takes_every_column(select):
            raise hint
        inner, outer = select.copy(), exp.Select()
        _group_by_number(inner)
        columns, names = [], []
        for index, (own, projection) in enumerate(
            zip(inner.expressions, select.expressions, strict=True)
        ):
            value, name = own.unalias(), own.output_name
            column = exp.column(f"phlo_column_{index}")
            shown: exp.Expr = column
            wrapped = next(calls_in(value), None)
            if wrapped is not None and next(_own(wrapped.text, exp.AggFunc), None) is not None:
                if wrapped.node is not value:
                    raise hint
                value = wrapped.text.copy()
                wrapped.text.replace(column)
                shown = own.unalias()
            columns.append(exp.alias_(value.copy(), column.name))
            names.append(name)
            if not name:
                name = projection.sql(dialect=self._dialect)
            plain = name == own.output_name and not _is_quoted(own)
            outer.append("expressions", exp.alias_(shown.copy(), name, quoted=not plain))
        inner.set("expressions", columns)
        for part in ("with_", "distinct", "limit", "offset", "order"):
            if (found := inner.args.get(part)) is not None:
                inner.set(part, None)
                outer.set(part, found)
        for item in outer.args["order"].expressions if outer.args.get("order") else ():
            by = item.this
            if not (_whole(by) or (isinstance(by, exp.Column) and by.name in names)):
                raise hint
        select.replace(outer.from_(inner.subquery("phlo_groups")))
        return True


# -- reading a SELECT ------------------------------------------------------------------------


def _place(call: Call) -> _Place:
    child, parent = call.node, call.node.parent
    while parent is not None and not isinstance(parent, exp.Query):
        child, parent = parent, parent.parent
    if not isinstance(parent, exp.Select):
        raise ReadOnlyQueryInvalid("The ai_ functions work inside a SELECT.")
    part = child.arg_key or ""
    if part in ("from_", "joins", "laterals"):
        raise ReadOnlyQueryInvalid(
            "The ai_ functions do not work in a join's ON or in FROM. Use them in WHERE, or in a "
            "WITH before the join."
        )
    return _Place(parent, part)


def _refuse_text(call: Call) -> None:
    if call.text.find(exp.Window, exp.Query) is not None:
        raise ReadOnlyQueryInvalid(
            "The text of an ai_ function cannot hold a window function or a subquery. "
            "Put that in a WITH, and use the function on its result."
        )


def _own(node: exp.Expr, *kinds: type[exp.Expr]) -> Iterator[exp.Expr]:
    """Nodes of these kinds that belong to this SELECT, and not to a subquery in it."""
    for found in node.walk(prune=lambda item: item is not node and isinstance(item, exp.Query)):
        if isinstance(found, kinds):
            yield found


def _rows_of(select: exp.Select, *, without_calls: bool) -> exp.Select:
    """The rows that a SELECT starts from. ``without_calls`` leaves out conditions with a call."""
    rows = exp.Select()
    for part in ("from_", "joins", "laterals", "where"):
        value = select.args.get(part)
        if value:
            rows.set(
                part, [item.copy() for item in value] if isinstance(value, list) else value.copy()
            )
    where = rows.args.get("where")
    if without_calls and where is not None:
        condition = where.this.unnest()
        parts = condition.flatten() if isinstance(condition, exp.And) else [condition]
        kept = [part.copy() for part in parts if not has_call(part)]
        rows.set("where", exp.Where(this=exp.and_(*kept)) if kept else None)
    return rows


def _plain_order(select: exp.Select) -> exp.Order | None:
    """The ORDER BY without names and numbers of columns, or None when a call decides it."""
    order = select.args.get("order")
    if order is None:
        return None
    order = order.copy()
    by_name = {
        item.alias.lower(): item.this for item in select.expressions if isinstance(item, exp.Alias)
    }
    for item in order.expressions:
        by = item.this
        if (number := _whole(by)) is not None:
            if not 1 <= number <= len(select.expressions) or _takes_every_column(select):
                return None
            by.replace(select.expressions[number - 1].unalias().copy())
        elif isinstance(by, exp.Column) and not by.table and by.name.lower() in by_name:
            by.replace(by_name[by.name.lower()].copy())
        elif (
            not isinstance(by, exp.Column)
            and any(
                not column.table and column.name.lower() in by_name
                for column in by.find_all(exp.Column)
            )
            or by.name.upper() == "ALL"
        ):
            return None
    return None if has_call(order) else order


def _visible_ctes(select: exp.Expr, texts: exp.Query) -> list[exp.CTE]:
    """What ``texts`` needs of every WITH around ``select``, in order."""
    visible: list[exp.CTE] = []
    node: exp.Expr | None = select
    while node is not None:
        if (around := node.args.get("with_")) is not None:
            before: list[exp.CTE] = []
            for cte in around.expressions:
                if _holds(cte, select):
                    if cte.alias.lower() in _names(texts):
                        raise ReadOnlyQueryInvalid(
                            "The ai_ functions do not work in the recursive part of a query. "
                            "Use them on its result."
                        )
                    break
                before.append(cte)
            visible = [*before, *visible]
        node = node.parent
    names = [cte.alias.lower() for cte in visible]
    if len(set(names)) != len(names):
        raise ReadOnlyQueryInvalid(
            "Two WITH clauses of this query use the same name. Give each one its own name."
        )
    needed = _names(texts)
    kept: list[exp.CTE] = []
    for cte in reversed(visible):
        if cte.alias.lower() in needed:
            kept.insert(0, cte)
            needed |= _names(cte)
    return kept


def _names_around(select: exp.Select) -> set[str]:
    """What the tables of every SELECT around ``select`` are called."""
    names: set[str] = set()
    node = select.parent
    while node is not None:
        if isinstance(node, exp.Select):
            sources = [node.args.get("from_"), *(node.args.get("joins") or ())]
            sources += node.args.get("laterals") or ()
            names |= {part.this.alias_or_name.lower() for part in sources if part is not None}
            names |= {part.alias_or_name.lower() for part in sources if part is not None}
        node = node.parent
    return names


def _is_drawn(rows: exp.Expr) -> bool:
    """Whether chance decides which rows these are."""
    if rows.find(exp.TableSample) is not None:
        return True
    decides = (exp.Where, exp.Order, exp.Join, exp.Having, exp.Qualify)
    return any(
        found.find_ancestor(*decides) is not None for found in rows.find_all(exp.Rand, exp.Randn)
    )


def _leaves_rows_out(query: exp.Query) -> bool:
    """Whether a LIMIT or OFFSET can take one row in place of another that is as good."""
    limit, order = query.args.get("limit"), query.args.get("order")
    if limit is None and query.args.get("offset") is None:
        return False
    if limit is not None and limit.args.get("limit_options"):
        return False
    # ORDER BY ALL is an order by every column.
    return order is None or all(item.this.name.upper() != "ALL" for item in order.expressions)


def _holds(cte: exp.CTE, select: exp.Expr) -> bool:
    node: exp.Expr | None = select
    while node is not None:
        if node is cte:
            return True
        node = node.parent
    return False


def _names(node: exp.Expr) -> set[str]:
    return {table.name.lower() for table in node.find_all(exp.Table) if not table.db}


def _takes_every_column(select: exp.Select) -> bool:
    """Whether a table that joins this SELECT would show up in its rows."""
    return any(isinstance(item.unalias(), (exp.Star, exp.Columns)) for item in select.expressions)


def _is_grouped(call: Call, select: exp.Select) -> bool:
    """Whether a call stands beside GROUP BY, over nothing but what that groups by."""
    group = select.args.get("group")
    part = _place(call).part
    if group is None or not group.expressions or part in ("where", "group"):
        return False
    node = call.node.parent
    while node is not None and node is not select:
        if isinstance(node, exp.AggFunc):
            return False
        node = node.parent
    # A name can be a column of the result or one of the table, and engines differ in which.
    by = [*group.expressions, *(_meant(item, select) for item in group.expressions)]
    names = {item.name.lower() for item in by if isinstance(item, exp.Column)}
    return call.text in by or all(
        column.name.lower() in names for column in call.text.find_all(exp.Column)
    )


def _meant(item: exp.Expr, select: exp.Select) -> exp.Expr:
    """What an item of GROUP BY stands for, when it is the number or name of a column."""
    number = _whole(item)
    if number is not None and 1 <= number <= len(select.expressions):
        return select.expressions[number - 1].unalias()
    if isinstance(item, exp.Column) and not item.table:
        for column in select.expressions:
            if isinstance(column, exp.Alias) and column.alias.lower() == item.name.lower():
                return column.this
    return item


def _group_by_number(select: exp.Select) -> None:
    """Let GROUP BY use the number of a column where it uses its new name."""
    group = select.args.get("group")
    for item in list(group.expressions) if group else ():
        meant = _meant(item, select)
        if meant is item or _whole(item) is not None:
            continue
        if isinstance(meant, exp.Column) and meant.name.lower() == item.name.lower():
            continue
        number = next(
            i for i, column in enumerate(select.expressions, 1) if column.unalias() is meant
        )
        item.replace(exp.Literal.number(number))


def _is_quoted(column: exp.Expr) -> bool:
    name = column.args.get("alias") if isinstance(column, exp.Alias) else column.this
    return isinstance(name, exp.Identifier) and bool(name.args.get("quoted"))


def _name_columns(query: exp.Query, dialect: str) -> None:
    """Name each column that is a call, because the call itself will be gone."""
    for select in query.find_all(exp.Select):
        taken = {item.output_name.lower() for item in select.expressions}
        for item in list(select.expressions):
            if isinstance(item, exp.Alias) or not has_call(item):
                continue
            call = next(calls_in(item))
            wanted = call.asked.function if call.node is item else item.sql(dialect=dialect)
            name, number = wanted, 2
            while name.lower() in taken:
                name, number = f"{wanted}_{number}", number + 1
            taken.add(name.lower())
            item.replace(exp.alias_(item.copy(), name, quoted=call.node is not item))


# -- building SQL ----------------------------------------------------------------------------


def _join(select: exp.Select, name: str, key: exp.Expr) -> None:
    for join in select.args.get("joins") or ():
        plain = ("on", "using", "side", "kind", "method")
        if not any(join.args.get(part) for part in plain):
            # After a comma, a later ON cannot see the tables before it.
            join.set("kind", "CROSS")
    around = [select.args.get("from_"), *(select.args.get("joins") or ())]
    for number, part in enumerate(around, start=1):
        # Some engines want a name for each part of a join, and none where there is no join.
        if part is not None and isinstance(part.this, exp.Subquery) and not part.this.alias:
            part.this.set("alias", exp.TableAlias(this=exp.to_identifier(f"phlo_part_{number}")))
    on = exp.EQ(this=exp.column(_KEY, table=name), expression=key)
    select.join(exp.to_table(name), on=on, join_type="left", copy=False)


def _as_text(text: exp.Expr) -> exp.Expr:
    return exp.cast(text.copy(), "varchar")


def _key(text: exp.Expr) -> exp.Expr:
    """A short name for a text, which the engine works out."""
    digest = exp.SHA2(this=_as_text(text), length=exp.Literal.number(256))
    return exp.Substring(
        this=digest, start=exp.Literal.number(1), length=exp.Literal.number(_KEY_LETTERS)
    )


def _by_key(found: Mapping[str, object]) -> dict[str, str]:
    by_key: dict[str, str] = {}
    rows = found["rows"]
    assert isinstance(rows, list)
    for row in rows:
        key, text = row[_KEY], row[_TEXT]
        if key is None or text is None:
            continue
        if by_key.setdefault(str(key), str(text)) != str(text):
            raise ReadOnlyQueryInvalid(
                "Two different texts got the same key, so phlo cannot tell their answers apart. "
                "Do a part of the rows at a time."
            )
    return by_key


def _literal(answer: str | None) -> exp.Expr:
    return exp.null() if answer is None else exp.Literal.string(answer.replace("\x00", ""))


def _whole(node: exp.Expr | None) -> int | None:
    return int(node.this) if isinstance(node, exp.Literal) and node.is_int else None


def _add_cte(query: exp.Query, cte: exp.CTE) -> None:
    around = query.args.get("with_")
    if around is None:
        query.set("with_", exp.With(expressions=[cte]))
    else:
        around.set("expressions", [cte, *around.expressions])


__all__ = ["MOST_TEXTS", "Answer", "Fetch", "put_in_answers"]
