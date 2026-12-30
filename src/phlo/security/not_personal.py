"""The project's ``not_personal_data``: columns that someone looked at and cleared.

They are written as ``schema.table.column``, in ``access/tables/`` or ``phlo.yaml``.
phlo suggests to hide columns that look like personal data
(:mod:`phlo.application.personal_data`), and leaves these out of that. The list
hides nothing and opens nothing.
"""

from __future__ import annotations

import re
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from collections.abc import Mapping

NOT_PERSONAL_KEY = "not_personal_data"
_COLUMN = re.compile(r"[^.\s]+\.[^.\s]+\.[^.]*[^.\s]")


def parse_not_personal(project_config: Mapping[str, Any]) -> frozenset[str]:
    """The cleared columns in lower case. Raises ``ValueError`` for what is not a column."""
    raw = project_config.get(NOT_PERSONAL_KEY)
    if raw is None:
        return frozenset()
    if not isinstance(raw, list):
        raise ValueError(
            f"{NOT_PERSONAL_KEY}: must be a list of columns, such as [sales.customers.nickname]"
        )
    for index, one in enumerate(raw):
        if not isinstance(one, str) or not _COLUMN.fullmatch(one):
            raise ValueError(f"{NOT_PERSONAL_KEY}.{index}: {one!r} must be schema.table.column")
    return frozenset(one.lower() for one in raw)
