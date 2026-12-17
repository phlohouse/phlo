"""Which run-evidence providers an asset says will report for it.

An asset definition names, in one tag, the providers whose evidence profile
contributions its materialization satisfies (the ingestion provider, the
quality provider that validates it, the transformation provider). When a run
is reconciled, the orchestrator reads the tag from the run's assets, so the
run is held to those providers' contributions even if one of them recorded
nothing; that is how silently dropped evidence shows up as a gap.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping

EVIDENCE_PROVIDERS_TAG = "phlo/evidence_providers"


def evidence_providers_tag(*providers: str | None) -> dict[str, str]:
    """Return the asset tag declaring ``providers`` (empty when there are none)."""
    names = sorted({name.strip() for name in providers if name and name.strip()})
    return {EVIDENCE_PROVIDERS_TAG: ",".join(names)} if names else {}


def declared_evidence_providers(tags: Mapping[str, object] | None) -> frozenset[str]:
    """Return the providers an asset's tags declare."""
    value = (tags or {}).get(EVIDENCE_PROVIDERS_TAG)
    if not isinstance(value, str):
        return frozenset()
    return frozenset(name.strip() for name in value.split(",") if name.strip())


def union_declared_providers(all_tags: Iterable[Mapping[str, object] | None]) -> frozenset[str]:
    """Return every provider declared by any of the given assets' tags."""
    providers: set[str] = set()
    for tags in all_tags:
        providers |= declared_evidence_providers(tags)
    return frozenset(providers)


__all__ = [
    "EVIDENCE_PROVIDERS_TAG",
    "declared_evidence_providers",
    "evidence_providers_tag",
    "union_declared_providers",
]
