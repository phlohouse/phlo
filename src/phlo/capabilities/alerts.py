"""Alert events and the two plugin contracts that carry them.

Alerting is opt-in from one ``alerts:`` key in ``phlo.yaml`` (see
:mod:`phlo.alerts`). Core owns what an alert *is* and when one is raised;
plugins own where it goes and what else can raise one:

* An **alert destination** delivers an event to a URL it recognises, such as
  a Slack incoming webhook or ``smtp://`` mail server. Destinations are chosen
  by the URL in ``alerts.to``, never by a name core knows.
* An **alert source** looks at something only it can see, such as container
  health, and reports what changed since its last look.

Nothing here names a destination, a source or an orchestrator.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any, Literal, Protocol, runtime_checkable

AlertKind = Literal[
    "run_failed",
    "check_failed",
    "problem_reported",
    "load_unusual",
    "approval_waiting",
    "backup_failed",
    "upkeep_failed",
    "service_unhealthy",
    "service_recovered",
    "computer_low",
    "computer_recovered",
    "test",
]
AlertSeverityName = Literal["info", "warning", "error", "critical"]

# Kinds an operator can switch off with ``alerts.events``; a recovery follows the
# kind it ends and a test is always sent.
ALERT_KINDS: tuple[str, ...] = (
    "run_failed",
    "check_failed",
    "problem_reported",
    "load_unusual",
    "approval_waiting",
    "backup_failed",
    "upkeep_failed",
    "service_unhealthy",
    "computer_low",
)


# Kinds that say that what another kind told of is well again.
RECOVERIES: Mapping[str, str] = {
    "service_recovered": "service_unhealthy",
    "computer_recovered": "computer_low",
}


@dataclass(frozen=True, slots=True)
class AlertEvent:
    """One thing an operator should hear about.

    ``key`` identifies the occurrence (a run, a check evaluation, a candidate
    waiting for approval); destinations that deduplicate use it.
    """

    kind: AlertKind
    key: str
    title: str
    message: str
    severity: AlertSeverityName = "error"
    subject: str | None = None
    run_id: str | None = None
    project: str | None = None
    occurred_at: datetime = field(default_factory=lambda: datetime.now(UTC))
    details: Mapping[str, Any] = field(default_factory=dict)

    def as_payload(self) -> dict[str, Any]:
        """The JSON body generic webhooks receive."""
        return {
            "schema": "phlo.alert.v1",
            "kind": self.kind,
            "key": self.key,
            "title": self.title,
            "message": self.message,
            "severity": self.severity,
            "subject": self.subject,
            "run_id": self.run_id,
            "project": self.project,
            "occurred_at": self.occurred_at.isoformat(),
            "details": dict(self.details),
        }

    @classmethod
    def from_payload(cls, payload: Mapping[str, Any]) -> AlertEvent:
        """The event that :meth:`as_payload` wrote."""
        values = dict(payload)
        del values["schema"]
        occurred_at = datetime.fromisoformat(values.pop("occurred_at"))
        return cls(occurred_at=occurred_at, **values)


class AlertDeliveryError(RuntimeError):
    """A destination could not deliver an alert. The message never holds the URL."""


@runtime_checkable
class AlertDestination(Protocol):
    """Delivers alerts to the URLs it recognises.

    A destination whose URLs hold a credential where others have a host may add
    ``label(url) -> str``, the name that output shows for the address.
    """

    def match(self, url: str) -> int:
        """How specifically this destination handles ``url``: 0 for not at all.

        A destination that recognises a host (``hooks.slack.com``) returns
        more than one that recognises only a scheme (``https``), so the most
        specific installed destination wins.
        """
        ...

    def check(self, url: str) -> None:
        """Raise ValueError when ``url`` is malformed for this destination.

        Called before anything is sent, so a typo fails at configuration time.
        The message must not repeat the URL, which may hold a credential.
        """
        ...

    def send(self, url: str, event: AlertEvent) -> None:
        """Deliver one event; raise AlertDeliveryError when it was not accepted."""
        ...


@dataclass(frozen=True, slots=True)
class AlertField:
    """One thing to fill in for a place alerts can go.

    ``kind`` says what it takes: ``link`` a web address, ``emails`` one or more addresses with
    commas between them, ``port`` a number, ``password`` something that no page shows again.
    ``help`` is a sentence under it, and ``help_url`` a page with more.
    """

    name: str
    label: str
    kind: Literal["text", "link", "emails", "port", "password"] = "text"
    required: bool = True
    default: str = ""
    placeholder: str = ""
    help: str | None = None
    help_url: str | None = None


@dataclass(frozen=True, slots=True)
class AlertPlace:
    """A place alerts can go, as people pick it: what it is called and what it needs."""

    label: str
    fields: tuple[AlertField, ...] = ()


@runtime_checkable
class AlertPlaceToPick(Protocol):
    """Optional: a destination that people can pick by name and fill in, without a URL to write.

    Observatory lists these places, and ``phlo alerts on --place NAME`` takes one.
    """

    def place(self) -> AlertPlace:
        """What it is called, and what someone fills in."""
        ...

    def address(self, values: Mapping[str, str]) -> str:
        """The URL that :meth:`AlertDestination.send` takes, from what was filled in.

        Raises ValueError when something is missing or wrong. The message must not
        repeat what was filled in, which may be a credential.
        """
        ...


@runtime_checkable
class AlertSource(Protocol):
    """Reports conditions only a plugin can observe, as alert events.

    ``state`` is what this source returned last time (empty on the first
    look). The source returns the events to send and the state to keep; the
    caller keeps the new state only once every event was delivered.
    """

    def collect(self, state: Mapping[str, Any]) -> tuple[list[AlertEvent], dict[str, Any]]:
        """Return new events and the state to pass next time."""
        ...
