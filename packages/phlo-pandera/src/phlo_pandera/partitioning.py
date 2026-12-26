"""Partition scoping utilities for SQL quality checks.

Apply partition-based scoping to SQL queries used in quality checks via explicit
partition keys, rolling date windows, or full-table scans (partition filtering
disabled). Scoping integrates with Dagster's partition mechanism, applying the
correct filter based on the execution context.

Example:
    ```python
    from phlo_pandera.partitioning import PartitionScope, apply_partition_scope

    # Scope to specific partition
    scope = PartitionScope(
        partition_key="2024-01-15",
        partition_column="_phlo_partition_date",
        rolling_window_days=None,
        full_table=False,
    )
    sql = apply_partition_scope("SELECT * FROM events", scope=scope)
    # Result: SELECT * FROM events\nWHERE _phlo_partition_date = '2024-01-15'

    # Rolling window (last 7 days)
    scope = PartitionScope(
        partition_key=None,
        partition_column="event_date",
        rolling_window_days=7,
        full_table=False,
    )
    sql = apply_partition_scope("SELECT * FROM events", scope=scope)
    # Result includes: WHERE event_date >= DATE 'YYYY-MM-DD'

    # Full table scan (no partition filtering)
    scope = PartitionScope(
        partition_key=None,
        partition_column="_phlo_partition_date",
        rolling_window_days=None,
        full_table=True,
    )
    sql = apply_partition_scope("SELECT * FROM events", scope=scope)
    # Result: SELECT * FROM events (unchanged)
    ```

Used by ``decorator.py`` (via ``@phlo_pandera``) and by the quality checks in
``checks.py`` that operate on partitioned data.

"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import timedelta

from phlo.helpers.lineage import PHLO_PARTITION_COLUMN
from phlo.helpers.partitions import today
from sqlglot.tokens import Token, Tokenizer, TokenType


@dataclass(frozen=True, slots=True)
class PartitionScope:
    """Partition filter scope for SQL quality checks.

    Defines how a quality check query is scoped to data partitions: an explicit
    ``partition_key`` (typically YYYY-MM-DD) targets a single partition of
    ``partition_column`` (default "_phlo_partition_date"); otherwise, when
    ``rolling_window_days`` is set and no key is given, the query filters to the
    last N days of data. ``full_table=True`` skips all partition filtering,
    useful for historical analysis or small dimension tables.

    Example:
        ```python
        # Specific partition
        scope = PartitionScope(
            partition_key="2024-01-15",
            partition_column="_phlo_partition_date",
            full_table=False,
        )

        # Rolling 7-day window
        scope = PartitionScope(
            partition_key=None,
            partition_column="event_date",
            rolling_window_days=7,
            full_table=False,
        )

        # Full table
        scope = PartitionScope(
            partition_key=None,
            partition_column="_phlo_partition_date",
            full_table=True,
        )
        ```

    """

    partition_key: str | None
    partition_column: str
    rolling_window_days: int | None
    full_table: bool


def get_partition_key(context: object) -> str | None:
    """Extract a partition key from a Dagster-like execution context.

    Tries ``context.partition_key``, then ``context.asset_partition_key``;
    returns the first non-empty string value (typically YYYY-MM-DD), otherwise
    None.
    Example:
        ```python
        # In a Dagster asset
        from dagster import OpExecutionContext

        @asset(partitions_def=DailyPartitionsDefinition(start_date="2024-01-01"))
        def my_asset(context: OpExecutionContext):
            partition_key = get_partition_key(context)
            # Returns: "2024-01-15" (for example)
        ```

    """

    partition_key = getattr(context, "partition_key", None)
    if isinstance(partition_key, str) and partition_key:
        return partition_key

    asset_partition_key = getattr(context, "asset_partition_key", None)
    if isinstance(asset_partition_key, str) and asset_partition_key:
        return asset_partition_key

    return None


def apply_partition_scope(sql: str, *, scope: PartitionScope) -> str:
    """Apply partition scope predicates to a SQL statement.

    Appends WHERE clauses per the scope: an equality filter for
    ``scope.partition_key``, or a date-range filter when ``rolling_window_days``
    is set. Returns the original SQL unchanged when ``scope.full_table`` is True
    or no scoping rules are configured.

    Example:
        ```python
        # Apply specific partition filter
        scope = PartitionScope(
            partition_key="2024-01-15",
            partition_column="_phlo_partition_date",
            rolling_window_days=None,
            full_table=False,
        )
        result = apply_partition_scope("SELECT * FROM events", scope=scope)
        # Returns: SELECT * FROM events\nWHERE _phlo_partition_date = '2024-01-15'

        # Apply rolling window
        scope = PartitionScope(
            partition_key=None,
            partition_column="event_date",
            rolling_window_days=30,
            full_table=False,
        )
        result = apply_partition_scope("SELECT * FROM events", scope=scope)
        # Returns query with: WHERE event_date >= DATE 'YYYY-MM-DD' (30 days ago)
        ```

    """

    condition = scope_condition(scope)
    return _append_where(sql, condition) if condition else sql


def scope_condition(scope: PartitionScope) -> str | None:
    """Return the predicate for the rows in ``scope``, or None when it covers them all."""
    if scope.full_table:
        return None
    if scope.partition_key is not None:
        operator, value = "=", scope.partition_key
    elif scope.rolling_window_days is not None:
        cutoff = today() - timedelta(days=scope.rolling_window_days)
        operator, value = ">=", cutoff.isoformat()
    else:
        return None
    column = scope.partition_column
    return f"{column} {operator} {_date_literal(value, column)}"


def _date_literal(value: str, column: str) -> str:
    """Format an ISO date (YYYY-MM-DD) as the literal ``column`` is compared with.

    Phlo stores its own ``_phlo_partition_date`` as ISO text, which sorts by date,
    and Trino refuses to compare text with a DATE. Text also keeps an unpartitioned
    load in a rolling window: its rows say ``unpartitioned``, which sorts after any
    date. Any other column is a DATE.

    Example:
        ```python
        _date_literal("2024-01-15", "_phlo_partition_date")
        # Returns: "'2024-01-15'"
        _date_literal("2024-01-15", "event_date")
        # Returns: "DATE '2024-01-15'"
        ```

    """

    escaped = value.replace("'", "''")
    if column.rsplit(".", 1)[-1].strip('"`').lower() == PHLO_PARTITION_COLUMN:
        return f"'{escaped}'"
    return f"DATE '{escaped}'"


def _append_where(sql: str, condition: str) -> str:
    """Add a condition to the WHERE of a query, or give it one.

    Example:
        ```python
        # Query without WHERE
        _append_where("SELECT * FROM events", "id > 100")
        # Returns: SELECT * FROM events\nWHERE id > 100

        # Query with existing WHERE
        _append_where("SELECT * FROM events WHERE a = 1 OR b = 2", "id > 100")
        # Returns: SELECT * FROM events WHERE (a = 1 OR b = 2)\nAND id > 100
        ```

    """
    sql = sql.rstrip().rstrip(";")
    where: Token | None = None
    end = len(sql)
    depth = 0
    either = False
    # Words inside parentheses, text and comments say nothing about this query.
    for token in Tokenizer().tokenize(sql):
        if token.token_type is TokenType.L_PAREN:
            depth += 1
        elif token.token_type is TokenType.R_PAREN:
            depth -= 1
        elif depth == 0 and token.token_type in _SET_OPERATIONS:
            return f"SELECT * FROM (\n{sql}\n) AS phlo_scope\nWHERE {condition}"
        elif depth == 0 and token.token_type is TokenType.WHERE:
            where = token
        elif depth == 0 and token.token_type in _AFTER_WHERE:
            end = min(end, token.start)
        elif depth == 0 and token.token_type is TokenType.OR:
            either = where is not None
    # On lines of their own, so that a comment at the end of one ends there.
    rest = f"\n{sql[end:]}" if end < len(sql) else ""
    if where is None:
        return f"{sql[:end].rstrip()}\nWHERE {condition}{rest}"
    if not either:
        return f"{sql[:end].rstrip()}\nAND {condition}{rest}"
    chosen = sql[where.end + 1 : end].strip()
    return f"{sql[: where.start]}WHERE (\n{chosen}\n)\nAND {condition}{rest}"


_SET_OPERATIONS = frozenset({TokenType.UNION, TokenType.INTERSECT, TokenType.EXCEPT})
_AFTER_WHERE = frozenset(
    {
        TokenType.GROUP_BY,
        TokenType.HAVING,
        TokenType.WINDOW,
        TokenType.QUALIFY,
        TokenType.ORDER_BY,
        TokenType.LIMIT,
        TokenType.OFFSET,
        TokenType.FETCH,
    }
)
