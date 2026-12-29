"""What the environment event feed observes, declared by installed plugins.

The ``/v1/events`` feed streams service status changes and run status changes.
It never names an orchestrator or a catalogue. Each plugin that can observe part
of an environment registers an ``event_source`` capability, and the feed reads
whichever of these contracts the installed sources implement:

- :class:`RunEventSource`: lists recent runs (the orchestrator).
- :class:`RefHealthSource`: reports whether the environment's catalogue ref
  exists (the versioned catalogue).

A stack without a provider of a contract simply has no events of that kind, and
its feed does not wait on it. Run rows use one shape for every orchestrator:
``runId``, ``status``, ``tags`` (a list of ``{"key", "value"}``) and
``repositoryOrigin.repositoryLocationName``.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Literal, Protocol, runtime_checkable


class EventSourceUnavailable(RuntimeError):
    """The source could not be reached or refused the request."""


class EventSourceInvalid(RuntimeError):
    """The source answered with a payload that does not match its contract."""


@dataclass(frozen=True, slots=True)
class RefProbe:
    """The observed state of an environment's catalogue ref."""

    status: Literal["healthy", "unhealthy", "unavailable", "unknown"]
    reason: str | None = None
    response_time_seconds: float | None = None
    observed: bool = True


@runtime_checkable
class RunEventSource(Protocol):
    """Lists runs and the code locations that own them."""

    async def locations(self) -> set[str]:
        """Return the code locations the orchestrator currently serves."""
        ...

    async def list_runs(self, limit: int) -> list[dict[str, Any]]:
        """Return up to ``limit`` recent runs in the shared run-row shape."""
        ...


@runtime_checkable
class RefHealthSource(Protocol):
    """Reports whether a catalogue ref exists and is readable."""

    async def probe_ref(self, ref: str) -> RefProbe:
        """Probe ``ref`` and return what was observed."""
        ...
