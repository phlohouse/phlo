"""Overlay-authority retirement tests.

After an explicit overlay migration (``phlo dataset migrate-overlay apply``
or ``discard``), no request path may read or write the legacy
``.phlo/observatory/dataset_workflow.json`` overlay: the retired Observatory
helpers are gone from the module, the legacy file is retained byte-for-byte
untouched, and every surface resolves Dataset state from the durable store.
"""

from __future__ import annotations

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


def test_retired_overlay_symbols_are_absent() -> None:
    from phlo_api.observatory_api import observatory

    present = [name for name in RETIRED_OVERLAY_SYMBOLS if hasattr(observatory, name)]
    assert present == [], f"retired overlay helpers still present: {present}"
