"""Read ``${NAME}`` references from the environment, then the project's secrets.

Credentials never sit in pipeline code: a source names them as ``${NAME}``
and phlo reads them when the run starts. Inside a phlo container the
project's secrets are mounted as a file that :func:`read_project_secrets`
reads; on the host it reads the project's secrets store. A reference that
is not set fails the run naming ``phlo secrets set``; there is no default.
"""

from __future__ import annotations

import os
import re
from typing import TYPE_CHECKING, Any

from phlo.exceptions import PhloConfigError

if TYPE_CHECKING:
    from collections.abc import Mapping
    from pathlib import Path

_REFERENCE = re.compile(r"\$\{([A-Za-z_][A-Za-z0-9_]*)\}")


def project_root() -> Path:
    """Return the project root phlo resolved for this process."""
    from phlo.config.env import resolve_project_root

    return resolve_project_root()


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

    def expand(self, value: str, *, what: str) -> str:
        """Replace every ``${NAME}`` in ``value``; fail naming the first missing one."""
        missing: list[str] = []

        def replace(match: re.Match[str]) -> str:
            found = self.get(match.group(1))
            if found is None:
                missing.append(match.group(1))
                return ""
            return found

        expanded = _REFERENCE.sub(replace, value)
        if missing:
            raise PhloConfigError(
                message=f"{what}: {', '.join(sorted(set(missing)))} is not set",
                suggestions=[
                    f"Set it with `phlo secrets set {missing[0]}`",
                    "Then restart the services that run this source",
                ],
            )
        return expanded

    def expand_mapping(self, values: Mapping[str, Any], *, what: str) -> dict[str, Any]:
        """Expand every string value of a mapping."""
        return {
            key: self.expand(value, what=what) if isinstance(value, str) else value
            for key, value in values.items()
        }


def references(value: str) -> list[str]:
    """Return the secret names a string refers to."""
    return _REFERENCE.findall(value)
