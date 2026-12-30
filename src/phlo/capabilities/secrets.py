"""The contract for keeping a project's secrets outside the project directory.

By default a project's generated credentials live in the project: plaintext
in ``.phlo/secrets/.env`` or, opted in, encrypted with SOPS and age in
``.phlo/secrets.sops.env``. A **secret backend** keeps them in an external
secret manager instead. It is opt-in from one ``secrets:`` key in
``phlo.yaml``::

    secrets:
      provider: openbao
      address: https://bao.example.com:8200

``provider`` names the backend; every other key is the backend's own setting,
validated by the backend. Core never names a backend: it loads the one
``provider`` names from the ``phlo.secret_backends`` entry point group of
installed plugins. Plugins also list it in the ``secret_backend`` capability
family so capability listings show it.

phlo reads and writes the whole set of secrets at once, on the host, with
credentials the operator already holds for that secret manager. Containers
never talk to it: they receive the values from phlo when it starts them, as
they do for encrypted secrets.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any, Protocol, runtime_checkable

if TYPE_CHECKING:
    from collections.abc import Mapping
    from pathlib import Path

SECRET_BACKEND_ENTRY_POINT_GROUP = "phlo.secret_backends"


class SecretBackendError(RuntimeError):
    """The secret backend refused a request or cannot be used as configured."""


class SecretBackendUnavailableError(SecretBackendError):
    """This machine has no credential the secret backend accepts.

    The message says which credential the backend looked for and where, so the
    operator can sign in; phlo stops rather than carry on without secrets.
    """


@dataclass(frozen=True, slots=True)
class SecretBackendContext:
    """What a backend needs to find one project's secrets.

    ``settings`` is the ``secrets:`` block of ``phlo.yaml`` without
    ``provider``; ``project_name`` is phlo.yaml ``name`` (or the project
    directory's name), which backends use to derive a default location.
    """

    project_root: Path
    project_name: str
    settings: Mapping[str, Any] = field(default_factory=dict)


@runtime_checkable
class SecretBackend(Protocol):
    """Keeps a project's secrets, as one set of names and values, in a secret manager.

    Every method raises :class:`SecretBackendUnavailableError` when this machine
    holds no credential the manager accepts, and :class:`SecretBackendError` for
    anything else it refuses. Neither message may contain a secret value.
    """

    def validate(self, context: SecretBackendContext) -> None:
        """Reject settings the backend cannot use, without contacting the manager."""
        ...

    def describe(self, context: SecretBackendContext) -> str:
        """Where the secrets live, for people: no credentials, no values."""
        ...

    def read(self, context: SecretBackendContext) -> dict[str, str]:
        """Return every secret; an empty mapping when none have been written yet."""
        ...

    def write(self, context: SecretBackendContext, values: Mapping[str, str]) -> None:
        """Replace the whole set with ``values``.

        Writing the set it already holds should change nothing, so a backend
        that keeps versions does not use one up.
        """
        ...

    def revision(self, context: SecretBackendContext) -> str | None:
        """An opaque id of the current set, or None when the manager keeps no versions.

        Backups record it so a restore can put back the credentials the
        restored data was written with.
        """
        ...

    def read_revision(self, context: SecretBackendContext, revision: str) -> dict[str, str]:
        """Return the set as it was at ``revision``; raise when the manager no longer has it."""
        ...
