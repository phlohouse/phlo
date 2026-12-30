"""Read ``${NAME}`` references from the environment, then the project's secrets.

The Fivetran API key and secret never sit in pipeline code: a source names
them as ``${NAME}`` references, ``${FIVETRAN_API_KEY}`` and
``${FIVETRAN_API_SECRET}`` unless it says otherwise, and phlo reads them when
the run starts. Inside a phlo container the project's secrets are mounted as
a file that :func:`read_project_secrets` reads; on the host it reads the
project's secrets store. A reference that is not set fails naming
``phlo secrets set``; there is no default value.
"""

from __future__ import annotations

import os
import re
from typing import TYPE_CHECKING

from phlo.exceptions import PhloConfigError

if TYPE_CHECKING:
    from pathlib import Path

REFERENCE = re.compile(r"^\$\{([A-Za-z_][A-Za-z0-9_]*)\}$")


def project_root() -> Path:
    """Return the project root phlo resolved for this process."""
    from phlo.config.env import resolve_project_root

    return resolve_project_root()


def reference_name(value: str) -> str | None:
    """Return the secret a ``${NAME}`` reference names, or None for anything else."""
    match = REFERENCE.match(value.strip()) if isinstance(value, str) else None
    return match.group(1) if match else None


class SecretLookup:
    """Resolve ``${NAME}`` from the process environment, then the project's secrets."""

    def __init__(self, root: Path | None = None) -> None:
        self._root = root
        self._cache: dict[str, str] | None = None

    def get(self, name: str) -> str | None:
        """Return the value of one secret, or None when it is not set anywhere."""
        value = os.environ.get(name)
        if value:
            return value
        if self._cache is None:
            from phlo.config.project_secrets import ProjectSecretsError, read_project_secrets

            phlo_dir = (self._root or project_root()) / ".phlo"
            try:
                self._cache = read_project_secrets(phlo_dir) if phlo_dir.is_dir() else {}
            except ProjectSecretsError as exc:
                raise PhloConfigError(
                    message=f"Cannot read the project's secrets: {exc}",
                    suggestions=["Run `phlo secrets status` to see what is wrong"],
                ) from exc
        return self._cache.get(name) or None

    def resolve(self, reference: str, *, what: str) -> str:
        """Return the value a ``${NAME}`` reference points at.

        Raises: PhloConfigError when ``reference`` is not a reference or the
        secret is not set.
        """
        name = reference_name(reference)
        if name is None:
            raise PhloConfigError(
                message=f"{what} must be a secret reference such as ${{FIVETRAN_API_KEY}}",
                suggestions=["Never put Fivetran credentials in pipeline code"],
            )
        value = self.get(name)
        if value is None:
            raise PhloConfigError(
                message=f"{what}: {name} is not set",
                suggestions=[
                    f"Set it with `phlo secrets set {name}`",
                    "Create an API key in Fivetran under Account settings > API key",
                    "Then restart the services that run this source",
                ],
            )
        return value
