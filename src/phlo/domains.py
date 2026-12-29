"""Which domain each table is about, such as Shop or Diabetes.

Nobody has to say it. An asset belongs to the domain that its ``group`` names, which
``phlo workflow create --domain`` writes, or the folder that a SQL model is in. A group that
only names a stage, such as gold, says nothing: such a table is in the domain of the tables
that it is made from. A tag ``domain`` on the asset says it in code, and ``domain`` in
``descriptions/<table>.yml`` (:mod:`phlo.descriptions`) wins over all.

A domain is what a table is about. Who looks after it is its owner, and one team can own
tables in several domains.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path

from phlo.capabilities.specs import AssetSpec
from phlo.descriptions import described

#: What lists call the tables that have none.
NO_DOMAIN = "No domain"

# Groups that say how far a table is, or how it got here, and not what it is about.
_STAGES = frozenset(
    {
        "analytics",
        "base",
        "bronze",
        "core",
        "curated",
        "default",
        "dimensions",
        "exports",
        "facts",
        "files",
        "gold",
        "ingest",
        "ingestion",
        "intermediate",
        "landing",
        "loads",
        "main",
        "mart",
        "marts",
        "models",
        "observe",
        "public",
        "publish",
        "raw",
        "refined",
        "reporting",
        "reports",
        "seeds",
        "silver",
        "snapshots",
        "source",
        "sources",
        "stage",
        "staging",
        "transform",
        "transforms",
        "uploads",
        "warehouse",
    }
)


@dataclass(frozen=True, slots=True)
class Placed:
    """One asset, as far as its domain depends on it."""

    key: str
    # What someone wrote about it, which counts first.
    said: str | None = None
    # What its own code says, as a tag or in its metadata.
    declared: str | None = None
    group: str | None = None
    inputs: Sequence[str] = ()
    # What it is made with. A group that is only the name of a tool is no domain.
    tools: frozenset[str] = frozenset()


def domain_name(text: str) -> str:
    """How a group reads as a domain: ``online_shop`` is Online shop."""
    words = " ".join(text.replace("_", " ").replace("-", " ").split())
    return words[:1].upper() + words[1:]


def same_domain(one: str | None, other: str | None) -> bool:
    """Whether two ways to write a domain mean the same one."""
    return _key(one or "") == _key(other or "")


def _key(text: str) -> str:
    return domain_name(text).casefold()


def domains(assets: Iterable[Placed]) -> dict[str, str]:
    """The domain of each asset that has one, by the asset's key.

    A table that is made from several domains has none, until its group names one or
    someone says which.
    """
    known = {asset.key: asset for asset in assets}
    # Each domain goes by one name, and what a person wrote wins over what a group is called.
    names: dict[str, str] = {}
    for said in sorted(asset.said for asset in known.values() if asset.said):
        names.setdefault(_key(said), said)
    found: dict[str, frozenset[str]] = {}
    for key, asset in sorted(known.items()):
        if own := asset.said or asset.declared or _domain_of_group(asset):
            names.setdefault(_key(own), domain_name(own))
            found[key] = frozenset({_key(own)})
    _follow(known, found)
    return {key: names[next(iter(its))] for key, its in found.items() if len(its) == 1}


def _follow(known: Mapping[str, Placed], found: dict[str, frozenset[str]]) -> None:
    """Add the domains that every other asset draws on, however far back they are."""
    for start in known:
        waiting, under_way = [start], set()
        while waiting:
            key = waiting[-1]
            if key in found:
                waiting.pop()
                continue
            under_way.add(key)
            inputs = [parent for parent in known[key].inputs if parent in known]
            left = [parent for parent in inputs if parent not in found and parent not in under_way]
            if left:
                waiting += left
                continue
            found[key] = frozenset[str]().union(
                *(found.get(parent, frozenset()) for parent in inputs)
            )
            waiting.pop()


def _domain_of_group(asset: Placed) -> str | None:
    # A folder in a folder, such as gold.finance, has a part that says what it is about.
    parts = (part.strip() for part in re.split(r"[./]", asset.group or ""))
    skipped = _STAGES | asset.tools
    return next((part for part in parts if part and part.lower() not in skipped), None)


def declared_domain(*places: Mapping[str, object]) -> str | None:
    """What an asset's code says, in its tags or its metadata."""
    found = (place.get("domain") for place in places)
    return next((text.strip() for text in found if isinstance(text, str) and text.strip()), None)


def domains_of_specs(root: Path, specs: Iterable[AssetSpec]) -> dict[str, str]:
    """The domain of each asset that the project declares, by its key."""

    def placed(spec: AssetSpec) -> Placed:
        relation = spec.metadata.get("phlo/relation")
        said = described(root, relation if isinstance(relation, str) else None, spec.key)
        return Placed(
            key=spec.key,
            said=said.domain if said else None,
            declared=declared_domain(spec.tags, spec.metadata),
            group=spec.group,
            inputs=tuple(spec.deps),
            tools=frozenset(kind.lower() for kind in spec.kinds),
        )

    return domains(placed(spec) for spec in specs)


__all__ = [
    "NO_DOMAIN",
    "Placed",
    "declared_domain",
    "domain_name",
    "domains",
    "domains_of_specs",
    "same_domain",
]
