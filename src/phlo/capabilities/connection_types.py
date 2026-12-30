"""Connection types: how phlo reaches a database outside the stack, such as a warehouse.

``connections:`` in ``phlo.yaml`` names each outside database a project reads
from or writes to, with its ``type`` and settings (credentials are ``${NAME}``
references to project secrets). A plugin owns each type: it checks the
settings and turns them into what each engine needs, so a connection named
once works everywhere:

* a Sling connection, so ``source_conn=`` and ``target_conn=`` take its name;
* a SQLAlchemy engine, so dlt (and anything else that reads with SQLAlchemy)
  can read its tables;
* a probe, so ``phlo connections test`` can say whether it is reachable.

Core owns what a connection *is*; nothing here names a type.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any, Protocol, runtime_checkable

if TYPE_CHECKING:
    from collections.abc import Iterable, Mapping


class ConnectionUnavailable(RuntimeError):
    """A connection cannot be used as asked. The message never holds a credential."""


@dataclass(frozen=True, slots=True)
class Connection:
    """One configured connection, with ``${NAME}`` references already resolved.

    ``settings`` holds every key of the ``phlo.yaml`` entry other than
    ``type`` and ``sling``; each type documents the keys it reads and rejects
    the rest in ``check``. ``sling`` holds extra Sling connection properties,
    passed through as written.
    """

    name: str
    type: str
    settings: Mapping[str, Any] = field(default_factory=dict)
    sling: Mapping[str, Any] = field(default_factory=dict)

    def get(self, key: str, default: Any = None) -> Any:
        """A setting, or ``default`` when it is absent or empty."""
        value = self.settings.get(key)
        return default if value is None or value == "" else value

    def require(self, key: str) -> Any:
        """A setting that must be present; ValueError names it when it is not."""
        value = self.get(key)
        if value is None:
            raise ValueError(f"{key} is required")
        return value


@runtime_checkable
class ConnectionType(Protocol):
    """Turns a connection of one type into what each engine needs."""

    def check(self, connection: Connection) -> None:
        """Raise ValueError when the settings are wrong for this type.

        Called before anything connects, so a typo fails early. The message
        must not repeat a setting's value, which may be a credential.
        """
        ...

    def sling_connection(self, connection: Connection) -> dict[str, Any]:
        """The Sling connection properties (``type`` included) for this connection."""
        ...

    def sqlalchemy_engine(self, connection: Connection) -> Any:
        """A SQLAlchemy engine for this connection, for readers such as dlt.

        Raise ConnectionUnavailable when the type has no SQLAlchemy dialect
        installed.
        """
        ...

    def probe(self, connection: Connection) -> str:
        """Connect, run a trivial query, and return a short description.

        Must not write anything. Raise ConnectionUnavailable when unreachable.
        """
        ...


def check_settings(
    connection: Connection,
    *,
    required: Iterable[str] = (),
    optional: Iterable[str] = (),
    one_of: Iterable[Iterable[str]] = (),
) -> None:
    """Refuse unknown or missing settings, and enforce exactly-one credential choices.

    ``one_of`` lists groups of keys of which exactly one must be set, such as
    the ways a type can authenticate. Messages name keys, never values.
    """
    groups = [tuple(group) for group in one_of]
    allowed = {*required, *optional, *(key for group in groups for key in group)}
    unknown = sorted(set(connection.settings) - allowed)
    if unknown:
        raise ValueError(
            f"unknown setting(s) {', '.join(unknown)} (allowed: {', '.join(sorted(allowed))})"
        )
    missing = [key for key in required if connection.get(key) is None]
    if missing:
        raise ValueError(f"missing setting(s) {', '.join(missing)}")
    for group in groups:
        present = [key for key in group if connection.get(key) is not None]
        if len(present) != 1:
            choice = " or ".join(group)
            if present:
                raise ValueError(f"set only one of {choice} (found {', '.join(present)})")
            raise ValueError(f"set one of {choice}")


__all__ = [
    "Connection",
    "ConnectionType",
    "ConnectionUnavailable",
    "check_settings",
]
