"""A made-up catalogue with branches, to show that nothing here depends on Nessie.

It keeps its tables in memory and can do less than Nessie: it makes, deletes and merges
branches, and has no way to update one or to compare columns.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any

from phlo.capabilities.table_branches import (
    BranchActionName,
    BranchCommit,
    BranchedTable,
    BranchedTables,
    BranchMissing,
    BranchMoved,
    BranchPoint,
    BranchPoints,
    BranchResult,
    TableChange,
    TableChanges,
    TablePin,
)

_START = datetime(2026, 1, 1, tzinfo=UTC)


@dataclass
class MadeUpBranches:
    """The branches of one shop. A table is a name with the number of its version."""

    title: str = "Orchard"
    actions: frozenset[BranchActionName] = frozenset({"create", "delete", "merge"})
    commits: dict[str, BranchCommit] = field(default_factory=dict)
    states: dict[str, dict[str, int]] = field(default_factory=dict)
    heads: dict[str, str] = field(default_factory=dict)

    def commit(self, branch: str, tables: Mapping[str, int], *, message: str, **meta: Any) -> str:
        """Change some tables of a branch, or start the first one."""
        before = self.heads.get(branch)
        revision = f"r{len(self.commits) + 1}"
        parents = (*((before,) if before else ()), *meta.pop("merged", ()))
        when = (_START + timedelta(hours=len(self.commits))).isoformat()
        self.commits[revision] = BranchCommit(
            revision, parents, message, meta.pop("author", "ann"), None, when
        )
        self.states[revision] = {**self.states.get(before or "", {}), **tables}
        self.heads[branch] = revision
        return revision

    def _older(self, revision: str) -> list[str]:
        found, left = [], [revision]
        while left:
            one = left.pop(0)
            if one not in found:
                found.append(one)
                left.extend(self.commits[one].parents)
        return found

    def _still(self, branch: BranchPoint) -> None:
        if branch.name not in self.heads:
            raise BranchMissing(f"Orchard has no branch {branch.name}.")
        if self.heads[branch.name] != branch.revision:
            raise BranchMoved(f"{branch.name} changed meanwhile.")

    async def points(self) -> BranchPoints:
        return BranchPoints(
            tuple(BranchPoint(name, head, "BRANCH") for name, head in self.heads.items())
        )

    async def point(self, name: str) -> BranchPoint | None:
        head = self.heads.get(name)
        return BranchPoint(name, head, "BRANCH") if head else None

    async def history(self, at: BranchPoint, *, limit: int) -> Sequence[BranchCommit]:
        return [self.commits[one] for one in self._older(at.revision)[:limit]]

    async def tables(self, at: BranchPoint, *, limit: int) -> BranchedTables:
        names = sorted(self.states[at.revision])
        return BranchedTables(
            tuple(BranchedTable(name) for name in names[:limit]), complete=len(names) <= limit
        )

    async def pin(self, at: BranchPoint, table: str) -> TablePin:
        return TablePin(self.states[at.revision][table], None)

    async def changes(self, source: BranchPoint, since: BranchPoint, *, limit: int) -> TableChanges:
        new, old = self.states[source.revision], self.states[since.revision]
        items = tuple(
            TableChange(name, "added" if name not in old else "modified", name, name)
            for name in sorted(new)
            if new[name] != old.get(name)
        )
        return TableChanges(items[:limit], complete=len(items) <= limit)

    async def create(self, name: str, at: BranchPoint) -> BranchPoint:
        self.heads[name] = at.revision
        return BranchPoint(name, at.revision, "BRANCH")

    async def delete(self, branch: BranchPoint) -> None:
        self._still(branch)
        del self.heads[branch.name]

    async def merge(
        self,
        source: BranchPoint,
        target: BranchPoint,
        *,
        message: str,
        only_try: bool,
        authors: Sequence[str] = (),
        properties: Mapping[str, str] | None = None,
        columns: object | None = None,
    ) -> BranchResult:
        self._still(source)
        self._still(target)
        shared = next(
            one for one in self._older(target.revision) if one in self._older(source.revision)
        )
        base, ours, theirs = (
            self.states[one] for one in (shared, source.revision, target.revision)
        )
        changed = {name for name in ours if ours[name] != base.get(name)}
        both = {name for name in changed if theirs.get(name) != base.get(name)}
        if both:
            return BranchResult(succeeded=False, applied=False, conflicts=tuple(sorted(both)))
        if only_try:
            return BranchResult(succeeded=True, applied=False)
        revision = self.commit(
            target.name,
            {name: ours[name] for name in changed},
            message=message,
            merged=(source.revision,),
            author=authors[0] if authors else "ann",
        )
        return BranchResult(succeeded=True, applied=True, revision=revision)


@dataclass
class OrchardCatalog:
    """The catalogue itself, as a package would register it."""

    branches: MadeUpBranches = field(default_factory=MadeUpBranches)

    def table_branches(self) -> MadeUpBranches:
        return self.branches


def orchard() -> OrchardCatalog:
    """A catalogue with orders and customers on main, and a branch that adds refunds."""
    found = OrchardCatalog()
    shop = found.branches
    shop.commit("main", {"raw.orders": 1, "raw.customers": 1}, message="Load the shop")
    shop.heads["prod-refunds"] = shop.heads["main"]
    shop.commit("prod-refunds", {"raw.refunds": 1}, message="Add refunds", author="maya")
    shop.commit("main", {"raw.orders": 2}, message="Load the day")
    return found
