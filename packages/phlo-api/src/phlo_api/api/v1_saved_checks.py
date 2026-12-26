"""Save a proposed check of a table in the project itself.

The file is the one that phlo wrote from the checked rules of the proposal, so
nobody's own code gets into the project here. Where a project has its changes
reviewed, or a check that is there would be replaced, a pull request is the way.
"""

from __future__ import annotations

import asyncio
from pathlib import Path

from fastapi import APIRouter, Query, Request
from phlo.application.discovery import require_capability
from phlo.exceptions import PhloConfigError

from phlo_api.api import v1_assets
from phlo_api.api.operation_controls import (
    audit_operation,
    enforce_rate_limit,
    operation_exclusion,
    project_root,
    require_scope,
)
from phlo_api.api.v1 import _target
from phlo_api.api.v1_audit_proposals import AssetAuditProposal
from phlo_api.api.v1_file_tables import reload_project, write_file
from phlo_api.errors import ConflictError, UnprocessableInputError
from phlo_api.v1_contract import Environment, WireModel

router = APIRouter(tags=["v1 assets"])

_LOCK = asyncio.Lock()


class SavedCheck(WireModel):
    asset_id: str
    check_name: str
    file_path: str


@router.post("/assets/{asset_id:path}/audits/{proposal_id}/save", response_model=SavedCheck)
async def v1_asset_audit_proposal_save(
    request: Request, asset_id: str, proposal_id: str, env: Environment = Query()
) -> SavedCheck:
    """Save a proposed quality check in the project. It runs with the table's next load."""
    auth = require_scope(request, "project:write")
    enforce_rate_limit(auth["subject"], "save_asset_audit_proposal")
    proposal = await v1_assets.v1_asset_audit_proposal_detail(request, asset_id, proposal_id, env)
    if not proposal.can_save:
        raise ConflictError(
            "This check can only go in with a pull request: it takes the place of one that is "
            "there, or the project has its changes reviewed."
        )
    await v1_assets._require_current_audit_schema(request, proposal, env)
    try:
        # Without it the project would no longer load with this file in it.
        require_capability("quality_backend", needed_for="Checks", install_hint="")
    except PhloConfigError as exc:
        raise UnprocessableInputError(str(exc)) from exc
    root = project_root().resolve()
    async with _LOCK:
        with operation_exclusion("asset.check.save", proposal.file_path):
            if await asyncio.to_thread(_save, root, proposal):
                try:
                    await reload_project(_target(request, env).dagster_location)
                except BaseException:
                    (root / proposal.file_path).unlink(missing_ok=True)
                    raise
    saved = SavedCheck(
        asset_id=proposal.asset_id, check_name=proposal.check_name, file_path=proposal.file_path
    )
    await asyncio.to_thread(
        audit_operation,
        operation="v1_save_asset_audit_proposal",
        target=f"{env}:{proposal.asset_id}@{proposal.nessie_ref}",
        dry_run=False,
        auth=auth,
        payload={"proposal_id": proposal_id, "source_digest": proposal.source_digest},
        result=saved.model_dump(mode="json"),
    )
    return saved


def _save(root: Path, proposal: AssetAuditProposal) -> bool:
    """Write the file, unless exactly this one is there already."""
    path = root / proposal.file_path
    if not path.resolve().is_relative_to(root):
        raise ConflictError(f"{proposal.file_path} leads out of the project.")
    if path.exists():
        if path.read_text(encoding="utf-8") == proposal.source:
            return False
        raise ConflictError(
            f"This table already has a check called {proposal.check_name}. Choose another name."
        )
    write_file(path, proposal.source.encode())
    return True
