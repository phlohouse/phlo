"""What people see of a check's result, beyond whether it passed.

A check can keep some of the values that it refused, so that whoever repairs the
table need not look for them. Those are rows of the table, so only someone who
could read them there gets them. Everyone else gets the counts.
"""

from __future__ import annotations

import re
from typing import Protocol

from fastapi import Request

from phlo_api.api.authorization import get_authorization_backend
from phlo_api.sql_access import QUERY, access_of, hidden_from, reader_of

# Anyone can write a check and choose its labels, so this lists what is known to hold no
# value of a row, and not what is known to hold one.
_NAMES = frozenset(
    {
        "blocking",
        "partition_key",
        "reasons",
        "rejected_table",
        "schema",
        "severity",
        "source",
        "status",
        "test",
    }
)
_COUNTS = re.compile(
    r"(.+_)?(count|percentage|threshold|total|rows|rows_validated|columns_validated"
    r"|checks_(executed|passed|failed))"
)


class _Labelled(Protocol):
    @property
    def label(self) -> str: ...

    @property
    def value(self) -> object: ...


def may_see_rows(request: Request, env: str, relation: str | None) -> bool:
    """Whether the caller could read every value of ``relation`` with a query."""
    if not relation or hidden_from(reader_of(request), relation):
        return False
    # Without rules about people, only ``access_policies`` keep something from anyone.
    return get_authorization_backend() is None or access_of(request, env).may(QUERY, relation)


def without_values[Detail: _Labelled](details: list[Detail]) -> list[Detail]:
    """Leave out every detail that can hold a value from a row."""
    return [detail for detail in details if _is_plain(detail)]


def _is_plain(detail: _Labelled) -> bool:
    if detail.label in _NAMES:
        return True
    is_count = isinstance(detail.value, int | float)
    return is_count and _COUNTS.fullmatch(detail.label) is not None


__all__ = ["may_see_rows", "without_values"]
