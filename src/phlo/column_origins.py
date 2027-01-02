"""Which columns each column of a model is made from, read out of the model's SQL.

Names say little: a model can show ``email`` as ``contact``, or make a greeting out of
``first_name``. So the SQL itself is followed, through subqueries, ``WITH``, joins and
unions. ``select *`` is followed without knowing the columns behind it: whatever its
table has comes along under the same name.

A column counts as made from another when something of its values can be in it, also
when they only decide which value it gets, as in ``case when``. A count of rows, a test
for ``null``, and what a window is sorted or split by say nothing of a value, and do
not count.

Nothing here knows an engine or a transformation tool. SQL that cannot be followed
raises :class:`CannotFollow`, so that whoever asks can say so.
"""

from __future__ import annotations

from collections.abc import Iterable, Iterator, Mapping, Sequence
from dataclasses import dataclass, field
from functools import reduce

import sqlglot
from sqlglot import exp
from sqlglot.errors import SqlglotError

# Every column of a table, where a value is made from a whole row.
ALL = "*"


class CannotFollow(ValueError):
    """The SQL does not say which columns its result is made from."""


@dataclass(frozen=True, slots=True, order=True)
class Origin:
    """A column of a table, in lower case, or ``ALL`` of its columns."""

    table: str
    column: str


@dataclass(frozen=True, slots=True)
class ModelQuery:
    """The SQL behind one table, as its transformation tool would run it."""

    # ``schema.table``, or a name of its own for SQL that other models have in theirs.
    table: str
    # More than one where the tool picks at run time; empty when there is none to read.
    sql: tuple[str, ...]
    dialect: str
    # The tables it reads, as its tool says.
    reads: tuple[str, ...] = ()
    # Names in the SQL that are not already the ``schema.table`` they stand for.
    names: Mapping[str, str] = field(default_factory=dict)
    # Why there is no SQL to read.
    why: str | None = None
    # False when it makes no table.
    built: bool = True


@dataclass(frozen=True, slots=True)
class Through:
    """All columns of ``table`` under their own names, but for those in ``without``."""

    table: str
    without: frozenset[str] = frozenset()


@dataclass(frozen=True, slots=True)
class Made:
    """What the columns of a table or a query are made from. Names are in lower case."""

    columns: Mapping[str, frozenset[Origin]] = field(default_factory=dict)
    through: tuple[Through, ...] = ()
    # What each column is made from when the SQL gives them no names.
    each: frozenset[Origin] = frozenset()

    def of(self, column: str) -> frozenset[Origin]:
        """What ``column`` can be made from."""
        if column in self.columns:
            return self.columns[column]
        return self.each | {
            Origin(one.table, column) for one in self.through if column not in one.without
        }

    def may_have(self, column: str) -> bool:
        return (
            column in self.columns
            or bool(self.each)
            or any(column not in one.without for one in self.through)
        )

    def whole(self) -> frozenset[Origin]:
        """What a row of it is made from."""
        return frozenset().union(
            self.each, *self.columns.values(), (Origin(one.table, ALL) for one in self.through)
        )

    def without(self, names: frozenset[str]) -> Made:
        return Made(
            {name: origins for name, origins in self.columns.items() if name not in names},
            tuple(Through(one.table, one.without | names) for one in self.through),
            self.each,
        )

    def also(self, other: Made) -> Made:
        """Both, as the rows of a union have them."""
        names = dict.fromkeys([*self.columns, *other.columns])
        return Made(
            {name: self.of(name) | other.of(name) for name in names},
            tuple(dict.fromkeys([*self.through, *other.through])),
            self.each | other.each,
        )

    def renamed(self, names: Sequence[str]) -> Made:
        """With ``names`` for its columns, as in ``with people(id, mail) as (...)``."""
        if not names:
            return self
        if self.through or len(names) != len(self.columns):
            if self.columns or self.through:
                # Which column is which is not to be seen, so each can be any.
                whole = self.whole()
                return Made(dict.fromkeys(names, whole))
            return Made(dict.fromkeys(names, self.each))
        return Made(dict(zip(names, self.columns.values(), strict=True)))


def made_from(query: ModelQuery) -> Made:
    """What the columns of ``query``'s result are made from. Raises :class:`CannotFollow`."""
    if not query.sql:
        raise CannotFollow(query.why or "phlo cannot read its SQL")
    names = {name.lower(): table.lower() for name, table in query.names.items()}
    return reduce(Made.also, (_followed(sql, query.dialect, names) for sql in query.sql))


def _followed(sql: str, dialect: str, names: Mapping[str, str]) -> Made:
    try:
        statements = [one for one in sqlglot.parse(sql, read=dialect) if one is not None]
    except (SqlglotError, RecursionError) as exc:
        raise CannotFollow("phlo cannot read its SQL") from exc
    if len(statements) != 1 or not isinstance(statements[0], exp.Query):
        raise CannotFollow("its SQL is not one query")
    try:
        return _Reader(names).query(statements[0], {}, {})
    except RecursionError as exc:
        raise CannotFollow("its SQL nests too deeply") from exc


_Sources = Mapping[str, Made]


class _Reader:
    """Goes through one statement, from the inside out."""

    def __init__(self, names: Mapping[str, str]) -> None:
        self._names = names

    def query(self, query: exp.Expr, ctes: _Sources, outer: _Sources) -> Made:
        """What the columns of ``query`` are made from.

        ``outer`` are the tables around it, which a subquery can use too.
        """
        ctes = self._with(query, ctes, outer)
        if isinstance(query, exp.Subquery | exp.Paren):
            if query.args.get("pivots"):
                raise CannotFollow("it uses PIVOT or UNPIVOT")
            return self.query(query.this, ctes, outer)
        if isinstance(query, exp.SetOperation):
            left = self.query(query.left, ctes, outer)
            right = self.query(query.right, ctes, outer)
            if not query.args.get("by_name") and list(left.columns) != list(right.columns):
                if left.through or right.through or len(left.columns) != len(right.columns):
                    raise CannotFollow("it puts tables together whose columns it does not all name")
                right = right.renamed(list(left.columns))
            return left.also(right)
        if isinstance(query, exp.Select):
            return self._select(query, ctes, outer)
        if isinstance(query, exp.Table):
            return self._table(query, ctes, outer, {})
        if isinstance(query, exp.Values):
            return Made()
        raise CannotFollow(f"phlo does not know {query.key.upper()} in it")

    def _with(self, query: exp.Expr, ctes: _Sources, outer: _Sources) -> _Sources:
        found = query.args.get("with_") or query.args.get("with")
        if found is None:
            return ctes
        here = dict(ctes)
        for cte in found.expressions:
            name = cte.alias.lower()
            columns = [column.lower() for column in cte.alias_column_names]
            if found.recursive:
                # It reads itself: what it is made from shows after the first time around.
                here[name] = Made()
                for _ in range(3):
                    here[name] = self.query(cte.this, here, outer).renamed(columns)
            else:
                here[name] = self.query(cte.this, here, outer).renamed(columns)
        return here

    # -- where rows come from ------------------------------------------------------------------

    def _table(self, source: exp.Expr, ctes: _Sources, outer: _Sources, before: _Sources) -> Made:
        """What ``source`` in FROM or JOIN brings. ``before`` are the ones in front of it."""
        if source.args.get("pivots"):
            raise CannotFollow("it uses PIVOT or UNPIVOT")
        columns = [name.lower() for name in source.alias_column_names]
        around = {**outer, **before}
        if isinstance(source, exp.Table) and isinstance(source.this, exp.Identifier):
            name = source.name.lower()
            if not source.db and name in ctes:
                return ctes[name].renamed(columns)
            written = f"{source.db.lower()}.{name}" if source.db else name
            return Made(through=(Through(self._names.get(written, written)),)).renamed(columns)
        if isinstance(source, exp.Subquery) or (
            isinstance(source, exp.Lateral) and isinstance(source.this, exp.Subquery)
        ):
            return self.query(source.this, ctes, around).renamed(columns)
        # A function that gives rows, such as UNNEST: each value comes out of its arguments.
        alias = source.args.get("alias")
        made = self._origins(
            [
                value
                for key, part in source.args.items()
                if key != "alias"
                for value in (part if isinstance(part, list) else [part])
                if isinstance(value, exp.Expr) and value is not alias
            ],
            ctes,
            around,
            {},
        )
        if columns:
            return Made(dict.fromkeys(columns, made), each=made)
        # In some dialects the one name is that of the column.
        return Made({source.alias.lower(): made} if source.alias else {}, each=made)

    def _sources(self, select: exp.Select, ctes: _Sources, outer: _Sources) -> dict[str, Made]:
        found: dict[str, Made] = {}
        first = select.args.get("from_") or select.args.get("from")
        listed = [first.this] if first is not None else []
        pending = [*listed, *(select.args.get("joins") or ()), *(select.args.get("laterals") or ())]
        while pending:
            one = pending.pop(0)
            source = one.this if isinstance(one, exp.Join) else one
            name = (source.alias_or_name or f"#{len(found)}").lower()
            inner = source.args.get("joins") or ()
            if isinstance(source, exp.Paren) or (
                isinstance(source, exp.Subquery) and isinstance(source.this, exp.Table)
            ):
                # Joins between brackets.
                pending[:0] = [source.this, *inner]
                continue
            found[name] = self._table(source, ctes, outer, found)
            pending[:0] = inner
        return found

    # -- what is selected ----------------------------------------------------------------------

    def _select(self, select: exp.Select, ctes: _Sources, outer: _Sources) -> Made:
        sources = self._sources(select, ctes, outer)
        columns: dict[str, frozenset[Origin]] = {}
        through: list[Through] = []
        each: frozenset[Origin] = frozenset()
        around = {**{name: one for name, one in outer.items() if name not in sources}}
        for item in select.expressions:
            if (star := _star(item)) is not None:
                for made in self._starred(item, sources, around):
                    kept = self._changed(star, made, ctes, sources)
                    for name, origins in kept.columns.items():
                        columns[name] = columns.get(name, frozenset()) | origins
                    through += kept.through
                    each |= kept.each
                continue
            if isinstance(item, exp.Aliases) or item.find(exp.Columns):
                raise CannotFollow("one expression in it makes several columns")
            value = item.unalias()
            origins = self._origins([value], ctes, {**around, **sources}, columns, here=sources)
            name = (item.alias_or_name or item.sql()).lower()
            columns[name] = columns.get(name, frozenset()) | origins
        return Made(columns, tuple(dict.fromkeys(through)), each)

    def _starred(self, item: exp.Expr, sources: _Sources, outer: _Sources) -> Iterable[Made]:
        """The tables that ``*`` or ``t.*`` is about."""
        if not isinstance(item, exp.Column):
            return sources.values()
        name = item.table.lower()
        found = sources.get(name) or outer.get(name)
        if found is None:
            raise CannotFollow(f"phlo cannot tell what {item.sql()} is")
        return [found]

    def _changed(self, star: exp.Star, made: Made, ctes: _Sources, sources: _Sources) -> Made:
        """``made`` without what EXCEPT, REPLACE and RENAME of a star take out or change."""
        left_out = {
            one.name.lower() for one in [*_listed(star, "except_"), *_listed(star, "except")]
        }
        changed: dict[str, frozenset[Origin]] = {}
        for one in _listed(star, "rename"):
            old = one.this.name.lower()
            if made.may_have(old):
                changed[one.alias.lower()] = made.of(old)
            left_out.add(old)
        for one in _listed(star, "replace"):
            name = one.alias.lower()
            if made.may_have(name):
                changed[name] = self._origins([one.this], ctes, sources, {})
            left_out.add(name)
        kept = made.without(frozenset(left_out)) if left_out else made
        return Made({**kept.columns, **changed}, kept.through, kept.each)

    # -- what a value is made from -------------------------------------------------------------

    def _origins(
        self,
        values: Iterable[exp.Expr],
        ctes: _Sources,
        sources: _Sources,
        earlier: Mapping[str, frozenset[Origin]],
        *,
        here: _Sources | None = None,
    ) -> frozenset[Origin]:
        """``earlier`` are the columns in front of this one, which some engines let it use."""
        found: set[Origin] = set()
        pending = list(values)
        while pending:
            value = pending.pop()
            if isinstance(value, exp.Star):
                found = found.union(*(one.whole() for one in sources.values()))
            elif isinstance(value, exp.Column):
                found |= self._column(value, sources, earlier, sources if here is None else here)
            elif isinstance(value, exp.Query):
                found |= self.query(value, ctes, sources).whole()
            elif not _says_nothing(value):
                pending += _parts(value)
        return frozenset(found)

    def _column(
        self,
        column: exp.Column,
        sources: _Sources,
        earlier: Mapping[str, frozenset[Origin]],
        here: _Sources,
    ) -> frozenset[Origin]:
        if isinstance(column.this, exp.Star):
            return sources.get(column.table.lower(), Made()).whole()
        written = [part.name.lower() for part in column.parts]
        # In `address.street`, either part can be the column.
        for at in range(len(written) - 2, -1, -1):
            if written[at] in sources:
                return sources[written[at]].of(written[at + 1])
        name = written[0]
        named = [one.columns[name] for one in here.values() if name in one.columns]
        if named:
            return frozenset().union(*named)
        found = frozenset().union(
            *(one.of(name) for one in here.values() if one.may_have(name)),
            earlier.get(name, frozenset()),
        )
        if name in sources:
            # The name of a table by itself stands for its whole row.
            return found | sources[name].whole()
        if found:
            return found
        return frozenset().union(*(one.of(name) for one in sources.values() if one.may_have(name)))


def _star(item: exp.Expr) -> exp.Star | None:
    if isinstance(item, exp.Star):
        return item
    return item.this if isinstance(item, exp.Column) and isinstance(item.this, exp.Star) else None


def _listed(star: exp.Star, key: str) -> list[exp.Expr]:
    value = star.args.get(key)
    return value if isinstance(value, list) else [value] if value is not None else []


def _says_nothing(value: exp.Expr) -> bool:
    """Whether the result is the same whatever the values are, but for how many there are."""
    if isinstance(value, exp.Count | exp.CountIf | exp.ApproxDistinct):
        return True
    return isinstance(value, exp.Is) and isinstance(value.expression, exp.Null)


def _parts(value: exp.Expr) -> Iterator[exp.Expr]:
    # The rows that a window looks at, and their order, are no part of the value.
    if isinstance(value, exp.Window):
        yield value.this
        return
    yield from value.iter_expressions()
