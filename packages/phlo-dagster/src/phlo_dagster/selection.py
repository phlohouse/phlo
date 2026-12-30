"""Asset selection strings, read the same way wherever phlo resolves them."""

from __future__ import annotations

import re
import warnings
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from collections.abc import Sequence

_UPSTREAM = re.compile(r"^\+(?=[^+*:]+$|[^+*:]+[+*]+$)")
_DOWNSTREAM = re.compile(r"(?<=[^+*:])\+$")


def selection_terms(selection: str) -> list[str]:
    """Split a ``--select`` value into the terms Dagster's selection parser takes.

    A single ``+`` means every upstream or downstream asset, as in Dagster's
    documented syntax and in dbt. The parser behind ``dagster asset
    materialize`` reads it as one layer only, which would rebuild a model from
    parents that were left stale; it spells the whole lineage ``*``. The dots
    in a phlo asset key are Dagster's slashes.
    """
    terms = [term.strip() for term in selection.split(",") if term.strip()]
    return [
        term if ":" in term else _DOWNSTREAM.sub("*", _UPSTREAM.sub("*", term)).replace(".", "/")
        for term in terms
    ]


def unmatched_term(terms: Sequence[str], graph: Any) -> str | None:
    """Return the first of ``terms`` that selects nothing in ``graph``, if any does.

    Dagster drops a ``group:``, ``tag:`` or ``kind:`` term nothing matches. A
    selection left empty that way reads to ``dagster asset materialize`` as no
    selection at all, and builds every asset in the project.
    """
    # Dagster is imported here, not at module level: the CLI loads this module
    # and must start without importing Dagster.
    from dagster import AssetSelection, BetaWarning

    with warnings.catch_warnings():
        # group:/tag: parsing passes a beta parameter internally.
        warnings.simplefilter("ignore", BetaWarning)
        return next(
            (term for term in terms if not AssetSelection.from_coercible([term]).resolve(graph)),
            None,
        )
