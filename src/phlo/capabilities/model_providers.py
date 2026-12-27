"""Model providers: who answers when Observatory asks a language model something.

``assistant:`` in ``phlo.yaml`` names one provider, with the model to ask and,
for a server of your own, its address. A plugin owns each provider and speaks
that server's protocol. Everything phlo asks goes through :meth:`ModelProvider.ask`,
so a page, a prompt or a limit never has to know which provider answers.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any, Literal, Protocol, runtime_checkable


class ModelUnavailable(RuntimeError):
    """The model did not answer. The message is safe to show, and never holds the key."""


@dataclass(frozen=True, slots=True)
class ModelEndpoint:
    """Where the model is and how phlo gets in."""

    # The base address, such as ``http://localhost:11434/v1``.
    address: str
    key: str | None = field(default=None, repr=False)
    # Seconds without a single word before phlo gives up.
    patience: float = 300.0


@dataclass(frozen=True, slots=True)
class ModelTool:
    """Something the model may look up. phlo does it, and tells the model what it found."""

    name: str
    about: str
    # JSON Schema of an object.
    takes: Mapping[str, Any]


@dataclass(frozen=True, slots=True)
class ToolCall:
    """The model asks for one look-up."""

    id: str
    name: str
    given: Mapping[str, Any]


@dataclass(frozen=True, slots=True)
class ModelTurn:
    """One turn of a conversation."""

    who: Literal["person", "model", "tool"]
    text: str = ""
    # What the model asked for in this turn.
    calls: tuple[ToolCall, ...] = ()
    # Which call this answers, when ``who`` is ``tool``.
    call_id: str | None = None
    # What the provider needs back word for word, such as a signed thought.
    # Only that provider reads it, and only while the same answer is worked on.
    kept: Any = None


@dataclass(frozen=True, slots=True)
class ModelQuestion:
    """Everything the model sees, and what its answer must look like."""

    model: str
    # What phlo tells the model about its job.
    task: str
    turns: Sequence[ModelTurn]
    tools: Sequence[ModelTool] = ()
    # It has looked up enough, and has to answer with what it has.
    no_more_calls: bool = False
    # JSON Schema of the answer, for a provider that can hold the model to it.
    shape: Mapping[str, Any] | None = None
    longest: int = 8000


@dataclass(frozen=True, slots=True)
class WebPage:
    """A page on the web that an answer comes from."""

    address: str
    title: str


@dataclass(frozen=True, slots=True)
class ModelAnswer:
    """What came back. Calls mean that the model wants to look something up first."""

    turn: ModelTurn
    # Tokens, or None when the server does not count them.
    read: int | None = None
    wrote: int | None = None
    # It stopped because it reached the longest answer.
    cut_off: bool = False
    # What it read on the web, when it was asked to look there.
    pages: tuple[WebPage, ...] = ()


# Told each piece of the answer as it arrives.
OnWords = Callable[[str], Awaitable[None]]


@runtime_checkable
class ModelProvider(Protocol):
    """One kind of server that answers questions."""

    @property
    def title(self) -> str:
        """What people call it."""
        ...

    @property
    def address(self) -> str | None:
        """Its address, or None when the project has to say where it is."""
        ...

    @property
    def needs_key(self) -> bool:
        """Whether it refuses everyone without a key."""
        ...

    async def models(self, endpoint: ModelEndpoint) -> list[str]:
        """The models it has. Raises :class:`ModelUnavailable`."""
        ...

    async def ask(
        self, endpoint: ModelEndpoint, question: ModelQuestion, on_text: OnWords
    ) -> ModelAnswer:
        """Ask once. Cancelling the task ends the request. Raises :class:`ModelUnavailable`."""
        ...


@runtime_checkable
class WebReader(Protocol):
    """Optional provider capability to answer a question from the web.

    The provider's own servers search and open the pages, so phlo itself visits none.
    """

    async def read_web(
        self, endpoint: ModelEndpoint, question: ModelQuestion, on_text: OnWords
    ) -> ModelAnswer:
        """Ask once, with searches and pages on the web. The question's tools are not used.

        The text is what it says after its last look-up. Raises :class:`ModelUnavailable`.
        """
        ...


def is_hosted(provider: ModelProvider) -> bool:
    """Whether a company runs it, at an address that is always the same."""
    return provider.address is not None


__all__ = [
    "ModelAnswer",
    "ModelEndpoint",
    "ModelProvider",
    "ModelQuestion",
    "ModelTool",
    "ModelTurn",
    "ModelUnavailable",
    "OnWords",
    "ToolCall",
    "WebPage",
    "WebReader",
    "is_hosted",
]
