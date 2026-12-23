"""The commands a page may ask the host to run, and what each may be told."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Annotated, Any

from pydantic import BaseModel, ConfigDict, Field, SecretStr, StringConstraints

# Never starts with a dash, so a name cannot become an option of the command.
_NAME = Annotated[str, StringConstraints(pattern=r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,127}$")]


# An asset's key, or its last part.
_ASSET = Annotated[str, StringConstraints(pattern=r"^[A-Za-z0-9_][A-Za-z0-9_./-]{0,511}$")]


class UnknownHostJob(ValueError):
    """Someone asked for work that is not on the list, or with details that do not fit."""


class _Details(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class Services(_Details):
    """Which services; at least one, because all of them would take the page away too."""

    services: list[_NAME] = Field(min_length=1, max_length=50)


class AlertAddress(_Details):
    """Where alerts go. It holds a password or is one, so it is a secret."""

    url: SecretStr = Field(min_length=1, max_length=2000)


class ATry(_Details):
    """A model to try with a change in it, on a copy of the lake."""

    model: _ASSET
    change: _NAME


class AChange(_Details):
    """A change made in Observatory."""

    change: _NAME


class ATryName(_Details):
    """A try that exists."""

    name: _NAME


class Nothing(_Details):
    """For what needs no details."""


@dataclass(frozen=True, slots=True)
class Command:
    """What to run after ``phlo``. A secret goes in on standard input, never as an argument."""

    arguments: list[str]
    secret_input: str | None = None


@dataclass(frozen=True, slots=True)
class HostJobKind:
    """One entry of the list."""

    name: str
    title: str
    details: type[_Details]
    command: Callable[[Any], Command]
    # Changes the services or the project's files, so nothing else runs beside it.
    alone: bool = True


def _restart(details: Services) -> Command:
    chosen = [word for name in details.services for word in ("--service", name)]
    return Command(["services", "restart", *chosen, "--json"])


KINDS: dict[str, HostJobKind] = {
    kind.name: kind
    for kind in (
        HostJobKind(
            name="services.restart",
            title="Restart services",
            details=Services,
            command=_restart,
        ),
        HostJobKind(
            name="alerts.on",
            title="Turn alerts on",
            details=AlertAddress,
            command=lambda details: Command(
                ["alerts", "on", "--stdin", "--json"], secret_input=details.url.get_secret_value()
            ),
        ),
        HostJobKind(
            name="alerts.off",
            title="Turn alerts off",
            details=Nothing,
            command=lambda _details: Command(["alerts", "off", "--json"]),
        ),
        HostJobKind(
            name="alerts.test",
            title="Send a test alert",
            details=Nothing,
            command=lambda _details: Command(["alerts", "test", "--json"]),
            alone=False,
        ),
        HostJobKind(
            name="changes.try",
            title="Try a change on a copy",
            details=ATry,
            command=lambda details: Command(
                ["try", "run", details.model, "--change", details.change, "--json"]
            ),
            alone=False,
        ),
        HostJobKind(
            name="changes.live",
            title="Put a change live",
            details=AChange,
            command=lambda details: Command(["change", "live", details.change, "--json"]),
        ),
        HostJobKind(
            name="changes.undo",
            title="Undo a change",
            details=AChange,
            command=lambda details: Command(["change", "undo", details.change, "--json"]),
        ),
        HostJobKind(
            name="tries.discard",
            title="Delete a try's copy",
            details=ATryName,
            command=lambda details: Command(["try", "discard", details.name, "--yes", "--json"]),
            alone=False,
        ),
    )
}


def kind_of(name: str) -> HostJobKind:
    """The entry with this name."""
    try:
        return KINDS[name]
    except KeyError:
        raise UnknownHostJob(f"phlo does not run {name!r} for a page.") from None


def checked(name: str, details: dict[str, Any]) -> tuple[HostJobKind, _Details]:
    """The entry with this name and its details, once they fit."""
    kind = kind_of(name)
    try:
        return kind, kind.details.model_validate(details)
    except ValueError as exc:
        raise UnknownHostJob(f"{kind.title}: {_said(exc)}") from None


def _said(exc: ValueError) -> str:
    errors = getattr(exc, "errors", None)
    if not callable(errors):
        return str(exc)
    # Without the value, which may be a password.
    return "; ".join(
        f"{'.'.join(str(part) for part in error['loc'])}: {error['msg']}" for error in errors()[:3]
    )


def shown(details: _Details) -> dict[str, Any]:
    """The details as they may be kept and shown: a secret says only that it was there."""
    return {
        name: None if isinstance(getattr(details, name), SecretStr) else value
        for name, value in details.model_dump(mode="json").items()
    }


def written(details: _Details) -> dict[str, Any]:
    """The details with their secrets, for the request that the host deletes on reading."""
    return {
        name: value.get_secret_value()
        if isinstance(value := getattr(details, name), SecretStr)
        else dumped
        for name, dumped in details.model_dump(mode="json").items()
    }
