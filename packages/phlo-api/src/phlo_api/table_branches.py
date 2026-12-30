"""Finds the branches of the project's tables, whichever package keeps them.

The API never talks to a catalogue product. It takes the project's ``catalog`` capability and
uses it when the provider keeps branches (:mod:`phlo.capabilities.table_branches`) and the
tables are really in it. A project without such a provider has no branches at all.
"""

from __future__ import annotations

from collections.abc import Awaitable

from fastapi import HTTPException
from phlo.application.discovery import discover_capabilities
from phlo.capabilities import get_capability_registry, resolve_capability
from phlo.capabilities.table_branches import (
    BranchActionName,
    BranchAnswerUnreadable,
    BranchesUnavailable,
    BranchMissing,
    BranchMoved,
    BranchPoint,
    BranchRefused,
    KeepsBranches,
    TableBranches,
)

from phlo_api.errors import (
    BackendUnavailableError,
    BadGatewayError,
    NotFoundError,
    UnprocessableInputError,
)

NO_BRANCHES = "This project's tables have no branches: its catalogue keeps one live copy."


def project_branches() -> TableBranches | None:
    """The branches of this project's tables, or None where there is one live copy."""
    registry = get_capability_registry()
    if not registry.list("catalog") or not registry.list("table_store"):
        discover_capabilities()
    catalog = resolve_capability("catalog")
    if catalog is None or not isinstance(catalog.provider, KeepsBranches):
        return None
    store = resolve_capability("table_store")
    if store is not None and not store.support.supports_refs:
        # The catalogue runs beside a store that does not use it, so no table is on a branch.
        return None
    return catalog.provider.table_branches()


def tables_have_branches() -> bool:
    return project_branches() is not None


def require_branches(action: BranchActionName | None = None) -> TableBranches:
    """The branches, or a refusal that says there are none, or that this can't be done there."""
    found = project_branches()
    if found is None:
        raise UnprocessableInputError(NO_BRANCHES)
    if action is not None and action not in found.actions:
        raise UnprocessableInputError(f"{found.title} cannot do this with a branch.")
    return found


async def told[T](answer: Awaitable[T]) -> T:
    """Wait for the provider, and answer its refusals with the status that fits each."""
    try:
        return await answer
    except BranchesUnavailable as exc:
        raise BackendUnavailableError(str(exc)) from exc
    except BranchAnswerUnreadable as exc:
        raise BadGatewayError(str(exc)) from exc
    except BranchMissing as exc:
        raise NotFoundError(str(exc)) from exc
    except BranchMoved as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except BranchRefused as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


async def branch_point(name: str) -> BranchPoint | None:
    """One branch or tag as it is now, or None when there is none of that name."""
    return await told(require_branches().point(name))


def keeps_the_tables(catalog: str) -> bool:
    """Whether a run that names this catalogue wrote to the one that the project has now."""
    found = resolve_capability("catalog")
    return found is not None and found.name == catalog
