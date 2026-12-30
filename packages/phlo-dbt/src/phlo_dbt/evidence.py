"""Run evidence for dbt builds: the provider name and the build's artifacts.

``EVIDENCE_PROVIDER`` is the provider named by this package's evidence profile
contribution. The transformer stamps it on its transform and lineage events,
and records the build's ``manifest.json`` and ``run_results.json`` as run
artifacts, so a WAP run that built dbt models satisfies the ``transform``
stage and the ``artifact`` record the contribution requires.
"""

from __future__ import annotations

import hashlib
import json
from typing import TYPE_CHECKING, Any

from phlo.logging import get_logger
from phlo.run_evidence import emit_observation

if TYPE_CHECKING:
    from pathlib import Path

logger = get_logger(__name__)

EVIDENCE_PROVIDER = "dbt"
_ARTIFACT_FILES = ("manifest.json", "run_results.json")


def _sha256(path: Path) -> str | None:
    try:
        return hashlib.sha256(path.read_bytes()).hexdigest()
    except OSError:
        return None


_BUILT_KINDS = ("model.", "seed.", "snapshot.")
_BUILT_STATUSES = {"success", "pass"}


def built_relations(artifact_path: Path, project_id: str) -> list[dict[str, Any]]:
    """The relations the build wrote, as output resources of the run.

    A run that only built dbt models wrote tables all the same; without these
    the run would have no resource evidence. A relation is named without its
    catalog (``schema.table``), so its identity is the same on a run's branch
    and on the published target.
    """
    try:
        results = json.loads((artifact_path / "run_results.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    resources = []
    for result in results.get("results") or ():
        unique_id = str(result.get("unique_id") or "")
        relation = result.get("relation_name")
        if (
            not unique_id.startswith(_BUILT_KINDS)
            or str(result.get("status")) not in _BUILT_STATUSES
            or not isinstance(relation, str)
        ):
            continue
        parts = [part.strip('"`') for part in relation.split(".")]
        name = ".".join(parts[-2:])
        resources.append(
            {
                "resource_kind": "dbt_relation",
                "role": "output",
                "table_name": name,
                "catalog": parts[0] if len(parts) == 3 else None,
                "resource_identity": {
                    "resource_type": "table",
                    "resource_id": name,
                    "tenant": project_id,
                    "attributes": {"dbt_unique_id": unique_id},
                },
            }
        )
    return resources


def emit_build_artifacts(
    *,
    project_id: str | None,
    run_id: str | None,
    attempt: int,
    asset_key: str | None,
    artifact_path: Path,
    status: str,
) -> None:
    """Record the build's dbt artifacts for the run; never raises."""
    if not project_id or not run_id:
        return
    # One run can hold several builds, and a build can be tried again.
    build = asset_key or artifact_path.name
    artifacts = []
    for name in _ARTIFACT_FILES:
        path = artifact_path / name
        checksum = _sha256(path)
        if checksum is None:
            continue
        artifacts.append(
            {
                "artifact_id": f"{attempt}:dbt:{build}:{name}:{checksum[:12]}",
                "artifact_kind": f"dbt_{name.removesuffix('.json')}",
                "uri": path.resolve().as_uri(),
                "content_type": "application/json",
                "checksum": checksum,
                "resource_identity": {
                    "resource_type": "dbt_artifact",
                    "resource_id": f"{build}:{name}",
                    "tenant": project_id,
                    "attributes": {},
                },
            }
        )
    if not artifacts:
        logger.warning("dbt_build_artifacts_missing", artifact_path=str(artifact_path))
        return
    emit_observation(
        project_id=project_id,
        run_id=run_id,
        attempt=attempt,
        observation_type="transform",
        status=status,
        producer="phlo-dbt",
        evidence_provider=EVIDENCE_PROVIDER,
        # The artifacts belong to the transform stage dbt's own events opened.
        tool="dbt",
        asset_key=asset_key,
        artifacts=artifacts,
        resources=built_relations(artifact_path, project_id),
        identity_parts=("artifacts", asset_key, *(item["checksum"] for item in artifacts)),
    )
