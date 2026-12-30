"""Which assets a launch names, and the order their runs go in.

Shared by the orchestrator adapters that resolve a selection themselves.

Selection syntax: asset keys separated by commas or spaces; ``key+`` adds the
assets downstream of ``key``, ``+key`` those upstream; ``group:<name>``,
``kind:<kind>`` and ``tag:<key>=<value>`` select by attribute, and ``*`` is every
asset.
"""

from __future__ import annotations

from graphlib import TopologicalSorter
from typing import TYPE_CHECKING

from phlo.capabilities.full_refresh import full_refresh_tags

if TYPE_CHECKING:
    from collections.abc import Collection, Mapping, Sequence

    from phlo.capabilities.specs import AssetSpec


class SelectionError(ValueError):
    """The selection names nothing, or names an asset the project lacks."""


def reachable(start: set[str], edges: Mapping[str, set[str]]) -> set[str]:
    """Everything in ``start``, and everything its edges lead to."""
    seen = set(start)
    pending = list(start)
    while pending:
        for nxt in edges.get(pending.pop(), set()):
            if nxt not in seen:
                seen.add(nxt)
                pending.append(nxt)
    return seen


def resolve_selection(selection: str, assets: Sequence[AssetSpec]) -> list[str]:
    """Asset keys ``selection`` names, upstream before downstream."""
    by_key = {spec.key: spec for spec in assets}
    upstream = {spec.key: {dep for dep in spec.deps if dep in by_key} for spec in assets}
    downstream: dict[str, set[str]] = {}
    for key, deps in upstream.items():
        for dep in deps:
            downstream.setdefault(dep, set()).add(key)
    chosen: set[str] = set()
    terms = [term for term in selection.replace(",", " ").split() if term]
    if not terms:
        raise SelectionError("Name at least one asset to materialize")
    for term in terms:
        if term == "*":
            matched = set(by_key)
        elif term.startswith("group:"):
            matched = {s.key for s in assets if s.group == term.removeprefix("group:")}
        elif term.startswith("kind:"):
            matched = {s.key for s in assets if term.removeprefix("kind:") in s.kinds}
        elif term.startswith("tag:"):
            name, _, value = term.removeprefix("tag:").partition("=")
            matched = {
                s.key for s in assets if name in s.tags and (not value or s.tags.get(name) == value)
            }
        else:
            key = term.strip("+")
            if key not in by_key:
                raise SelectionError(f"No asset named {key!r} in this project")
            matched = {key}
            if term.endswith("+"):
                matched = reachable(matched, downstream)
            if term.startswith("+"):
                matched |= reachable({key}, upstream)
        if not matched:
            raise SelectionError(f"{term!r} selects no assets")
        chosen |= matched
    # Order by every path between chosen assets, not only direct edges: in
    # ``a,c`` where c reads b and b reads a, a still goes first.
    # Sets have no fixed order, so sorting keeps the plan the same in every process.
    graph = {key: sorted((reachable({key}, upstream) - {key}) & chosen) for key in sorted(chosen)}
    return list(TopologicalSorter(graph).static_order())


def plan_full_refresh(keys: Sequence[str], supported: Collection[str]) -> dict[str, str]:
    """Return the run tags that rebuild ``keys``, refusing assets that cannot rebuild."""
    if lacking := [key for key in keys if key not in supported]:
        raise SelectionError(
            f"No full refresh of {', '.join(lacking)}: "
            f"{'it does' if len(lacking) == 1 else 'they do'} not support it. "
            "Select only assets that do, such as models and seeds"
        )
    return full_refresh_tags(keys)


def partition_batches(
    keys: Sequence[str],
    assets: Sequence[AssetSpec],
    partitions: Sequence[str | None],
) -> list[tuple[str | None, list[str]]]:
    """The batches ``keys`` run in, in order, each with the partition it builds.

    Partitioned assets run once per partition. Unpartitioned ones run once:
    before the partitions when nothing partitioned is upstream of them in the
    selection, otherwise after the last partition.
    """
    by_key = {spec.key: spec for spec in assets}
    upstream = {spec.key: {dep for dep in spec.deps if dep in by_key} for spec in assets}
    partitioned = [key for key in keys if by_key[key].partitions is not None]
    after = {
        key
        for key in keys
        if key not in partitioned and reachable({key}, upstream) & set(partitioned)
    }
    before = [key for key in keys if key not in partitioned and key not in after]
    batches: list[tuple[str | None, list[str]]] = [(None, before)]
    if partitioned:
        batches += [(partition, partitioned) for partition in partitions]
    batches.append((None, [key for key in keys if key in after]))
    return [(partition, batch) for partition, batch in batches if batch]
