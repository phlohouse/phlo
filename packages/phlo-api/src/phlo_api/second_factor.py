"""The second sign-in step, for the setting that asks for it."""

from __future__ import annotations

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
    if not isinstance(changes, list | tuple):
        return  # whoever takes the changes says what is wrong with them
    named = {str(change).partition("=")[0] for change in changes}
    if _SETTING not in named or not needs_second_factor():
        return
    session = authenticate_request(request).session
    if isinstance(session, AuthenticatedSession) and project_challenge().challenge(session).success:
        return
    raise ForbiddenError(
        f"Changing {_SETTING} needs a sign-in with a second factor from the last five minutes. "
        "Sign in again with one, then try again.",
        code="second_factor_required",
    )


__all__ = ["require_factor_to_change_it"]
