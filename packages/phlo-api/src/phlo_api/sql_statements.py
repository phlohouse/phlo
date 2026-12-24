"""The statements that phlo answers itself, so that no query engine sees them."""

from __future__ import annotations

from phlo.capabilities.read_only_query import ReadOnlyQueryInvalid
from phlo.rbac.statements import (
    StatementInvalid,
    UseRole,
    first_word,
    is_access_sql,
    read_statements,
)


def use_role(sql: str) -> UseRole | None:
    """Read ``USE ROLE``, or return ``None`` when ``sql`` is something else."""
    if not is_access_sql(sql) or first_word(sql) != "USE":
        return None
    chosen, *others = read_statements(sql)
    if others or not isinstance(chosen, UseRole):
        raise StatementInvalid("Run USE ROLE by itself.")
    return chosen


def refuse_own_statement(sql: str) -> None:
    """Explain why a statement of phlo's own cannot run as a query."""
    try:
        chosen = use_role(sql)
    except StatementInvalid as exc:
        raise ReadOnlyQueryInvalid(str(exc)) from exc
    if chosen is not None:
        raise ReadOnlyQueryInvalid(
            "A query runs in the role of its request. Send the role as the X-Phlo-Role header."
        )


def refuse_to_explain(sql: str) -> None:
    """Explain why no engine can say how it would run a statement about access."""
    if is_access_sql(sql):
        raise ReadOnlyQueryInvalid(
            "phlo runs this statement itself, so no query engine can explain it."
        )


__all__ = ["StatementInvalid", "UseRole", "refuse_own_statement", "refuse_to_explain", "use_role"]
