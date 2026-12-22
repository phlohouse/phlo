"""Asset selection strings, read the same way wherever phlo resolves them."""

from __future__ import annotations

import re

_UPSTREAM = re.compile(r"^\+(?=[^+*:]+$|[^+*:]+[+*]+$)")
_DOWNSTREAM = re.compile(r"(?<=[^+*:])\+$")


def selection_terms(selection: str) -> list[str]:
    """Split a ``--select`` value into the terms Dagster's selection parser takes.

    A single ``+`` means every upstream or downstream asset, as in Dagster's
    documented syntax and in dbt. The parser behind ``dagster asset
    materialize`` reads it as one layer only, which would rebuild a model from
    parents that were left stale; it spells the whole lineage ``*``.
    """
    terms = [term.strip() for term in selection.split(",") if term.strip()]
    return [
        term if ":" in term else _DOWNSTREAM.sub("*", _UPSTREAM.sub("*", term)) for term in terms
    ]
