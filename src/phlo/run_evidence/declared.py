"""Which run-evidence providers an asset says will report for it.

An asset definition names, one tag per provider, the providers whose evidence
profile contributions its materialization satisfies (the ingestion provider,
the quality provider that validates it, the transformation provider). When a
run is reconciled, the orchestrator reads these tags from the run's assets, so
the run is held to those providers' contributions even if one of them recorded
nothing; that is how silently dropped evidence shows up as a gap.

Tags are ``phlo/evidence.<provider>: declared``: orchestrators such as Dagster
only accept short ``[A-Za-z0-9_.-]`` tag values, so a list cannot be one value.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Iterable, Mapping

EVIDENCE_PROVIDER_TAG_PREFIX = "phlo/evidence."
DECLARED = "declared"


def evidence_providers_tag(*providers: str | None) -> dict[str, str]:
    """Return the asset tags declaring ``providers`` (empty when there are none)."""
    names = sorted({name.strip() for name in providers if name and name.strip()})
    return {f"{EVIDENCE_PROVIDER_TAG_PREFIX}{name}": DECLARED for name in names}


def declared_evidence_providers(tags: Mapping[str, object] | None) -> frozenset[str]:
    """Return the providers an asset's tags declare."""
    return frozenset(
        key.removeprefix(EVIDENCE_PROVIDER_TAG_PREFIX)
        for key, value in (tags or {}).items()
        if isinstance(key, str)
        and key.startswith(EVIDENCE_PROVIDER_TAG_PREFIX)
        and len(key) > len(EVIDENCE_PROVIDER_TAG_PREFIX)
        and value == DECLARED
    )


def union_declared_providers(all_tags: Iterable[Mapping[str, object] | None]) -> frozenset[str]:
    """Return every provider declared by any of the given assets' tags."""
    providers: set[str] = set()
    for tags in all_tags:
        providers |= declared_evidence_providers(tags)
    return frozenset(providers)


__all__ = [
    "EVIDENCE_PROVIDER_TAG_PREFIX",
    "declared_evidence_providers",
    "evidence_providers_tag",
    "union_declared_providers",
]
