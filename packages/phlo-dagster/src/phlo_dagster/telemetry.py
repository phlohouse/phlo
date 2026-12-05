"""Write-audit-publish branch telemetry helper, fail-open when phlo-observe is not live."""

from __future__ import annotations

from typing import Any

import phlo.telemetry as phlo_observe


def wap_branch_create(*, branch: str, base_branch: str | None = None, **kwargs: Any) -> Any:
    """Emit ``wap.branch.create`` around branch creation."""
    helper = phlo_observe.integration_helper("phlo_observe.integrations.wap", "wap_branch_create")
    if helper is None:
        return phlo_observe.null_scope()
    try:
        return helper(branch=branch, base_branch=base_branch, **kwargs)
    except Exception:  # noqa: BLE001  # reason: telemetry must never break callers
        return phlo_observe.null_scope()
