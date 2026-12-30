"""Which domain each table is about, such as Shop or Diabetes.

A domain is everything about one topic: its pipeline, tables, metrics, reports and exports.
Who looks after a table is its owner, and one team can own tables in several domains.

Nobody has to say which domain a table is in. It is the one whose folder in ``domains/`` holds
its code (:mod:`phlo.project_layout`), or else the one that its ``group`` names. A name that only
says how far a table is, such as gold, says nothing: such a table is in the domain of the
tables that it is made from. A tag ``domain`` on the asset says it in code, and ``domain`` in
``descriptions/<table>.yml`` (:mod:`phlo.descriptions`) wins over all.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import TYPE_CHECKING

from phlo.capabilities.specs import DOMAIN_FOLDER_METADATA, AssetSpec
from phlo.descriptions import described

if TYPE_CHECKING:
    from collections.abc import Iterable, Mapping, Sequence
    from pathlib import Path

#: What lists call the tables that have none.
NO_DOMAIN = "No domain"

# Folders and groups that say how far a table is, or how it got here, and not what it is about.
_STAGES = frozenset(
    {
        "aggregate",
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
        "normalize",
        "observe",
        "public",
        "publish",
        "raw",
        "quality",
        "queries",
        "refined",
        "reporting",
        "reports",
        "schedules",
        "seeds",
        "shared",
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
        "workbooks",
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
    # The folder in domains/ that its code is in.
    folder: str | None = None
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
        if own := _own_domain(asset):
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


def _own_domain(asset: Placed) -> str | None:
    """What the asset itself says, whatever it is made from."""
    if said := asset.said or asset.declared:
        return said
    # A folder in a folder, such as gold.finance, has a part that says what it is about.
    named = [asset.folder or "", *re.split(r"[./]", asset.group or "")]
    parts = (part.strip() for part in named)
    skipped = _STAGES | asset.tools
    return next((part for part in parts if part and part.lower() not in skipped), None)


def names_a_stage(name: str) -> bool:
    """Whether a folder or a group only says how far its tables are, such as gold."""
    return name.lower() in _STAGES


def declared_domain(*places: Mapping[str, object]) -> str | None:
    """What an asset's code says, in its tags or its metadata."""
    found = (place.get("domain") for place in places)
    return next((text.strip() for text in found if isinstance(text, str) and text.strip()), None)


def declared_folder(metadata: Mapping[str, object]) -> str | None:
    """The folder in ``domains/`` that the asset's code is in."""
    folder = metadata.get(DOMAIN_FOLDER_METADATA)
    return folder if isinstance(folder, str) else None


def domains_of_specs(root: Path, specs: Iterable[AssetSpec]) -> dict[str, str]:
    """The domain of each asset that the project declares, by its key."""

    def placed(spec: AssetSpec) -> Placed:
        relation = spec.metadata.get("phlo/relation")
        said = described(root, relation if isinstance(relation, str) else None, spec.key)
        return Placed(
            key=spec.key,
            said=said.domain if said else None,
            declared=declared_domain(spec.tags, spec.metadata),
            folder=declared_folder(spec.metadata),
            group=spec.group,
            inputs=tuple(spec.deps),
            tools=frozenset(kind.lower() for kind in spec.kinds),
        )

    return domains(placed(spec) for spec in specs)


__all__ = [
    "NO_DOMAIN",
    "Placed",
    "declared_domain",
    "declared_folder",
    "domain_name",
    "domains",
    "domains_of_specs",
    "names_a_stage",
    "same_domain",
]
