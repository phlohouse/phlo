"""The signature that some actions take, made for the person who approves them.

They sign exactly what the route is going to check: which record, at which version, and
their own words. The route refuses anything else, so a mistake here signs nothing away.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable, Mapping
from dataclasses import dataclass
from typing import Any
from uuid import uuid4

from fastapi import Request

from phlo_api.actions.catalogue import SIGNED, Action, Call, call_of, the_action
from phlo_api.actions.sending import send
from phlo_api.errors import ConflictError, ForbiddenError


@dataclass(frozen=True)
class _ToSign:
    action: str
    target_type: str
    target_id: str
    version: str


Arguments = Mapping[str, Any]


async def _read(request: Request, name: str, given: Arguments) -> Any:
    answer = await send(request, call_of(the_action(request.app, name), given, key=uuid4().hex))
    if not answer.ok:
        raise ConflictError(answer.why_not)
    return answer.body


async def _merge(request: Request, given: Arguments) -> _ToSign:
    # What is signed includes what was decided about changed columns, which only a try knows.
    tried = await _read(
        request,
        "branch_trial_merge",
        {
            name: value
            for name, value in given.items()
            if name not in {"reviewer_subject", "review_signature_id", SIGNED}
        },
    )
    if tried["status"] != "succeeded":
        raise ConflictError(
            f"The merge would not work: {tried['details'].get('reason') or tried['status']}."
        )
    return _ToSign(
        "branch.merge",
        "branch",
        f"{given['env']}:{given['branch_name']}->{given['target']}",
        str(tried["details"]["signature_target_version"]),
    )


async def _promote(request: Request, given: Arguments) -> _ToSign:
    now = await _read(request, "staging_candidate", {"env": given["env"]})
    if now["candidate_id"] != given["candidate_id"]:
        raise ConflictError("Staging changed since this was asked. Look at it again.")
    return _ToSign(
        "staging.promote",
        "promotion",
        f"{now['prod_ref']}<-{now['staging_ref']}",
        given["candidate_id"],
    )


async def _solve(request: Request, given: Arguments) -> _ToSign:
    problem = await _problem(request, given)
    return _ToSign(
        "problem.solve", "problem", f"{given['env']}:{given['problem_id']}", problem["version"]
    )


async def _problem(request: Request, given: Arguments) -> dict[str, Any]:
    return await _read(request, "problem", {name: given[name] for name in ("env", "problem_id")})


async def _publish_check(request: Request, given: Arguments) -> _ToSign:
    proposal = await _proposal(request, given)
    return _ToSign(
        "asset.audit.publish",
        "asset_contract",
        f"{given['env']}:{str(given['asset_id']).strip('/')}:{proposal['file_path']}",
        f"{proposal['previous_source_digest']}:{proposal['source_digest']}",
    )


async def _proposal(request: Request, given: Arguments) -> dict[str, Any]:
    names = ("env", "asset_id", "proposal_id")
    return await _read(
        request, "asset_audit_proposal_detail", {name: given[name] for name in names}
    )


# What to sign, and the argument that holds the person's words.
_SIGNS: dict[str, tuple[Callable[[Request, Arguments], Awaitable[_ToSign]], str | None]] = {
    "branch_merge": (_merge, "message"),
    "staging_promote": (_promote, "justification"),
    "problem_solve": (_solve, "what_it_was"),
    "asset_audit_proposal_pull_request": (_publish_check, None),
}
SIGNED_ACTIONS = frozenset(_SIGNS)


async def words_to_sign(request: Request, action: Action, given: Arguments) -> str | None:
    """The words that a signature would carry, or None when it takes no signature."""
    if action.name not in _SIGNS:
        return None
    if action.name == "problem_solve":
        problem = await _problem(request, given)
        return str(given.get("what_it_was") or "") if problem["signature_needed"] else None
    if action.name == "asset_audit_proposal_pull_request":
        proposal = await _proposal(request, given)
        return "I replace the check." if proposal["previous_source_digest"] else None
    words = _SIGNS[action.name][1]
    return str(given.get(words or "") or "")


async def signed(request: Request, action: Action, given: Arguments, words: str) -> dict[str, Any]:
    """The arguments with the signature of whoever sent ``request``."""
    what, field = _SIGNS[action.name]
    if not words.strip():
        raise ConflictError("Say in a few words why you sign this.")
    given = {**given, **({field: words} if field else {})}
    sign = await what(request, given)
    body = {
        "action": sign.action,
        "target_type": sign.target_type,
        "target_id": sign.target_id,
        "target_version": sign.version,
        "meaning": "approved",
        "justification": words,
    }
    answer = await send(
        request,
        Call("POST", "/api/v1/signatures", {}, [], {"Idempotency-Key": uuid4().hex}, body),
    )
    if not answer.ok:
        raise ForbiddenError(answer.why_not)
    return {**given, SIGNED: answer.body[SIGNED]}
