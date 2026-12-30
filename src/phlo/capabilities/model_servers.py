"""Model servers: programs that run a language model on this computer.

``phlo assistant use here`` finds one, has it get a model that suits the project's
query engine, and points ``assistant:`` in ``phlo.yaml`` at it. A plugin owns each
server and knows its models, so the command and the pages name none of them.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import TYPE_CHECKING, Protocol, runtime_checkable

if TYPE_CHECKING:
    from pathlib import Path


class ModelServerError(RuntimeError):
    """It did not work. The message says why, and is safe to show."""


class ServerTooOldError(ModelServerError):
    """The server that runs here does not know this kind of model yet."""


@dataclass(frozen=True, slots=True)
class LocalModel:
    """A model that a server can get."""

    # As the server calls it.
    name: str
    title: str
    # One sentence for someone who has to choose.
    about: str
    download_bytes: int
    # What it takes while it answers.
    memory_bytes: int
    # The query engines that it was made for. Without any, it writes SQL for all of them.
    engines: tuple[str, ...] = ()


# Told each step in words.
Progress = Callable[[str], None]


@runtime_checkable
class ModelServer(Protocol):
    """One program that runs models."""

    @property
    def title(self) -> str:
        """What people call it."""
        ...

    @property
    def service(self) -> str:
        """The phlo service that runs it, for a project without one of its own."""
        ...

    @property
    def port_setting(self) -> str:
        """The variable with the port of that service on this computer."""
        ...

    @property
    def port(self) -> int:
        """That port, unless the variable says otherwise."""
        ...

    @property
    def stack_address(self) -> str:
        """Where the stack's other containers reach that service, without a path."""
        ...

    @property
    def models(self) -> Sequence[LocalModel]:
        """The models it recommends, the best one for each kind of engine first."""
        ...

    @property
    def model_folder(self) -> Path:
        """Where models are kept on this computer."""
        ...

    def running(self) -> str | None:
        """The address of one that someone runs here already, without a path."""
        ...

    def answers(self, address: str) -> bool:
        """Whether this kind of server answers there."""
        ...

    def program(self) -> Path | None:
        """The program on this computer, or None when phlo has to get it."""
        ...

    def program_bytes(self) -> int:
        """How much getting the program downloads."""
        ...

    def get_program(self, progress: Progress) -> Path:
        """Get the program for this person alone. Raises :class:`ModelServerError`."""
        ...

    def has(self, address: str, model: str) -> bool:
        """Whether the server has the model."""
        ...

    def keeps(self, model: str) -> bool:
        """Whether this computer has the model, also while no server runs."""
        ...

    def get(self, address: str, model: str, progress: Progress) -> None:
        """Get a model. Tried again, it goes on where it stopped."""
        ...

    def reads(self, address: str, model: str, tokens: int, progress: Progress) -> str:
        """The name to ask for, so that the model reads at least so many tokens at a time."""
        ...

    def delete(self, address: str, model: str) -> None:
        """Delete the model that :meth:`reads` named, with what was downloaded for it."""
        ...


def model_for(server: ModelServer, engine: str | None) -> LocalModel:
    """The server's model for this query engine."""
    for model in server.models:
        if engine in model.engines:
            return model
    return next(model for model in server.models if not model.engines)


__all__ = [
    "LocalModel",
    "ModelServer",
    "ModelServerError",
    "Progress",
    "ServerTooOldError",
    "model_for",
]
