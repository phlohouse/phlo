"""Issue trackers: where a team keeps its work, such as GitHub Issues or Jira.

phlo makes an issue there when a person asks for it, from a problem or from a wish. It
keeps only the address of the issue, and what happens to it afterwards is up to the tracker.
Where the project says so, phlo also makes issues by itself, and closes those again.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol, runtime_checkable


class IssueTrackerError(RuntimeError):
    """The tracker did not do it. The message says why, for the person who asked.

    ``unsure`` says that it gave no answer, so that it may have done it all the same.
    """

    def __init__(self, message: str, *, unsure: bool = False) -> None:
        super().__init__(message)
        self.unsure = unsure


@dataclass(frozen=True, slots=True)
class IssuePlace:
    """Where an issue can go, such as a repository or a project."""

    id: str
    label: str


@dataclass(frozen=True, slots=True)
class IssueSetup:
    """What a tracker still needs before it can make issues."""

    message: str
    # The names of the project's secrets that are missing, to be stored with `phlo secrets set`.
    secrets: Sequence[str] = ()


@dataclass(frozen=True, slots=True)
class MadeIssue:
    """An issue that was made: what the tracker calls it, such as ``#482``, and its address."""

    label: str
    url: str


@runtime_checkable
class IssueTracker(Protocol):
    """Makes issues in one tracker, with the credentials that the project keeps for it."""

    @property
    def title(self) -> str:
        """Return what people call it, such as ``GitHub Issues``."""
        ...

    @property
    def readers(self) -> str:
        """Return who can read an issue there, as a sentence for the person who writes one."""
        ...

    def setup(self, root: Path) -> IssueSetup | None:
        """Return what is missing, or None when it can make issues. Asks no other computer."""
        ...

    def places(self, root: Path) -> list[IssuePlace]:
        """Return where issues can go, the usual place first.

        Raises: IssueTrackerError when the tracker does not say.
        """
        ...

    def create(self, root: Path, place: str, title: str, text: str) -> MadeIssue:
        """Make an issue. ``text`` is plain text with Markdown lists and links.

        Raises: IssueTrackerError when it was not made.
        """
        ...

    def close(self, root: Path, place: str, label: str, why: str) -> bool:
        """Say ``why`` in the issue ``label`` of ``place``, and close it.

        Return whether it did. An issue that is closed already is left as it is.

        Raises: IssueTrackerError when it is still open, or nothing was said there.
        """
        ...
