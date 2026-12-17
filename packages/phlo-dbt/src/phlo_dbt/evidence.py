"""Run evidence for dbt builds: the provider name and the build's artifacts.

``EVIDENCE_PROVIDER`` is the provider named by this package's evidence profile
contribution. The transformer stamps it on its transform and lineage events,
and records the build's ``manifest.json`` and ``run_results.json`` as run
artifacts, so a WAP run that built dbt models satisfies the ``transform``
stage and the ``artifact`` record the contribution requires.
"""

from __future__ import annotations

import hashlib
from pathlib import Path

from phlo.logging import get_logger
from phlo.run_evidence import emit_observation

logger = get_logger(__name__)

EVIDENCE_PROVIDER = "dbt"
_ARTIFACT_FILES = ("manifest.json", "run_results.json")


def _sha256(path: Path) -> str | None:
    try:
        return hashlib.sha256(path.read_bytes()).hexdigest()
    except OSError:
        return None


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
    artifacts = []
    for name in _ARTIFACT_FILES:
        path = artifact_path / name
        checksum = _sha256(path)
        if checksum is None:
            continue
        artifacts.append(
            {
                "artifact_id": f"{attempt}:dbt:{asset_key or 'run'}:{name}",
                "artifact_kind": f"dbt_{name.removesuffix('.json')}",
                "uri": path.resolve().as_uri(),
                "content_type": "application/json",
                "checksum": checksum,
                "resource_identity": {
                    "resource_type": "dbt_artifact",
                    "resource_id": f"{asset_key or 'run'}:{name}",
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
        identity_parts=("artifacts", asset_key, *(item["checksum"] for item in artifacts)),
    )
