"""Fail-closed access to generated project secrets.

`phlo services init` generates every bundled credential per project and keeps
it in the project's secrets (`.phlo/secrets.sops.env`, encrypted, or the older
plaintext `.phlo/secrets/.env`). Settings classes read them, so a missing value
means the project was never initialised or the value was removed. Code that
needs a credential calls :func:`require_secret` instead of falling back to a
well-known default, so a misconfigured project fails with an actionable error
rather than trying a password every reader of this repository knows.
"""

from __future__ import annotations


class MissingSecretError(RuntimeError):
    """Raised when a required credential has not been generated or configured."""

    def __init__(self, name: str) -> None:
        """Name the missing variable and how to create it, never a value."""
        self.name = name
        super().__init__(
            f"{name} is not set. Run `phlo services init` in the project to generate it, "
            f"set it with `phlo secrets set {name}`, or set {name} in the environment."
        )


def require_secret(value: str | None, name: str) -> str:
    """Return ``value`` when it is set; raise :class:`MissingSecretError` otherwise."""
    if value:
        return value
    raise MissingSecretError(name)
