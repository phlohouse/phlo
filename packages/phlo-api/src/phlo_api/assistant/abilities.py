"""What the person who asks may read and do, so that the model offers nothing else."""

from __future__ import annotations

import asyncio
from dataclasses import dataclass

from fastapi import HTTPException, Request
from phlo.hostjobs import store

from phlo_api.api.operation_controls import project_root, require_scope
from phlo_api.api.page_origin import why_not_from_here


@dataclass(frozen=True, slots=True)
class Abilities:
    """What one person may do from the page that they ask on."""

    # The project's code, and changes to its models.
    code: bool = False
    # Its data files, and loading tables.
    data: bool = False
    loads: bool = False
    # Changing any other file, and commands: only at the lakehouse's own computer.
    here: bool = False
    # Why one of the last two is not possible, in a sentence.
    why_not_here: str = ""


async def abilities_of(request: Request) -> Abilities:
    """What whoever sent ``request`` may do now."""
    if not has_scope(request, "project:write"):
        return Abilities(why_not_here="Their role may not change the project.")
    if not has_scope(request, "admin"):
        return Abilities(code=True, why_not_here="Only an administrator may do that.")
    root = project_root()
    helper = await asyncio.to_thread(store.helper_state, root)
    if helper is None or not helper.is_there:
        return Abilities(
            code=True,
            data=True,
            why_not_here="phlo's helper does not run on the lakehouse's computer. "
            "`phlo helper start` starts it there.",
        )
    why = await asyncio.to_thread(why_not_from_here, request, require_scope(request, "admin"), root)
    return Abilities(code=True, data=True, loads=True, here=why is None, why_not_here=why or "")


def has_scope(request: Request, scope: str) -> bool:
    """Whether whoever sent ``request`` has this right."""
    try:
        require_scope(request, scope)
    except HTTPException as exc:
        if exc.status_code not in {401, 403}:
            raise
        return False
    return True
