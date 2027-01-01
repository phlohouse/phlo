"""Check, and where it is safe rewrite, SQL written for one engine for another.

A transform written for one SQL engine (a dbt project built on Snowflake, a
model first run on the local DuckDB stack) often has to run on another: the
lakehouse's query engine. This module knows no phlo engine. It works on
sqlglot dialect names, so any engine whose dialect sqlglot reads can be a
source or a target.

``check_sql`` reads each statement the way the source dialect does and the way
the target does, and reports a statement when the two readings differ, when
the target cannot read it at all, or when it uses syntax the target lacks or
reads differently (``::`` casts, ``SELECT * EXCLUDE``, ``GROUP BY ALL``,
three-part table names). ``known`` names functions the target engine is known
to have under the name written (an engine can list its own), which keeps an
alias sqlglot writes another way from being reported. ``port_sql`` rewrites a statement in the target's
form, and returns no rewrite when the result would not be checked clean on
the target: a rewrite is either right or not made.

dbt model files are handled as written: ``{{ ... }}`` expressions are kept
through a rewrite as placeholders and put back unchanged. A file with
``{% ... %}`` blocks (``is_incremental()`` branches, loops) is checked with the
blocks removed but never rewritten, because a block's position in the SQL does
not survive a rewrite. Macros that expand to engine-specific SQL are only seen
in compiled SQL.
"""

from __future__ import annotations

import ast
import logging
import re
from collections import Counter
from collections.abc import Callable, Collection, Generator, Iterable, Mapping, Sequence
from contextlib import contextmanager, suppress
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import sqlglot
from sqlglot import ErrorLevel, exp
from sqlglot.errors import ParseError, SqlglotError, UnsupportedError
from sqlglot.tokens import Token, TokenType

from phlo.sql_function_names import FUNCTIONS

__all__ = [
    "PortResult",
    "PortabilityIssue",
    "check_paths",
    "check_sql",
    "dialect_for_adapter",
    "port_sql",
    "strip_jinja",
    "validate_dialect",
]


@dataclass(frozen=True, slots=True)
class PortabilityIssue:
    """One statement that does not run the same way on the target engine.

    ``certain`` is False when only the types of its columns, which the SQL does
    not say, decide whether it does. ``stays`` is True when the target's form of
    the SQL has the same problem, so a rewrite does not solve it.
    """

    source: str
    statement: int
    reason: str
    target_reading: str | None = None
    certain: bool = True
    stays: bool = False


@dataclass(frozen=True, slots=True)
class PortResult:
    """The outcome of porting one SQL file.

    ``sql`` is the rewritten text, or ``None`` when the file was left as it is:
    either it already runs unchanged (``issues`` empty) or it needs a hand
    rewrite (``issues`` says why, with the target form where there is one).
    """

    sql: str | None
    issues: list[PortabilityIssue]

    @property
    def changed(self) -> bool:
        """Whether the file was rewritten."""
        return self.sql is not None


# Facts about SQL dialects (sqlglot names), not about phlo engines.
_DCOLON_CAST = frozenset(
    {
        "clickhouse",
        "databricks",
        "duckdb",
        "materialize",
        "postgres",
        "redshift",
        "risingwave",
        "snowflake",
        "spark",
    }
)
_STAR_MODIFIERS = frozenset(
    {"bigquery", "clickhouse", "databricks", "duckdb", "snowflake", "spark"}
)
_GROUP_BY_ALL = frozenset({"bigquery", "clickhouse", "databricks", "duckdb", "snowflake", "spark"})
# Dialects whose CAST(text AS DATE) also takes a timestamp string
# ('2026-01-02 10:00:00'); others, Trino among them, accept only a date.
_LENIENT_DATE_CAST = frozenset({"duckdb", "postgres", "redshift", "snowflake"})
# Dialects where a bare TIMESTAMP keeps milliseconds, not microseconds.
_MILLISECOND_TIMESTAMP = frozenset({"trino"})
# Functions an engine takes under this name too, with the same meaning, where
# sqlglot writes only the other one. Taken from each engine's own function list.
_ALSO_NAMED = {
    "duckdb": frozenset(
        [
            "ARBITRARY",
            "ARRAY_DISTINCT",
            "CEILING",
            "CHAR_LENGTH",
            "CHARACTER_LENGTH",
            "LOG10",
            "LOG2",
            "MAX_BY",
            "MIN_BY",
            "MOD",
            "POW",
            "SPLIT",
            "SUBSTR",
            "VAR_SAMP",
            "WEEK",
        ]
    ),
    "trino": frozenset(["CEILING", "LOG10", "LOG2", "MOD", "POW", "SUBSTRING", "VAR_SAMP"]),
}
_QUALIFY = frozenset({"bigquery", "clickhouse", "databricks", "duckdb", "redshift", "snowflake"})
# Operators and words that Trino's own parser refuses and sqlglot reads in every dialect.
_NO_SUCH_TOKENS = {
    "trino": {
        TokenType.AMP: "&",
        TokenType.CARET: "^",
        TokenType.GLOB: "GLOB",
        TokenType.ILIKE: "ILIKE",
        TokenType.L_BRACE: "{...}",
        TokenType.PIPE: "|",
        TokenType.SIMILAR_TO: "SIMILAR TO",
        TokenType.TILDE: "~",
    }
}
# Functions that both engines have and that do not always do the same, or for
# which sqlglot writes one that does not.
_DIFFERENT_FUNCTIONS = {
    ("duckdb", "trino"): {
        "CONTAINS": (
            False,
            "finds text in DuckDB and only list items on Trino; for text, write STRPOS(a, b) > 0",
        ),
        "EPOCH_MS": (True, "takes a time; on Trino, write TO_UNIXTIME(x) * 1000"),
        "LAST": (
            True,
            "has no equivalent on Trino; write MAX_BY(x, the column that says the order)",
        ),
        "REGEXP_EXTRACT": (False, "gives '' without a match in DuckDB and NULL on Trino"),
        "REPEAT": (
            False,
            "repeats text in DuckDB and makes a list on Trino; for text, write ARRAY_JOIN(REPEAT(x, n), '')",
        ),
        "SKEWNESS": (True, "is corrected for the size of the sample in DuckDB and not on Trino"),
        "SPLIT_PART": (False, "gives '' for a part that is not there in DuckDB and NULL on Trino"),
    }
}
# dbt adapters whose sqlglot dialect has another name.
_ADAPTER_DIALECTS = {
    "fabric": "tsql",
    "glue": "spark",
    "sqlserver": "tsql",
    "synapse": "tsql",
}
# What an incremental model with a unique_key and no incremental_strategy does
# on each dbt adapter, and the strategies each adapter offers.
_DEFAULT_INCREMENTAL = {
    "bigquery": "merge",
    "clickhouse": "legacy",
    "databricks": "merge",
    "duckdb": "delete+insert",
    "postgres": "delete+insert",
    "redshift": "delete+insert",
    "snowflake": "merge",
    "spark": "append",
    "trino": "append",
}
_INCREMENTAL_STRATEGIES = {
    "bigquery": {"merge", "insert_overwrite", "microbatch"},
    "clickhouse": {"legacy", "append", "delete+insert", "insert_overwrite", "microbatch"},
    "databricks": {"append", "merge", "insert_overwrite", "replace_where", "microbatch"},
    "duckdb": {"append", "delete+insert", "merge", "microbatch"},
    "postgres": {"append", "delete+insert", "merge", "microbatch"},
    "redshift": {"append", "delete+insert", "merge", "microbatch"},
    "snowflake": {"append", "delete+insert", "merge", "insert_overwrite", "microbatch"},
    "spark": {"append", "merge", "insert_overwrite", "microbatch"},
    "trino": {"append", "delete+insert", "merge", "microbatch"},
}

_JINJA_COMMENT = re.compile(r"\{#.*?#\}", re.DOTALL)
_JINJA_TAG = re.compile(r"\{%.*?%\}", re.DOTALL)
_JINJA_CONFIG_START = re.compile(r"\{\{-?\s*config\s*\(")
_JINJA_CONFIG_END = re.compile(r"\s*-?\}\}")
_JINJA_RELATION = re.compile(r"\{\{-?\s*(?:(?:ref|source)\s*\(.*?\)|this)\s*-?\}\}", re.DOTALL)
_JINJA_EXPRESSION = re.compile(r"\{\{.*?\}\}", re.DOTALL)
_JINJA_KEPT = re.compile(rf"{_JINJA_COMMENT.pattern}|{_JINJA_EXPRESSION.pattern}", re.DOTALL)
_PLACEHOLDER = "phlo_jinja_{}_"
_COMMENT_PLACEHOLDER = "/* phlo_comment_{}_ */"
_PLACEHOLDER_RE = re.compile(r"/\* phlo_comment_(\d+)_ \*/|\bphlo_jinja_(\d+)_\b")
_STRATEGY = re.compile(r"\bincremental_strategy\s*=\s*(?:'([^']*)'|\"([^\"]*)\"|\S)")
_MATERIALIZED = re.compile(r"\bmaterialized\s*=\s*['\"]([^'\"]+)['\"]")
_UNIQUE_KEY = re.compile(r"\bunique_key\s*=")


_DISPLAY = {
    "bigquery": "BigQuery",
    "clickhouse": "ClickHouse",
    "databricks": "Databricks",
    "duckdb": "DuckDB",
    "postgres": "Postgres",
    "redshift": "Redshift",
    "snowflake": "Snowflake",
    "spark": "Spark",
    "trino": "Trino",
    "tsql": "SQL Server",
}


def display_name(dialect: str) -> str:
    """How a dialect is named in messages (``duckdb`` is DuckDB)."""
    return _DISPLAY.get(dialect, dialect)


def dialect_for_adapter(adapter: str) -> str:
    """Return the sqlglot dialect of a dbt adapter or engine name."""
    name = adapter.strip().lower()
    return _ADAPTER_DIALECTS.get(name, name)


def validate_dialect(name: str) -> str:
    """Return ``name`` as a dialect sqlglot knows, or raise ``ValueError``."""
    dialect = dialect_for_adapter(name)
    try:
        sqlglot.Dialect.get_or_raise(dialect)
    except ValueError as exc:
        raise ValueError(f"{name!r} is not a SQL dialect phlo can read") from exc
    return dialect


def config_call_spans(sql: str) -> list[tuple[int, int]]:
    """Where each dbt ``{{ config(...) }}`` call starts and ends in ``sql``.

    Parentheses and quotes are balanced, so a value that holds Jinja of its
    own (``post_hook="delete from {{ ref('log') }}"``) stays inside its call.
    A call inside a ``{# #}`` comment is none.
    """
    spans: list[tuple[int, int]] = []
    comments = [comment.span() for comment in _JINJA_COMMENT.finditer(sql)]
    position = 0
    while match := _JINJA_CONFIG_START.search(sql, position):
        commented = next((end for start, end in comments if start < match.start() < end), None)
        if commented is not None:
            position = commented
            continue
        depth, quote, index = 1, "", match.end()
        while index < len(sql) and depth:
            char = sql[index]
            if quote:
                if char == "\\":
                    index += 1
                elif char == quote:
                    quote = ""
            elif char in "'\"":
                quote = char
            elif char in "([{":
                depth += 1
            elif char in ")]}":
                depth -= 1
            index += 1
        end = _JINJA_CONFIG_END.match(sql, index) if not depth else None
        if end is None:
            position = match.end()
            continue
        spans.append((match.start(), end.end()))
        position = end.end()
    return spans


def config_calls(sql: str) -> list[str]:
    """Text of each dbt ``{{ config(...) }}`` call in ``sql``."""
    return [sql[start:end] for start, end in config_call_spans(sql)]


def replace_config_calls(sql: str, replace: Callable[[str], str]) -> str:
    """Return ``sql`` with each ``{{ config(...) }}`` call swapped for ``replace(call)``."""
    for start, end in reversed(config_call_spans(sql)):
        sql = sql[:start] + replace(sql[start:end]) + sql[end:]
    return sql


def config_arguments(call: str) -> tuple[int, list[tuple[int, int, str, str]]]:
    """List the keyword arguments of a dbt config call as (start, end, key, value) spans.

    Spans index into ``call``; commas inside quotes, brackets or nested calls
    (``env_var('X')``) do not split an argument. Returns the index just past
    the opening parenthesis too, or -1 when the call has none.
    """
    opening = call.find("(")
    if opening < 0:
        return -1, []
    spans: list[tuple[int, int]] = []
    depth, quote, start = 0, "", opening + 1
    for index in range(opening + 1, len(call)):
        char = call[index]
        if quote:
            quote = "" if char == quote and call[index - 1] != "\\" else quote
        elif char in "'\"":
            quote = char
        elif char in "([{":
            depth += 1
        elif char in ")]}" and depth:
            depth -= 1
        elif char == ")" or (char == "," and not depth):
            spans.append((start, index))
            start = index + 1
            if char == ")":
                break
    arguments = []
    for first, last in spans:
        text = call[first:last]
        key, equals, value = text.partition("=")
        if not equals or not key.strip().isidentifier():
            continue
        lead = len(text) - len(text.lstrip())
        trail = len(text.rstrip())
        arguments.append((first + lead, first + trail, key.strip(), value.strip()))
    return opening + 1, arguments


_HOOK_ARGS = frozenset({"pre_hook", "post_hook"})


def _hook_sql(value: str) -> list[str]:
    """SQL strings written as a literal hook value; Jinja expressions are left out."""
    try:
        parsed = ast.literal_eval(value)
    except (ValueError, SyntaxError):
        # Jinja spells the constants in lower case; only the check reads this copy.
        jinja = {"true": "True", "false": "False", "none": "None"}
        python = re.sub(r"\b(true|false|none)\b", lambda m: jinja[m.group(1)], value)
        try:
            parsed = ast.literal_eval(python)
        except (ValueError, SyntaxError):
            return []
    return _hook_entries(parsed)


def _hook_entries(value: Any) -> list[str]:
    """Hook SQL from a string, a ``{"sql": ...}`` entry, or a list of either."""
    if isinstance(value, str):
        return [value]
    if isinstance(value, (list, tuple)):
        return [statement for item in value for statement in _hook_entries(item)]
    if isinstance(value, dict) and isinstance(value.get("sql"), str):
        return [value["sql"]]
    return []


def _config_hook_issues(sql: str, *, read: str, write: str, source: str) -> list[PortabilityIssue]:
    """Hooks set in the file's ``config()`` calls that would not run on ``write``."""
    issues: list[PortabilityIssue] = []
    for call in config_calls(sql):
        for _, _, key, value in config_arguments(call)[1]:
            if key in _HOOK_ARGS:
                for statement in _hook_sql(value):
                    issues.extend(
                        check_sql(statement, read=read, write=write, source=f"{source} ({key})")
                    )
    return issues


def incremental_settings(configs: Iterable[str]) -> dict[str, Any]:
    """The materialization, unique key and strategy that ``config()`` calls set, in order."""
    found: dict[str, Any] = {}
    for config in configs:
        if materialized := _MATERIALIZED.search(config):
            found["materialized"] = materialized.group(1)
        if _UNIQUE_KEY.search(config):
            found["unique_key"] = True
        if strategy := _STRATEGY.search(config):
            found["incremental_strategy"] = strategy.group(1) or strategy.group(2) or "<expr>"
    return found


def _needs_strategy(settings: Mapping[str, Any], read: str, write: str) -> str | None:
    """The source adapter's strategy when the target would merge differently, else None."""
    before, after = _DEFAULT_INCREMENTAL.get(read), _DEFAULT_INCREMENTAL.get(write)
    if before is None or after is None or before == after:
        return None
    if settings.get("materialized") != "incremental" or not settings.get("unique_key"):
        return None
    return None if settings.get("incremental_strategy") else before


def strip_jinja(sql: str) -> str:
    """Replace dbt Jinja with plain SQL placeholders, keeping line numbers."""

    def blank(match: re.Match[str]) -> str:
        return "\n" * match.group(0).count("\n")

    sql = _JINJA_COMMENT.sub(blank, sql)
    sql = _JINJA_TAG.sub(blank, sql)
    sql = replace_config_calls(sql, lambda call: "\n" * call.count("\n"))
    sql = _JINJA_RELATION.sub("phlo_relation", sql)
    return _JINJA_EXPRESSION.sub("NULL", sql)


def _has_jinja(sql: str) -> bool:
    return "{{" in sql or "{%" in sql or "{#" in sql


def _render(tree: exp.Expr, dialect: str, *, pretty: bool = False) -> str:
    return tree.sql(dialect=dialect, unsupported_level=ErrorLevel.RAISE, pretty=pretty)


# sqlglot writes a quote in a string as \' for engines that read both \' and ''.
_ESCAPED_QUOTE = re.compile(r"(?<!\\)((?:\\\\)*)\\'")


def _shown(sql: str) -> str:
    """The target form as shown to people: placeholders read as the dbt call they stand for."""
    return sql.replace("phlo_relation", "{{ ref(...) }}")


def _dcolon_statements(sql: str, read: str) -> set[int]:
    """Return the 1-based statements whose source text uses ``::`` casts."""
    found: set[int] = set()
    statement = 1
    for token in sqlglot.tokenize(sql, read=read):
        if token.token_type == TokenType.SEMICOLON:
            statement += 1
        elif token.token_type == TokenType.DCOLON:
            found.add(statement)
    return found


_STAR_MODIFIER_WORDS = frozenset({"EXCLUDE", "EXCEPT", "REPLACE", "RENAME", "ILIKE", "LIKE"})


# left(x, 1) and right(x, 1) are calls although both words are join keywords.
_CALLABLE_TOKENS = frozenset({TokenType.VAR, TokenType.LEFT, TokenType.RIGHT})


def _called_names(sql: str, read: str) -> dict[int, set[str]]:
    """Names called as functions in each 1-based statement, as written."""
    found: dict[int, set[str]] = {}
    statement = 1
    tokens = sqlglot.tokenize(sql, read=read)
    if not tokens:
        return found
    previous: list[Any] = [None, *tokens[:-1]]
    for token, following, before in zip(tokens, [*tokens[1:], None], previous, strict=True):
        if (
            before is not None
            and before.token_type == TokenType.STAR
            and token.text.upper() in _STAR_MODIFIER_WORDS
        ):
            continue  # * EXCLUDE (...) and friends are syntax, not calls
        if token.token_type == TokenType.SEMICOLON:
            statement += 1
        elif (
            (token.token_type in _CALLABLE_TOKENS or token.text.upper() in FUNCTIONS.get(read, ()))
            and following is not None
            and following.token_type == TokenType.L_PAREN
        ):
            name = token.text.upper()
            if name.isidentifier():
                found.setdefault(statement, set()).add(name)
    return found


def _token_issues(sql: str, read: str, write: str) -> dict[int, list[str]]:
    """Why each 1-based statement does not parse on ``write`` although sqlglot reads it."""
    lacking = _NO_SUCH_TOKENS.get(write)
    found: dict[int, list[str]] = {}
    if lacking is None:
        return found
    statement = 1
    opens = True
    tokens = sqlglot.tokenize(sql, read=read)
    for index, token in enumerate(tokens):
        following = tokens[index + 1] if index + 1 < len(tokens) else None
        last = tokens[index + 2] if index + 2 < len(tokens) else None
        word = token.text.upper()
        reason = None
        if token.token_type in lacking:
            reason = f"uses {lacking[token.token_type]}, which {display_name(write)} does not have"
        elif token.token_type == TokenType.FROM and opens:
            reason = f"starts with FROM; {display_name(write)} needs SELECT first"
        elif following is None:
            pass
        elif token.token_type == TokenType.INTERVAL and (
            following.token_type in {TokenType.NUMBER, TokenType.L_PAREN}
            or (following.token_type == TokenType.STRING and not _WHOLE.match(following.text))
        ):
            reason = f"{display_name(write)} reads an interval only as INTERVAL '1' DAY"
        elif token.token_type == TokenType.LIMIT and _offset_follows(tokens[index:]):
            reason = f"{display_name(write)} needs OFFSET before LIMIT"
        elif (
            word in {"IGNORE", "RESPECT"}
            and following.text.upper() == "NULLS"
            and last is not None
            and last.token_type == TokenType.R_PAREN
        ):
            reason = f"{display_name(write)} needs {word} NULLS after the parentheses"
        if reason and reason not in found.setdefault(statement, []):
            found[statement].append(reason)
        opens = token.token_type == TokenType.SEMICOLON
        statement += opens
    return found


_WHOLE = re.compile(r"^[+-]?\d+$")


def _offset_follows(tokens: Sequence[Token]) -> bool:
    """Whether an OFFSET comes after the LIMIT that ``tokens`` start with, in the same query."""
    depth = 0
    for token in tokens:
        depth += {TokenType.L_PAREN: 1, TokenType.R_PAREN: -1}.get(token.token_type, 0)
        if depth < 0 or token.token_type == TokenType.SEMICOLON:
            return False
        if depth == 0 and token.token_type == TokenType.OFFSET:
            return True
    return False


def _unknown_functions(sql: str, read: str, write: str) -> list[str]:
    """Functions called in ``sql``, written for ``write``, that it lacks.

    A name that neither engine has is one of the project's own, such as a macro.
    """
    if write not in FUNCTIONS:
        return []
    called = _called_names(sql, write).get(1, set())
    return sorted((called & (FUNCTIONS.get(read, frozenset()) | _MADE_UP)) - FUNCTIONS[write])


# Names that sqlglot writes for an engine that has no such function.
_MADE_UP = frozenset(
    {"DATE_BIN", "DATE_FROM_PARTS", "PERCENTILE_CONT", "PERCENTILE_DISC", "TIMESTAMP_FROM_PARTS"}
)


def _reused_aliases(tree: exp.Expr) -> list[str]:
    """Names that a SELECT gives and then reads itself, outside its ORDER BY."""
    found: dict[str, None] = {}
    for select in tree.find_all(exp.Select):
        given: dict[str, exp.Expr] = {}
        for column in select.expressions:
            _find_reuse(column.unalias(), given, found, select)
            if isinstance(column, exp.Alias):
                given[column.alias.lower()] = column
        for key in ("where", "group", "having", "qualify"):
            if (part := select.args.get(key)) is not None:
                _find_reuse(part, given, found, select)
    return list(found)


def _find_reuse(
    part: exp.Expr, given: Mapping[str, exp.Expr], found: dict[str, None], select: exp.Select
) -> None:
    for column in part.find_all(exp.Column):
        alias = given.get(column.name.lower())
        if alias is None or column.table or column.find_ancestor(exp.Select) is not select:
            continue
        # upper(name) AS name: a later name is the column of the table.
        if column.name.lower() not in {use.name.lower() for use in alias.find_all(exp.Column)}:
            found[column.name] = None


def _syntax_issues(tree: exp.Expr, write: str, catalogs: Collection[str] = ()) -> list[str]:
    """Syntax in ``tree`` that ``write`` lacks or reads differently."""
    reasons: list[str] = []
    if write not in _STAR_MODIFIERS:
        for star in tree.find_all(exp.Star):
            if any(star.args.get(key) for key in ("except", "except_", "replace", "rename")):
                reasons.append(
                    f"uses SELECT * EXCLUDE/EXCEPT/REPLACE, which {display_name(write)} does not have; "
                    "list the columns"
                )
                break
    if write not in _GROUP_BY_ALL:
        for group in tree.find_all(exp.Group):
            if group.args.get("all"):
                reasons.append(
                    f"uses GROUP BY ALL, which {display_name(write)} does not have or reads differently; "
                    "list the grouping columns"
                )
                break
    if write in _MILLISECOND_TIMESTAMP and _bare_timestamp_columns(tree):
        reasons.append(
            f"makes a column with CAST(x AS TIMESTAMP), which keeps only milliseconds on "
            f"{display_name(write)} and which Iceberg tables and views refuse; "
            "write TIMESTAMP(6), which both run"
        )
    if write in _NO_SUCH_TOKENS:
        reasons.extend(
            f"uses {what}, which {display_name(write)} does not have"
            for what, there in (
                ("a list slice such as x[1:2]", tree.find(exp.Slice) is not None),
                ("a list comprehension", tree.find(exp.Comprehension) is not None),
                ("LIMIT with a percentage", tree.find(exp.LimitOptions) is not None),
                (
                    "DISTINCT ON",
                    any(d.args.get("on") is not None for d in tree.find_all(exp.Distinct)),
                ),
                ("USING SAMPLE", tree.find(exp.TableSample) is not None),
                (
                    "ORDER BY ALL",
                    any(
                        ordered.this.name.upper() == "ALL" and not ordered.this.args.get("quoted")
                        for ordered in tree.find_all(exp.Ordered)
                    ),
                ),
                (
                    "SEMI, ANTI, ASOF or POSITIONAL joins",
                    any(
                        str(join.args.get(key) or "").upper()
                        in {"SEMI", "ANTI", "ASOF", "POSITIONAL"}
                        for join in tree.find_all(exp.Join)
                        for key in ("kind", "method")
                    ),
                ),
                (
                    "= ANY with a list",
                    any(
                        not isinstance(some.this.unnest(), exp.Query)
                        for some in tree.find_all(exp.Any)
                    ),
                ),
            )
            if there
        )
    for to_char in tree.find_all(exp.ToChar):
        # ast-grep-ignore: no-tool-name-check, reason: an SQL dialect, not a tool
        if to_char.args.get("format") is not None and write not in {"snowflake", "oracle"}:
            reasons.append(
                "formats a value with a TO_CHAR pattern; rewrite it with the target's "
                "date or number formatting function"
            )
            break
    for table in tree.find_all(exp.Table):
        if table.catalog and table.catalog not in catalogs:
            reasons.append(
                f"names a database directly ({table.sql()}); "
                "use source() or ref() so the lakehouse catalogue is used"
            )
            break
    return reasons


_TIMESTAMP_TYPES = (
    exp.DataType.Type.TIMESTAMP,
    exp.DataType.Type.TIMESTAMPNTZ,
    exp.DataType.Type.TIMESTAMPLTZ,
    exp.DataType.Type.TIMESTAMPTZ,
)


def _bare_timestamp_columns(tree: exp.Expr) -> list[exp.Cast]:
    """Casts to TIMESTAMP without a precision whose value is a selected column."""
    return [
        cast
        for select in tree.find_all(exp.Select)
        for cast in (column.unalias() for column in select.expressions)
        if isinstance(cast, exp.Cast)
        and cast.to.is_type(*_TIMESTAMP_TYPES)
        and not cast.to.expressions
        and not cast.this.is_string
    ]


def _keep_microseconds(tree: exp.Expr, write: str) -> None:
    """Spell out microseconds in stored timestamps, in place, where ``write`` needs it."""
    if write in _MILLISECOND_TIMESTAMP:
        for cast in _bare_timestamp_columns(tree):
            cast.to.set("expressions", [exp.DataTypeParam(this=exp.Literal.number(6))])


def _config_issues(
    sql: str, source: str, read: str, write: str, inherited: Mapping[str, Any]
) -> list[PortabilityIssue]:
    """Flag dbt configs whose behaviour differs between the two adapters.

    ``inherited`` holds settings from outside the file (dbt_project.yml and
    properties files); the file's own ``config()`` calls win over them.
    """
    settings = {**inherited, **incremental_settings(config_calls(sql))}
    supported = _INCREMENTAL_STRATEGIES.get(write, set())
    strategy = settings.get("incremental_strategy")
    if (
        settings.get("materialized") == "incremental"
        and strategy not in (None, "<expr>")
        and supported
        and strategy not in supported
    ):
        return [
            PortabilityIssue(
                source,
                1,
                f"incremental_strategy='{strategy}' does not exist on {display_name(write)}; "
                "choose one of " + ", ".join(sorted(supported)),
            )
        ]
    before = _needs_strategy(settings, read, write)
    if before is None:
        return []
    after = _DEFAULT_INCREMENTAL[write]
    advice = (
        f"set incremental_strategy='{before}'"
        if before in supported
        else f"{display_name(write)} has no {before}; choose one of "
        + ", ".join(sorted(supported))
        + " by hand"
    )
    return [
        PortabilityIssue(
            source,
            1,
            f"incremental model with unique_key and no incremental_strategy: "
            f"{display_name(read)} uses {before} but {display_name(write)} uses {after}; " + advice,
        )
    ]


def _statement_issues(
    tree: exp.Expr,
    *,
    source: str,
    index: int,
    read: str,
    write: str,
    called: Collection[str] = (),
    known: Collection[str] = (),
    escapes_quotes: bool = False,
    catalogs: Collection[str] = (),
) -> list[PortabilityIssue]:
    issues = [
        PortabilityIssue(source, index, reason) for reason in _syntax_issues(tree, write, catalogs)
    ]
    if _divides_whole_numbers(tree, read, write):
        issues.append(
            PortabilityIssue(
                source,
                index,
                f"divides; {display_name(read)} drops the fraction when both sides are whole "
                f"numbers and {display_name(write)} keeps it",
                certain=False,
            )
        )
    issues.extend(
        _difference_issues(tree, called, source=source, index=index, read=read, write=write)
    )
    if isinstance(tree, exp.Command) and read != write:
        issues.append(
            PortabilityIssue(
                source,
                index,
                f"is a {display_name(read)} {str(tree.this).upper()} statement that phlo cannot "
                f"translate; check {display_name(write)} has an equivalent or drop it",
            )
        )
        return issues
    try:
        target_form = _render(_read_semantics(tree.copy(), read, write), write)
    except UnsupportedError as exc:
        issues.append(
            PortabilityIssue(source, index, f"{display_name(write)} has no equivalent: {exc}")
        )
        return issues
    if read == write:
        return issues
    lacking = _unknown_functions(target_form, read, write)
    if lacking:
        issues.append(
            PortabilityIssue(
                source,
                index,
                f"needs {', '.join(lacking)}, which {display_name(write)} does not have",
                stays=True,
            )
        )
        return issues
    accepted = _called_names(target_form, write).get(1, set()) | _ALSO_NAMED.get(write, frozenset())
    missing = sorted(set(called) - accepted - set(known))
    if missing:
        issues.append(
            PortabilityIssue(
                source,
                index,
                f"calls {', '.join(missing)}, written differently on {display_name(write)}; "
                f"write the {display_name(write)} form shown",
                target_reading=_shown(target_form),
            )
        )
        return issues
    try:
        with _quiet_sqlglot():
            written = _render(tree, read)
            if not escapes_quotes:
                written = _ESCAPED_QUOTE.sub(r"\1''", written)
            reparsed = sqlglot.parse_one(written, read=write)
        if isinstance(reparsed, exp.Command) and not isinstance(tree, exp.Command):
            raise ParseError("only read as an opaque command")
        _drop_added_quotes(reparsed, tree)
        # Reported by _syntax_issues; the read dialect may also drop a precision given.
        _keep_microseconds(reparsed, write)
        as_written = _render(reparsed, write)
    except SqlglotError:
        issues.append(
            PortabilityIssue(
                source,
                index,
                f"{display_name(write)} cannot parse it",
                target_reading=_shown(target_form),
            )
        )
        return issues
    if as_written != target_form and _only_adds_casts(as_written, target_form, write):
        issues.append(
            PortabilityIssue(
                source,
                index,
                f"works only when its columns already have the types {display_name(write)} "
                f"needs; the {display_name(write)} form shown converts them",
                target_reading=_shown(target_form),
                certain=False,
            )
        )
    elif as_written != target_form:
        issues.append(
            PortabilityIssue(
                source,
                index,
                f"{display_name(read)}-only functions or syntax; write the {display_name(write)} form shown",
                target_reading=_shown(target_form),
            )
        )
    return issues


def _difference_issues(
    tree: exp.Expr, called: Collection[str], *, source: str, index: int, read: str, write: str
) -> list[PortabilityIssue]:
    """What both engines run, with another result."""
    issues = [
        PortabilityIssue(source, index, f"calls {name}, which {what}", certain=certain, stays=True)
        for name, (certain, what) in _DIFFERENT_FUNCTIONS.get((read, write), {}).items()
        if name in called
    ]
    if (
        read in _QUALIFY
        and write not in _QUALIFY
        and any(
            select.args.get("qualify") is not None and select.is_star
            for select in tree.find_all(exp.Select)
        )
    ):
        issues.append(
            PortabilityIssue(
                source,
                index,
                f"uses QUALIFY with SELECT *, which on {display_name(write)} needs a query "
                "around it with one more column; list the columns",
                stays=True,
            )
        )
    # ast-grep-ignore: no-tool-name-check, reason: an SQL dialect, not a tool
    if (read, write) != ("duckdb", "trino"):
        return issues
    if any(
        call.args.get("single_replace") and "g" not in _modifiers(call)
        for call in tree.find_all(exp.RegexpReplace)
    ):
        issues.append(
            PortabilityIssue(
                source,
                index,
                "calls REGEXP_REPLACE without 'g', which replaces the first match in DuckDB and "
                "every match on Trino",
                stays=True,
            )
        )
    if any(
        len(item.expressions) == 1
        and item.expressions[0].is_int
        and not (isinstance(item.this, exp.Split) and item.expressions[0].to_py() == 1)
        for item in tree.find_all(exp.Bracket)
    ):
        issues.append(
            PortabilityIssue(
                source,
                index,
                "reads one item of a list, which past the end is NULL in DuckDB and an error on "
                "Trino; ELEMENT_AT(x, 1) gives NULL",
                certain=False,
                stays=True,
            )
        )
    if names := _reused_aliases(tree):
        issues.append(
            PortabilityIssue(
                source,
                index,
                f"reads {', '.join(names)}, which the same SELECT names; Trino knows such a name "
                "only in ORDER BY, so repeat the expression",
                certain=False,
                stays=True,
            )
        )
    return issues


def _modifiers(call: exp.RegexpReplace) -> str:
    modifiers = call.args.get("modifiers")
    return modifiers.name if modifiers is not None else ""


def _duckdb_on_trino(node: exp.Expr) -> exp.Expr:
    """What sqlglot carries over from DuckDB without its meaning."""
    if isinstance(node, exp.IgnoreNulls) and isinstance(node.this, exp.AnyValue):
        return node.this  # Trino's never picks a NULL.
    if type(node) is exp.Log and node.expression is None:
        return exp.Anonymous(this="LOG10", expressions=[node.this])
    if type(node) is exp.Cast and node.to.is_type(exp.DataType.Type.JSON) and node.this.is_string:
        return exp.ParseJSON(this=node.this)
    if isinstance(node, exp.Interval) and not isinstance(node.this, exp.Literal):
        one = exp.Interval(this=exp.Literal.string("1"), unit=node.args.get("unit"))
        return exp.Paren(this=exp.Mul(this=node.this, expression=one))
    if isinstance(node, exp.GroupConcat) and not isinstance(node.this, exp.Order):
        # Trino wants to be told the order, which DuckDB leaves open here.
        text = node.this.expressions[0] if isinstance(node.this, exp.Distinct) else node.this
        node.set("this", exp.Order(this=node.this, expressions=[exp.Ordered(this=text.copy())]))
    if isinstance(node, exp.RegexpReplace):
        _regexp_replace_on_trino(node)
    return node


def _regexp_replace_on_trino(call: exp.RegexpReplace) -> None:
    modifiers = _modifiers(call)
    if modifiers and set(modifiers) <= {"g", "i"} and call.expression.is_string:
        call.set("modifiers", None)
        call.set("single_replace", None)
        if "i" in modifiers:
            call.set("expression", exp.Literal.string(f"(?i){call.expression.name}"))
    new = call.args.get("replacement")
    if new is not None and new.is_string:
        # Trino writes groups as $1, and a real dollar sign as \$.
        text = re.sub(r"\\(\d)", r"$\1", new.name.replace("$", r"\$"))
        call.set("replacement", exp.Literal.string(text))


def _drop_added_quotes(rendered: exp.Expr, written: exp.Expr) -> None:
    """Take away quotes that only the read dialect needs, such as DuckDB's around ``default``."""
    names = {name.name: False for name in written.find_all(exp.Identifier) if not name.quoted}
    names |= {name.name: True for name in written.find_all(exp.Identifier) if name.quoted}
    for name in rendered.find_all(exp.Identifier):
        name.set("quoted", names.get(name.name, name.quoted))


def _divides_whole_numbers(tree: exp.Expr, read: str, write: str) -> bool:
    """Whether a division may lose its rounding, which sqlglot does not report."""
    typed = [sqlglot.Dialect.get_or_raise(name).TYPED_DIVISION for name in (read, write)]
    if typed != [True, False]:
        return False
    fractions = (*exp.DataType.REAL_TYPES,)
    for division in tree.find_all(exp.Div):
        sides = [division.this.unnest(), division.expression.unnest()]
        if not any(
            (isinstance(side, exp.Cast) and side.to.this in fractions)
            or (isinstance(side, exp.Literal) and not side.is_int)
            for side in sides
        ):
            return True
    return False


def _only_adds_casts(as_written: str, target_form: str, write: str) -> bool:
    """Whether the target's form differs from the SQL as written by added casts alone."""
    try:
        written = sqlglot.parse_one(as_written, read=write)
        target = sqlglot.parse_one(target_form, read=write)
    except ParseError:
        return False
    casts = [
        Counter(node.to.sql(write) for node in tree.find_all(exp.Cast) if type(node) is exp.Cast)
        for tree in (written, target)
    ]
    # A cast of the author's own that changed is not an added one.
    return casts[0] <= casts[1] and _without_casts(written) == _without_casts(target)


def _without_casts(tree: exp.Expr) -> exp.Expr:
    """``tree`` without its casts, and with every way to join strings written alike."""
    root = exp.Tuple(expressions=[tree.copy()])
    for node in reversed([*root.dfs()]):  # Children first.
        if type(node) is exp.Cast:
            # Under a division a cast is no formality: whole numbers divide differently.
            if not isinstance(node.parent, exp.Div):
                node.replace(node.this)
        elif isinstance(node, exp.DPipe):
            parts = [node.this, node.expression]
            node.replace(exp.Concat(expressions=_joined(parts)))
        elif isinstance(node, exp.Concat):
            node.replace(exp.Concat(expressions=_joined(node.expressions)))
    return root


def _joined(parts: Sequence[exp.Expr]) -> list[exp.Expr]:
    found: list[exp.Expr] = []
    for part in parts:
        found.extend(part.expressions if isinstance(part, exp.Concat) else [part])
    return [part.copy() for part in found]


@contextmanager
def _quiet_sqlglot() -> Generator[None]:
    """Hide sqlglot's "falling back to a Command" warnings; the check reports them."""
    logger = logging.getLogger("sqlglot")
    level = logger.level
    logger.setLevel(logging.ERROR)
    try:
        yield
    finally:
        logger.setLevel(level)


_JINJA_REF = re.compile(
    r"\{\{-?\s*(ref|source)\s*\(\s*(?:['\"](\w+)['\"]\s*,\s*)?['\"](\w+)['\"][^)}]*\)\s*-?\}\}"
)
_WHOLE_NUMBER, _FRACTION = exp.DataType.INTEGER_TYPES, exp.DataType.FLOAT_TYPES
_DAY = {exp.DataType.Type.DATE, exp.DataType.Type.DATE32}
_MOMENT = set(exp.DataType.TEMPORAL_TYPES) - _DAY
_COMPARISONS = (exp.EQ, exp.NEQ, exp.GT, exp.GTE, exp.LT, exp.LTE, exp.In, exp.Between)
_TEXT = exp.DataType.TEXT_TYPES


def _typed(tree: exp.Expr, read: str, columns: Mapping[str, Mapping[str, str]]) -> exp.Expr:
    """``tree`` with the type of each part that is known, from casts and from ``columns``."""
    from sqlglot.optimizer.annotate_types import annotate_types
    from sqlglot.optimizer.qualify import qualify
    from sqlglot.schema import MappingSchema

    tree = tree.copy()
    by_name: dict[str, list[Mapping[str, str]]] = {}
    for table, found in columns.items():
        by_name.setdefault(table.rsplit(".", 1)[-1], []).append(found)
    known: dict[str, Mapping[str, str]] = {}
    ctes = {cte.alias.lower() for cte in tree.find_all(exp.CTE)}
    for table in list(tree.find_all(exp.Table)):
        name = table.name.lower()
        if not isinstance(table.this, exp.Identifier) or (not table.db and name in ctes):
            continue
        same_name = by_name.get(name, [])
        found = columns.get(f"{table.db}.{name}".lower()) if table.db else None
        if found is None and not table.db and len(same_name) == 1:
            found = same_name[0]
        if not table.alias:
            table.set("alias", exp.TableAlias(this=table.this.copy()))
        # One name for each table, because a schema has to be as deep everywhere.
        table.set("this", exp.to_identifier(f"phlo_table_{len(known)}"))
        table.set("db", None)
        table.set("catalog", None)
        known[table.name] = found or {}
    schema = MappingSchema(dialect=read)
    for name, types in known.items():
        if types:
            schema.add_table(name, dict(types), match_depth=False)
    with suppress(SqlglotError):
        # Without it, only what the SQL itself says about types is known.
        tree = qualify(
            tree.copy(), schema=schema, dialect=read, validate_qualify_columns=False, identify=False
        )
    return annotate_types(tree, schema=schema, dialect=read)


def _is_whole(node: exp.Expr) -> bool:
    """Whether a fraction was already rounded to a whole number."""
    node = node.unnest()
    if isinstance(node, exp.Round):
        digits = node.args.get("decimals")
        return digits is None or digits.sql() == "0"
    return isinstance(node, (exp.Floor, exp.Ceil))


def _type_differences(tree: exp.Expr) -> Generator[tuple[str, bool]]:
    """What DuckDB and Trino do with these types, and whether it always shows."""

    def kind(node: exp.Expr | None) -> Any:
        return node.type.this if node is not None and node.type is not None else None

    for node in tree.walk():
        if isinstance(node, (exp.Add, exp.Sub)):
            sides = [kind(node.this), kind(node.expression)]
            if all(side in _DAY for side in sides):
                yield (
                    "takes a date from a date, which gives a number of days in DuckDB and an "
                    "interval on Trino; write DATE_DIFF('day', earlier, later)",
                    True,
                )
            elif any(side in _DAY for side in sides) and any(s in _WHOLE_NUMBER for s in sides):
                yield (
                    "adds a number to a date, which Trino refuses; write DATE_ADD('day', 1, x)",
                    True,
                )
        elif isinstance(node, _COMPARISONS):
            others = [
                node.expression,
                *node.expressions,
                node.args.get("low"),
                node.args.get("high"),
            ]
            sides = [kind(node.this), *(kind(other) for other in others)]
            if any(side in _TEXT for side in sides):
                if any(side in _DAY | _MOMENT for side in sides):
                    yield (
                        "compares a date or a time with text, which Trino refuses; write "
                        "DATE '2026-01-31' or TIMESTAMP '2026-01-31 00:00:00'",
                        True,
                    )
                elif any(side in exp.DataType.NUMERIC_TYPES for side in sides):
                    yield "compares a number with text, which Trino refuses; cast one of them", True
        elif isinstance(node, exp.Cast):
            value = node.this.unnest()
            # sqlglot calls every rounded number a DOUBLE, also a DECIMAL.
            rounded = isinstance(value, (exp.Round, exp.Floor, exp.Ceil))
            before, after = kind(value.this if rounded else value), node.to.this
            if before in _FRACTION and after in _WHOLE_NUMBER:
                if _is_whole(node.this):
                    continue  # There is no half left.
                yield (
                    "makes a whole number of a DOUBLE or REAL, where a half goes to the even number "
                    "in DuckDB (2.5 gives 2) and up on Trino (3)",
                    False,
                )
            elif before in _FRACTION and after in _TEXT:
                yield (
                    "writes a DOUBLE or REAL as text, which is 1.5 in DuckDB and 1.5E0 on Trino; "
                    "cast it to a DECIMAL first",
                    True,
                )
            elif before in _MOMENT and after in _TEXT:
                yield (
                    "writes a time as text, where Trino adds the parts of a second "
                    "(10:00:00.000000); write DATE_FORMAT(x, '%Y-%m-%d %H:%i:%s')",
                    True,
                )


def depends_on_types(read: str, write: str) -> bool:
    """Whether some findings only show with the types of the lakehouse's columns."""
    # ast-grep-ignore: no-tool-name-check, reason: an SQL dialect, not a tool
    return (read, write) == ("duckdb", "trino")


def _type_issues(
    sql: str, *, source: str, read: str, write: str, columns: Mapping[str, Mapping[str, str]]
) -> list[PortabilityIssue]:
    if not depends_on_types(read, write):
        return []

    def named(match: re.Match[str]) -> str:
        function, first, table = match.groups()
        # The first argument of ref() is a package and that of source() is a schema.
        return f"{first}.{table}" if first and function == "source" else table

    # Unlike a placeholder, the name of a table leads to its columns.
    sql = strip_jinja(_JINJA_REF.sub(named, sql))
    issues = []
    for index, tree in enumerate(_parse(sql, read), start=1):
        if isinstance(tree, exp.Command):
            continue
        try:
            typed = _typed(tree, read, columns)
        except SqlglotError:
            # A column has a type that sqlglot does not know.
            typed = _typed(tree, read, {})
        for reason, certain in dict.fromkeys(_type_differences(typed)):
            issues.append(PortabilityIssue(source, index, reason, certain=certain, stays=True))
    return issues


_PLAIN_DATE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


def _read_semantics(tree: exp.Expr, read: str, write: str) -> exp.Expr:
    """Make what ``read`` means explicit where ``write`` means something else."""
    # ast-grep-ignore: no-tool-name-check, reason: an SQL dialect, not a tool
    if (read, write) == ("duckdb", "trino"):
        tree = tree.transform(_duckdb_on_trino)
    if read not in _MILLISECOND_TIMESTAMP:
        _keep_microseconds(tree, write)
    if read not in _LENIENT_DATE_CAST:
        return tree

    def lenient(node: exp.Expr) -> exp.Expr:
        if (
            type(node) is exp.Cast
            and node.to.is_type(exp.DataType.Type.DATE)
            and not node.this.is_type(exp.DataType.Type.DATE)
            and not (node.this.is_string and _PLAIN_DATE.match(node.this.name))
        ):
            return exp.TsOrDsToDate(this=node.this)
        return node

    return tree.transform(lenient)


def _parse(sql: str, read: str) -> list[exp.Expr]:
    with _quiet_sqlglot():
        return [tree for tree in sqlglot.parse(sql, read=read) if tree is not None]


def check_sql(
    sql: str,
    *,
    read: str,
    write: str,
    source: str = "<sql>",
    known: Collection[str] = (),
    inherited: Mapping[str, Any] | None = None,
    catalogs: Collection[str] = (),
    columns: Mapping[str, Mapping[str, str]] | None = None,
) -> list[PortabilityIssue]:
    """Return the statements in ``sql`` (written for ``read``) that would not run
    the same way on ``write``.

    ``inherited`` is the model's dbt config from outside the file (see
    ``incremental_settings``), so a strategy set in properties is seen.
    ``catalogs`` are databases that the SQL may name, as compiled SQL does.
    ``columns`` are the types of the columns of each ``schema.table``, in lower case, as
    ``list_columns`` gives them. Some differences only show with those.
    """
    original = sql
    issues = _config_issues(sql, source, read, write, inherited or {})
    issues.extend(_config_hook_issues(sql, read=read, write=write, source=source))
    if _has_jinja(sql):
        sql = strip_jinja(sql)
    try:
        trees = _parse(sql, read)
    except SqlglotError as exc:
        return [
            *issues,
            PortabilityIssue(source, 1, f"{display_name(read)} could not parse it: {exc}"),
        ]
    dcolon = _dcolon_statements(sql, read) if write not in _DCOLON_CAST else set()
    called = _called_names(sql, read)
    unread = _token_issues(sql, read, write)
    for index, tree in enumerate(trees, start=1):
        if index in dcolon:
            issues.append(
                PortabilityIssue(
                    source, index, f"uses :: casts; {display_name(write)} needs CAST(x AS type)"
                )
            )
        issues.extend(PortabilityIssue(source, index, why) for why in unread.get(index, ()))
        issues.extend(
            _statement_issues(
                tree,
                source=source,
                index=index,
                read=read,
                write=write,
                called=called.get(index, set()),
                known=known,
                escapes_quotes="\\'" in sql,
                catalogs=catalogs,
            )
        )
    issues.extend(
        _type_issues(original, source=source, read=read, write=write, columns=columns or {})
    )
    return issues


def _expand_group_by_all(tree: exp.Expr) -> bool:
    """Replace ``GROUP BY ALL`` with the ordinals of the select list's plain columns.

    Returns False, leaving the tree as it was, when a select list holds a
    ``*``: it stands for several columns, so no ordinal can name them.
    """
    selects = [
        select
        for select in tree.find_all(exp.Select)
        if (group := select.args.get("group")) is not None
        and group.args.get("all")
        and not group.expressions
    ]
    if any(
        isinstance(projection, exp.Star)
        or isinstance(projection.unalias(), exp.Star)
        or (isinstance(projection, exp.Column) and isinstance(projection.this, exp.Star))
        for select in selects
        for projection in select.expressions
    ):
        return False
    for select in selects:
        ordinals = [
            exp.Literal.number(position)
            for position, projection in enumerate(select.expressions, start=1)
            if not projection.find(exp.AggFunc, exp.Window)
        ]
        if ordinals:
            select.set("group", exp.Group(expressions=ordinals))
        else:
            select.set("group", None)
    return True


def _protect_jinja(sql: str) -> tuple[str, list[str], list[str]]:
    """Swap ``{{ }}`` expressions for placeholders and lift out ``config()`` calls."""
    configs = config_calls(sql)
    sql = replace_config_calls(sql, lambda _call: "")
    expressions: list[str] = []

    def swap(match: re.Match[str]) -> str:
        expressions.append(match.group(0))
        # A Jinja comment stays one: as a SQL comment, dbt would run the calls in it.
        kind = _COMMENT_PLACEHOLDER if match.group(0).startswith("{#") else _PLACEHOLDER
        return kind.format(len(expressions) - 1)

    return _JINJA_KEPT.sub(swap, sql), expressions, configs


def _restore_jinja(sql: str, expressions: Sequence[str]) -> str | None:
    """Put the expressions back; ``None`` when a rewrite lost or copied one."""
    seen = [int(comment or expression) for comment, expression in _PLACEHOLDER_RE.findall(sql)]
    if sorted(seen) != list(range(len(expressions))):
        return None
    return _PLACEHOLDER_RE.sub(lambda match: expressions[int(match[1] or match[2])], sql)


def _ported_configs(
    configs: list[str], read: str, write: str, inherited: Mapping[str, Any]
) -> list[str] | None:
    """Give an incremental model the source adapter's strategy when the target differs.

    Returns the configs to write (a new ``config()`` call is added when the
    model sets none), or None when the target cannot use that strategy.
    """
    before = _needs_strategy({**inherited, **incremental_settings(configs)}, read, write)
    if before is None:
        return list(configs)
    if before not in _INCREMENTAL_STRATEGIES.get(write, set()):
        return None
    if not configs:
        return [f"{{{{ config(incremental_strategy='{before}') }}}}"]
    opening, arguments = config_arguments(configs[0])
    if not arguments and not configs[0][opening:].lstrip().startswith(")"):
        return None  # positional or unreadable arguments: leave it for a hand edit
    separator = ", " if arguments else ""
    first = re.sub(
        r"\s*\)(\s*-?\}\})$",
        lambda match: f"{separator}incremental_strategy='{before}')" + match.group(1),
        configs[0],
    )
    return [first, *configs[1:]]


def port_sql(
    sql: str,
    *,
    read: str,
    write: str,
    source: str = "<sql>",
    known: Collection[str] = (),
    inherited: Mapping[str, Any] | None = None,
) -> PortResult:
    """Rewrite ``sql`` from ``read`` to ``write`` when that can be done safely."""
    inherited = inherited or {}
    issues = check_sql(sql, read=read, write=write, source=source, known=known, inherited=inherited)
    if not issues:
        return PortResult(None, [])
    stays = [issue for issue in issues if issue.stays]
    if stays == issues or any(issue.certain for issue in stays):
        return PortResult(None, issues)
    hooks = [*_config_hook_issues(sql, read=read, write=write, source=source), *stays]
    protected, expressions, configs = _protect_jinja(sql)
    ported = _ported_configs(configs, read, write, inherited)
    if ported is None:
        return PortResult(None, issues)
    body_only = replace_config_calls(sql, lambda _call: "")
    if not check_sql(body_only, read=read, write=write, source=source, known=known):
        # Only a config differs: change it in place and keep the SQL as written.
        if not configs:
            if not ported:
                return PortResult(None, issues)  # nothing to add: the issue needs a hand edit
            return PortResult(ported[0] + "\n" + sql, hooks)
        text = sql
        for before, after in zip(configs, ported, strict=True):
            text = text.replace(before, after, 1)
        return PortResult(text, hooks) if text != sql else PortResult(None, issues)
    if _JINJA_TAG.search(sql):
        return PortResult(
            None,
            [
                *issues,
                PortabilityIssue(
                    source, 1, "has {% %} blocks, so it is not rewritten; port the statements above"
                ),
            ],
        )
    configs = ported
    try:
        trees = [_read_semantics(tree, read, write) for tree in _parse(protected, read)]
        if any(isinstance(tree, exp.Command) for tree in trees):
            # sqlglot passes statements it cannot read through as text; never rewrite those.
            return PortResult(None, issues)
        if write not in _GROUP_BY_ALL and not all(_expand_group_by_all(tree) for tree in trees):
            return PortResult(None, issues)
        body = ";\n\n".join(_render(tree, write, pretty=True) for tree in trees)
    except SqlglotError:
        return PortResult(None, issues)
    restored = _restore_jinja(body, expressions)
    if restored is None:
        return PortResult(None, issues)
    text = "\n".join([*configs, ""] if configs else []) + restored + "\n"
    remaining = check_sql(text, read=write, write=write, source=source, inherited=inherited)
    try:
        opaque = any(isinstance(tree, exp.Command) for tree in _parse(strip_jinja(text), write))
    except SqlglotError:
        opaque = True
    if remaining or opaque:
        return PortResult(None, issues)
    return PortResult(text, hooks)


def sql_files(paths: Iterable[Path]) -> list[Path]:
    """Every ``.sql`` file under ``paths`` (files are taken as given), sorted per path."""
    files: list[Path] = []
    for path in paths:
        files.extend(sorted(path.rglob("*.sql")) if path.is_dir() else [path])
    return files


def check_paths(
    paths: Iterable[Path],
    *,
    read: str,
    write: str,
    known: Collection[str] = (),
    inherited: Mapping[Path, Mapping[str, Any]] | None = None,
    catalogs: Collection[str] = (),
    columns: Mapping[str, Mapping[str, str]] | None = None,
) -> tuple[int, list[PortabilityIssue]]:
    """Check every ``.sql`` file under ``paths``; return (files checked, issues).

    ``inherited`` maps a model file to its dbt config from outside the file.
    ``catalogs`` are databases that the SQL may name, and ``columns`` the types of the
    lakehouse's columns (see ``check_sql``).
    """
    files = sql_files(paths)
    issues: list[PortabilityIssue] = []
    for file in files:
        issues.extend(
            check_sql(
                file.read_text(encoding="utf-8"),
                read=read,
                write=write,
                source=str(file),
                known=known,
                inherited=(inherited or {}).get(file),
                catalogs=catalogs,
                columns=columns,
            )
        )
    return len(files), issues


def describe(issue: PortabilityIssue) -> dict[str, Any]:
    """JSON-ready form of an issue."""
    return {
        "source": issue.source,
        "statement": issue.statement,
        "reason": issue.reason,
        "target_reading": issue.target_reading,
        "certain": issue.certain,
    }
