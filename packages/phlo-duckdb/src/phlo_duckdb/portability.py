"""Check whether SQL written for DuckDB also runs unchanged on Trino.

A project can start on the local DuckDB stack and later move to Iceberg and
Trino by changing its capability defaults and re-materialising. That only
works if its transform SQL means the same thing on both engines. The check is
phlo's engine-neutral one (``phlo.sql_portability``) read as DuckDB and
written as Trino; ``phlo dbt portability --from duckdb --to trino`` runs the
same check on a dbt project.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from phlo import sql_portability
from phlo.sql_portability import PortabilityIssue, strip_jinja

if TYPE_CHECKING:
    from pathlib import Path

__all__ = ["PortabilityIssue", "check_paths", "check_sql", "strip_jinja"]


def check_sql(sql: str, *, source: str = "<sql>") -> list[PortabilityIssue]:
    """Return the statements in ``sql`` that would not run the same way on Trino."""
    return sql_portability.check_sql(sql, read="duckdb", write="trino", source=source)


def check_paths(paths: list[Path]) -> tuple[int, list[PortabilityIssue]]:
    """Check every ``.sql`` file under ``paths``; return (files checked, issues)."""
    return sql_portability.check_paths(paths, read="duckdb", write="trino")
