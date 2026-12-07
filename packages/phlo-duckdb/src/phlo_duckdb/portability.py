"""Check whether SQL written for DuckDB also runs unchanged on Trino.

A project can start on the local DuckDB stack and later move to Iceberg and
Trino by changing its capability defaults and re-materialising. That only
works if its transform SQL means the same thing on both engines. This check
reads each statement the way DuckDB does and the way Trino does, and flags it
when the two readings differ, when Trino cannot read it at all, or when it
uses DuckDB syntax that Trino parses differently (``::`` casts,
``SELECT * EXCLUDE``, ``GROUP BY ALL``).

dbt model files are checked as written: ``ref()``/``source()`` calls become a
placeholder table, other expressions a placeholder value, and ``{% %}`` tags
and comments are dropped. Macros that expand to engine-specific SQL are only
seen in compiled SQL (``dbt compile``, then check ``target/compiled``).
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any
from pathlib import Path

import sqlglot
from sqlglot import ErrorLevel, exp
from sqlglot.tokens import TokenType


@dataclass(frozen=True, slots=True)
class PortabilityIssue:
    """One statement that does not run the same way on Trino."""

    source: str
    statement: int
    reason: str
    trino_reading: str | None = None


_JINJA_COMMENT = re.compile(r"\{#.*?#\}", re.DOTALL)
_JINJA_TAG = re.compile(r"\{%.*?%\}", re.DOTALL)
_JINJA_CONFIG = re.compile(r"\{\{\s*config\s*\(.*?\)\s*\}\}", re.DOTALL)
_JINJA_RELATION = re.compile(r"\{\{\s*(?:ref|source)\s*\(.*?\)\s*\}\}", re.DOTALL)
_JINJA_EXPRESSION = re.compile(r"\{\{.*?\}\}", re.DOTALL)


def strip_jinja(sql: str) -> str:
    """Replace dbt Jinja with plain SQL placeholders, keeping line numbers."""

    def blank(match: re.Match[str]) -> str:
        return "\n" * match.group(0).count("\n")

    sql = _JINJA_COMMENT.sub(blank, sql)
    sql = _JINJA_TAG.sub(blank, sql)
    sql = _JINJA_CONFIG.sub(blank, sql)
    sql = _JINJA_RELATION.sub("phlo_relation", sql)
    return _JINJA_EXPRESSION.sub("NULL", sql)


def _trino_sql(tree: Any) -> str:
    return tree.sql(dialect="trino", unsupported_level=ErrorLevel.RAISE)


def _dcolon_statements(sql: str) -> set[int]:
    """Return the 1-based statements whose source text uses ``::`` casts."""
    found: set[int] = set()
    statement = 1
    for token in sqlglot.tokenize(sql, read="duckdb"):
        if token.token_type == TokenType.SEMICOLON:
            statement += 1
        elif token.token_type == TokenType.DCOLON:
            found.add(statement)
    return found


def _duckdb_only_syntax(tree: Any) -> list[str]:
    reasons: list[str] = []
    for star in tree.find_all(exp.Star):
        if any(star.args.get(key) for key in ("except", "except_", "replace", "rename")):
            reasons.append("uses SELECT * EXCLUDE/REPLACE, which Trino does not have")
            break
    for group in tree.find_all(exp.Group):
        if group.args.get("all"):
            reasons.append("uses GROUP BY ALL, which means something else on Trino")
            break
    return reasons


def _config_issues(sql: str, source: str) -> list[PortabilityIssue]:
    """Flag dbt configs whose defaults differ between dbt-duckdb and dbt-trino."""
    issues: list[PortabilityIssue] = []
    for match in _JINJA_CONFIG.finditer(sql):
        config = match.group(0)
        if (
            re.search(r"materialized\s*=\s*['\"]incremental['\"]", config)
            and "unique_key" in config
            and "incremental_strategy" not in config
        ):
            issues.append(
                PortabilityIssue(
                    source,
                    1,
                    "incremental model with unique_key and no incremental_strategy: "
                    "DuckDB replaces matching rows but Trino appends them; "
                    "set incremental_strategy='merge'",
                )
            )
    return issues


def check_sql(sql: str, *, source: str = "<sql>") -> list[PortabilityIssue]:
    """Return the statements in ``sql`` that would not run the same way on Trino."""
    issues: list[PortabilityIssue] = _config_issues(sql, source)
    if "{{" in sql or "{%" in sql or "{#" in sql:
        sql = strip_jinja(sql)
    try:
        duck_trees = [tree for tree in sqlglot.parse(sql, read="duckdb") if tree is not None]
    except sqlglot.errors.ParseError as exc:
        return [PortabilityIssue(source, 1, f"DuckDB could not parse it: {exc}")]
    statements = sqlglot.transpile(sql, read="duckdb", write="duckdb")
    dcolon = _dcolon_statements(sql)
    for index, (tree, text) in enumerate(zip(duck_trees, statements, strict=False), start=1):
        if index in dcolon:
            issues.append(
                PortabilityIssue(source, index, "uses :: casts; Trino needs CAST(x AS type)")
            )
        for reason in _duckdb_only_syntax(tree):
            issues.append(PortabilityIssue(source, index, reason))
        try:
            as_duckdb = _trino_sql(tree)
        except sqlglot.errors.UnsupportedError as exc:
            issues.append(PortabilityIssue(source, index, f"Trino has no equivalent: {exc}"))
            continue
        try:
            as_trino = _trino_sql(sqlglot.parse_one(text, read="trino"))
        except (sqlglot.errors.ParseError, sqlglot.errors.UnsupportedError):
            issues.append(
                PortabilityIssue(source, index, "Trino cannot parse it", trino_reading=as_duckdb)
            )
            continue
        if as_duckdb != as_trino:
            issues.append(
                PortabilityIssue(
                    source,
                    index,
                    "DuckDB-only functions or syntax; write the Trino form shown",
                    trino_reading=as_duckdb,
                )
            )
    return issues


def check_paths(paths: list[Path]) -> tuple[int, list[PortabilityIssue]]:
    """Check every ``.sql`` file under ``paths``; return (files checked, issues)."""
    files: list[Path] = []
    for path in paths:
        files.extend(sorted(path.rglob("*.sql")) if path.is_dir() else [path])
    issues: list[PortabilityIssue] = []
    for file in files:
        issues.extend(check_sql(file.read_text(encoding="utf-8"), source=str(file)))
    return len(files), issues
