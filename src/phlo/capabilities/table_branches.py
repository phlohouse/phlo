"""What a catalogue that keeps branches of all tables offers to the pages about branches.

A provider of the ``catalog`` capability returns a :class:`TableBranches` from its method
``table_branches()``. Observatory then has a Branches page, and Staging and private copies
work. None of them knows which package it is. ``actions`` says what the provider can do, and
people get no button for the rest.

A branch is a named copy of all tables, and its revision names their exact state. Every method
that changes something takes the revision that the caller saw, and raises :class:`BranchMoved`
when the branch is somewhere else by now.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any, Literal, Protocol, runtime_checkable

BranchActionName = Literal["create", "delete", "move", "update", "merge", "compare_columns"]


class BranchError(Exception):
    """A provider could not do what was asked. The message is safe to show to people."""


class BranchesUnavailable(BranchError):
    """The catalogue does not answer, or cannot give a complete answer."""


class BranchMissing(BranchError):
    """There is no such branch, tag or revision."""


class BranchMoved(BranchError):
    """Somebody changed the branch, or the two sides do not fit each other."""


class BranchRefused(BranchError):
    """The catalogue will not do this, whoever asks."""


class BranchAnswerUnreadable(BranchError):
    """The catalogue answered with something that makes no sense."""


@dataclass(frozen=True, slots=True)
class BranchPoint:
    """A branch or tag, and the revision it was at."""

    name: str
    revision: str
    kind: Literal["BRANCH", "TAG"] = "BRANCH"


@dataclass(frozen=True, slots=True)
class BranchPoints:
    """Every branch and tag. Without ``complete``, a missing name proves nothing."""

    items: tuple[BranchPoint, ...]
    complete: bool = True


@dataclass(frozen=True, slots=True)
class BranchCommit:
    """One change of the tables. A merge names what it took as a second parent."""

    revision: str
    parents: tuple[str, ...] = ()
    message: str | None = None
    author: str | None = None
    committer: str | None = None
    committed_at: str | None = None


@dataclass(frozen=True, slots=True)
class BranchedTable:
    """A table, view or other thing on a branch."""

    name: str
    is_table: bool = True


@dataclass(frozen=True, slots=True)
class BranchedTables:
    items: tuple[BranchedTable, ...]
    complete: bool = True


@dataclass(frozen=True, slots=True)
class TablePin:
    """Exactly which state of a table a revision holds: its snapshot, and the file about it."""

    snapshot_id: int | None
    metadata_location: str | None


@dataclass(frozen=True, slots=True)
class TableChange:
    """What a branch does to one table. The ids tell a new table of the same name apart."""

    name: str
    status: Literal["added", "modified", "deleted"]
    source_id: str | None = None
    target_id: str | None = None


@dataclass(frozen=True, slots=True)
class TableChanges:
    items: tuple[TableChange, ...]
    complete: bool = True


@dataclass(frozen=True, slots=True)
class BranchedColumn:
    """One column as one branch has it. ``field_id`` stays when a column gets another name."""

    field_id: int
    name: str
    type: str
    required: bool
    doc: str | None = None


@dataclass(frozen=True, slots=True)
class ColumnDifference:
    name: str
    source: BranchedColumn | None
    target: BranchedColumn | None


@dataclass(frozen=True, slots=True)
class TableDifference:
    """How one table differs between two branches."""

    columns: tuple[ColumnDifference, ...]
    # Both have the rows that they split off with. Only then can a merge take chosen columns.
    same_rows: bool


@dataclass(frozen=True, slots=True)
class ColumnChoice:
    """Which side each different column of a table comes from when both sides changed it."""

    table: str
    columns: Mapping[str, Literal["source", "target"]]


class PreparedColumns(Protocol):
    """Columns that somebody chose, ready for a merge. Close it, whatever the merge did."""

    async def close(self) -> None: ...


@dataclass(frozen=True, slots=True)
class BranchResult:
    """How a merge or an update ended. ``report`` is what the provider said about it."""

    succeeded: bool
    applied: bool
    revision: str | None = None
    conflicts: tuple[str, ...] = ()
    report: Mapping[str, Any] = field(default_factory=dict)


class TableBranches(Protocol):
    """Reads and changes the branches of one catalogue."""

    title: str
    """What people call the product."""
    actions: frozenset[BranchActionName]
    """What it can do besides being read. The method for anything else is never called."""

    async def points(self) -> BranchPoints:
        """Every branch and tag."""
        ...

    async def point(self, name: str) -> BranchPoint | None:
        """One branch or tag, or None when there is none of that name."""
        ...

    async def history(self, at: BranchPoint, *, limit: int) -> Sequence[BranchCommit]:
        """The newest changes up to that revision, newest first."""
        ...

    async def tables(self, at: BranchPoint, *, limit: int) -> BranchedTables:
        """What is on the branch at that revision."""
        ...

    async def pin(self, at: BranchPoint, table: str) -> TablePin:
        """Which state of one table the branch has at that revision."""
        ...

    async def changes(self, source: BranchPoint, since: BranchPoint, *, limit: int) -> TableChanges:
        """What ``source`` did to the tables since that point."""
        ...

    async def create(self, name: str, at: BranchPoint) -> BranchPoint:
        """Make a branch that starts there."""
        ...

    async def delete(self, branch: BranchPoint) -> None:
        """Delete the branch while it is still at that revision."""
        ...

    async def move(self, branch: BranchPoint, revision: str) -> None:
        """Put a branch at another revision, which gives up what only it had."""
        ...

    async def update(
        self, branch: BranchPoint, onto: BranchPoint, *, revisions: Sequence[str], scratch: str
    ) -> BranchResult:
        """Put the branch's own changes, oldest first, on top of ``onto``.

        With no revisions the branch only has to end where ``onto`` is. That happens with a
        provider that cannot move a branch. The branch changes only when all of them fit. ``scratch`` is a free name for a branch
        to try them on, which is gone afterwards.
        """
        ...

    async def merge(
        self,
        source: BranchPoint,
        target: BranchPoint,
        *,
        message: str,
        only_try: bool,
        authors: Sequence[str] = (),
        properties: Mapping[str, str] | None = None,
        columns: PreparedColumns | None = None,
    ) -> BranchResult:
        """Merge ``source`` into ``target``, or say whether that would work."""
        ...

    async def compare_columns(
        self, source: BranchPoint, target: BranchPoint, table: str
    ) -> TableDifference:
        """The columns of a table that are not the same, and whether its rows are."""
        ...

    async def prepare_columns(
        self, source: BranchPoint, target: BranchPoint, choices: Sequence[ColumnChoice]
    ) -> PreparedColumns:
        """Make the tables as somebody chose them, somewhere that no branch shows."""
        ...


@runtime_checkable
class KeepsBranches(Protocol):
    """A catalogue provider whose tables have branches that people can work with."""

    def table_branches(self) -> TableBranches: ...
