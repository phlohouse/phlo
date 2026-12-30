"""What ``phlo connect`` works with: endpoints the stack offers and the tools that use them.

An *endpoint* is one way into the stack from outside it: a SQL engine, an
Iceberg REST catalogue, the object store behind it, a DuckLake catalogue file.
The package that brings the service registers a :class:`ConnectEndpointProvider`
(capability ``connect_endpoint``); it looks at the project and says whether the
endpoint is there, where it is, and what signing in to it gives.

A *client* is a tool people point at an endpoint: a BI tool, a SQL client, an
engine. A :class:`ConnectClient` has a :class:`ClientRoute` for each endpoint
protocol it can use, in the order it prefers them, which turns an endpoint into a
:class:`ClientRecipe`: the values to type into the tool, the steps, and a snippet.
Core ships recipes for common tools; a package adds a tool, or another way for
one of these to connect, with capability ``connect_client``.

Secret values never appear in an endpoint or a recipe. A field or snippet
names the project secret that holds the value, and only the CLI, on request,
fills it in.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Literal, Protocol, runtime_checkable

if TYPE_CHECKING:
    from phlo.connect.context import ConnectContext

SignIn = Literal["none", "password", "token", "access_key", "file"]
Access = Literal["read", "write"]
ClientCategory = Literal["bi", "sql", "engine"]

# A secret reference inside recipe text: {{secret:NAME}}.
_SECRET_TOKEN = re.compile(r"\{\{secret:([A-Z][A-Z0-9_]*)\}\}")


def secret_ref(name: str) -> str:
    """The token a recipe uses where the value of project secret ``name`` goes."""
    return "{{secret:" + name + "}}"


def secret_names(text: str) -> list[str]:
    """The project secrets ``text`` refers to, in order of first use."""
    seen: list[str] = []
    for match in _SECRET_TOKEN.finditer(text):
        if match.group(1) not in seen:
            seen.append(match.group(1))
    return seen


def fill_secrets(text: str, values: Mapping[str, str] | None = None) -> str:
    """Replace secret tokens with their values, or with ``<NAME>`` when not given."""

    def fill(match: re.Match[str]) -> str:
        name = match.group(1)
        if values is not None and name in values:
            return values[name]
        return f"<{name}>"

    return _SECRET_TOKEN.sub(fill, text)


@dataclass(frozen=True, slots=True)
class ConnectCredential:
    """What a tool signs in with, and what it may then do.

    ``sign_in`` is ``none`` when the endpoint checks nothing, ``password`` for a
    user and password, ``token`` for a bearer token from an identity provider,
    ``access_key`` for a key pair, and ``file`` when access
    is reading a file on this machine. ``secret`` names the project secret that
    holds the password or secret key; ``access`` is what the tool may do once
    connected.
    """

    sign_in: SignIn
    access: Access
    user: str | None = None
    secret: str | None = None


@dataclass(frozen=True, slots=True)
class ConnectEndpoint:
    """One way into the stack from outside it, as the project runs it now."""

    name: str
    protocol: str
    title: str
    url: str
    credential: ConnectCredential
    host: str | None = None
    port: int | None = None
    tls: bool = False
    # Protocol-specific values a recipe needs, such as the catalogue name.
    properties: Mapping[str, str] = field(default_factory=dict)
    # The certificate authority a client must trust when ``tls`` is on.
    ca_file: str | None = None
    # What a person should know before handing this out (write access, no sign-in).
    warnings: tuple[str, ...] = ()
    # How to get narrower access, when the endpoint offers it.
    hints: tuple[str, ...] = ()


@runtime_checkable
class ConnectEndpointProvider(Protocol):
    """Says whether a service's endpoint is in the project, and describes it."""

    def describe(self, context: ConnectContext) -> ConnectEndpoint | None:
        """The endpoint, or None when the service is not part of this stack."""
        ...


@dataclass(frozen=True, slots=True)
class RecipeField:
    """One value to type into the tool. ``value`` may hold secret tokens."""

    label: str
    value: str


@dataclass(frozen=True, slots=True)
class ClientRecipe:
    """How to connect one tool to one endpoint."""

    endpoint: str
    steps: tuple[str, ...]
    fields: tuple[RecipeField, ...] = ()
    snippet: str | None = None
    snippet_language: str | None = None
    notes: tuple[str, ...] = ()
    key_files: tuple[str, ...] = ()
    """Project secrets the steps tell the user to save as a file (a JSON key), by name."""

    def secrets(self) -> list[str]:
        """Every project secret the recipe refers to."""
        text = "\n".join([*(item.value for item in self.fields), *self.steps, self.snippet or ""])
        names = secret_names(text)
        return names + [name for name in self.key_files if name not in names]


class RecipeUnavailable(Exception):
    """The tool cannot use this endpoint in this project; the message says why."""


Render = Callable[[ConnectEndpoint, Mapping[str, ConnectEndpoint]], ClientRecipe]


@dataclass(frozen=True, slots=True)
class ClientRoute:
    """One way a tool connects: how to over one protocol.

    ``render`` gets the chosen endpoint and every endpoint of the project by
    protocol (an Iceberg catalogue recipe also needs the object store), and
    returns the recipe or raises :class:`RecipeUnavailable`. ``description``
    and ``docs_url`` replace the tool's own for this way.
    """

    render: Render
    description: str = ""
    docs_url: str | None = None


@dataclass(frozen=True, slots=True)
class ConnectClient:
    """A tool, and how it connects over each protocol it supports, best first.

    ``limits`` says what keeps the tool from a stack that has none of them, and
    ``instead`` what else gets the data to it.
    """

    name: str
    title: str
    category: ClientCategory
    routes: Mapping[str, ClientRoute]
    description: str = ""
    docs_url: str | None = None
    limits: str = ""
    instead: str = ""

    @property
    def protocols(self) -> tuple[str, ...]:
        """The protocols the tool can use, in the order it prefers them."""
        return tuple(self.routes)
