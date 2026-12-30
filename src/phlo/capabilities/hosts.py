"""Project hosts: places that run one project on a machine that sleeps between its loads.

``phlo host add`` makes such a machine and ``phlo deploy`` puts versions of the project on it.
A plugin owns each kind of host. It makes the machine, starts it, runs commands on it, and
wakes it in time for the next load. Everything else is the same for every host, and in
:mod:`phlo.hosting`, so a host needs to know nothing about lakehouses.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from typing import TYPE_CHECKING, Literal, Protocol, runtime_checkable

if TYPE_CHECKING:
    from datetime import datetime


class HostError(RuntimeError):
    """It did not work. The message says why, and ``hint`` what to do; both are safe to show."""

    def __init__(self, message: str, *, hint: str | None = None) -> None:
        super().__init__(message)
        self.hint = hint


@dataclass(frozen=True, slots=True)
class HostPlan:
    """The machine a project has on a host, as ``host:`` in ``phlo.yaml`` describes it."""

    # What the host calls it; unique on that host.
    name: str
    region: str
    # The processors, by the host's own name for them.
    size: str
    memory_mb: int
    disk_gb: int


@dataclass(frozen=True, slots=True)
class HostChoice:
    """Something to choose, with a few words for someone who has to."""

    name: str
    about: str


@dataclass(frozen=True, slots=True)
class HostState:
    """How the machine is."""

    # ``waking`` and ``leaving`` pass by themselves.
    state: Literal["missing", "asleep", "waking", "awake", "leaving"]
    # When it wakes by itself next, or None when nothing is planned.
    wakes_at: datetime | None = None
    # What is wrong with it, for its owner.
    problem: str | None = None


@dataclass(frozen=True, slots=True)
class BootFiles:
    """What the machine starts with, before it has the project."""

    # Full path on the machine to what the file says.
    files: Mapping[str, str]
    # The command that it runs. It ends, without an error, when the machine may sleep.
    command: Sequence[str]
    # Where the disk that stays belongs.
    disk: str


# Told each step in words.
Progress = Callable[[str], None]


@runtime_checkable
class ProjectHost(Protocol):
    """One kind of host."""

    @property
    def title(self) -> str:
        """What people call it."""
        ...

    @property
    def regions(self) -> Sequence[HostChoice]:
        """Where a machine can be, the default first."""
        ...

    @property
    def sizes(self) -> Sequence[HostChoice]:
        """The processors it can have, the default first."""
        ...

    @property
    def private_variables(self) -> Sequence[str]:
        """Variables on the machine that are for :meth:`before_sleep` only."""
        ...

    def check(self, plan: HostPlan) -> None:
        """Refuse a machine that this host cannot make. Raises :class:`HostError`."""
        ...

    def price(self, plan: HostPlan) -> Sequence[str]:
        """What it costs, as sentences for the person who pays."""
        ...

    def ready(self) -> None:
        """Whether this computer can use the host. Raises :class:`HostError`, with what to do."""
        ...

    def create(self, plan: HostPlan, boot: BootFiles, progress: Progress) -> None:
        """Make the machine, or finish making one. Nobody may reach it from the internet."""
        ...

    def resize(self, plan: HostPlan, progress: Progress) -> None:
        """Give the machine the plan's processors, memory and disk, which starts it again."""
        ...

    def remove(self, plan: HostPlan, progress: Progress) -> None:
        """Delete the machine and its disk."""
        ...

    def taken(self, plan: HostPlan) -> bool:
        """Whether something has the plan's name there already, whoever made it."""
        ...

    def state(self, plan: HostPlan) -> HostState:
        """How the machine is now."""
        ...

    def wake(self, plan: HostPlan) -> None:
        """Start the machine unless it is awake, and return once it takes commands."""
        ...

    def command(self, plan: HostPlan, command: str, *, terminal: bool) -> Sequence[str]:
        """What to run here to run ``command`` there, in a shell.

        It passes on input and output unchanged and ends as the command does. ``terminal``
        gives the command a terminal, for a person who types.
        """
        ...

    def before_sleep(self, plan: HostPlan, wake_at: datetime | None) -> None:
        """Runs on the machine: see that it is started at ``wake_at``. Raises :class:`HostError`."""
        ...


__all__ = [
    "BootFiles",
    "HostChoice",
    "HostError",
    "HostPlan",
    "HostState",
    "Progress",
    "ProjectHost",
]
