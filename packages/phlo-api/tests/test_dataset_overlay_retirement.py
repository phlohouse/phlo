"""Overlay-authority retirement tests.

After an explicit overlay migration (``phlo dataset migrate-overlay apply``
or ``discard``), no request path may read or write the legacy
``.phlo/observatory/dataset_workflow.json`` overlay: the retired Observatory
helpers are gone from the module, the legacy file is retained byte-for-byte
untouched, and every surface resolves Dataset state from the durable store.
"""

from __future__ import annotations

import json
from pathlib import Path

from click.testing import CliRunner

from phlo.cli.commands.dataset import dataset_group
from security_test_support import authenticated_client  # noqa: F401

RETIRED_OVERLAY_SYMBOLS = (
    "_load_dataset_workflow_state",
    "_write_dataset_workflow_state",
    "_dataset_workflow_write_lock",
    "_workflow_dataset_overlay",
    "_workflow_candidate_overlay",
    "_dataset_workflow_path",
    "_publication_state",
)

LEGACY_OVERLAY: dict = {
    "datasets": {
        "gold.customer_health": {
            "publication_state": "published",
            "approval_state": "approved",
            "owner": "alice",
        }
    },
    "candidates": {},
    "config": {"default_owner": "ops"},
}


def _migrate(
    tmp_path: Path,
    overlay: Path,
    *args: str,
) -> dict:
    from phlo_api.observatory_api import observatory

    observatory._clear_read_model_cache()
    env = {"PHLO_PROJECT_PATH": str(tmp_path)}
    plan_path = tmp_path / "PLAN.json"
    planned = CliRunner().invoke(
        dataset_group,
        [
            "migrate-overlay",
            "plan",
            "--json",
            "--source",
            str(overlay),
            "--output",
            str(plan_path),
        ],
        env=env,
    )
    assert planned.exit_code == 0, planned.output
    document = json.loads(plan_path.read_text(encoding="utf-8"))
    assert json.loads(planned.stdout)["data"] == document

    applied = CliRunner().invoke(
        dataset_group,
        [
            "migrate-overlay",
            *args,
            "--json",
            "--source",
            str(overlay),
            "--plan",
            str(plan_path),
            "--digest",
            document["plan_digest"],
        ],
        env=env,
    )
    assert applied.exit_code == 0, applied.output
    return json.loads(applied.output)["data"]


def test_retired_overlay_symbols_are_absent() -> None:
    from phlo_api.observatory_api import observatory

    present = [name for name in RETIRED_OVERLAY_SYMBOLS if hasattr(observatory, name)]
    assert present == [], f"retired overlay helpers still present: {present}"


def _asset(asset_id: str):
    from phlo_api.observatory_api.observatory_models import ObservatoryAsset

    return ObservatoryAsset(id=asset_id, name=asset_id, group=asset_id.split(".")[0], metadata={})
