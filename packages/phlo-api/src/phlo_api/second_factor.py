"""The second sign-in step, for what asks for it."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from fastapi import Request
from phlo.capabilities.interfaces import AuthenticatedSession
from phlo.compliance.signatures.step_up import project_challenge
from phlo.security.mode import needs_second_factor

from phlo_api.api.authentication import authenticate_request
from phlo_api.errors import ForbiddenError

_SETTING = "api.second_factor"


def require_factor_to_change_it(request: Request, changes: Any) -> None:
    """Refuse to change the setting without the second factor that it asks for.

    ``changes`` are written as ``phlo settings set`` takes them.
    """
    if not _names_it(changes) or not lacks_factor(request):
        return
    raise ForbiddenError(
        f"Changing {_SETTING} needs a sign-in with a second factor from the last five minutes. "
        "Sign in again with one, then try again.",
        code="second_factor_required",
    )


def _names_it(changes: Any) -> bool:
    # Whoever takes the changes says what is wrong with them.
    return isinstance(changes, list | tuple) and _SETTING in {
        str(change).partition("=")[0] for change in changes
    }


def lacks_factor(request: Request) -> bool:
    """Whether the project asks for a recent second factor and this sign-in has none."""
    if not needs_second_factor():
        return False
    session = authenticate_request(request).session
    return not (
        isinstance(session, AuthenticatedSession) and project_challenge().challenge(session).success
    )


def takes_factor(action: str, given: Mapping[str, Any]) -> bool:
    """Whether an action is refused without the second factor, besides those that are signed."""
    if action == "settings.set":
        return _names_it(given.get("changes"))
    if action == "asset_materialize":
        return given.get("mode") == "full" and not given.get("dry_run")
    return action in {"admin_access_change", "table_rollback"}


__all__ = ["lacks_factor", "require_factor_to_change_it", "takes_factor"]
