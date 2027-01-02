"""phlo.security: regulated access control namespace.

Submodules:
    mode: regulated mode detection (PHLO_REGULATED env var).
    adapters: SurfaceOperation, RegulatedSurfaceAdapter, EnforcementResult types.
    enforcement: EnforcementContext singleton and enforce() core function.
    gating: which services a stack may run in regulated mode.
    validation: startup validation for regulated mode.
"""

from __future__ import annotations

from phlo.security.adapters import (
    EnforcementResult,
    RegulatedSurfaceAdapter,
    SurfaceActivationStatus,
    SurfaceOperation,
)
from phlo.security.enforcement import EnforcementContext, enforce, would_allow
from phlo.security.gating import validate_service_selection
from phlo.security.mode import is_regulated
from phlo.security.production_preflight import (
    ProductionReadinessCheck,
    ProductionReadinessCheckId,
    ProductionReadinessReport,
    ProductionReadinessState,
    load_effective_environment,
    run_production_readiness,
)
from phlo.security.validation import (
    RegulatedModeError,
    RegulatedModeValidationReport,
    RegulatedValidationError,
    RegulatedValidationReport,
    require_regulated_validation,
    run_regulated_validation,
)

__all__ = [
    "EnforcementContext",
    "EnforcementResult",
    "ProductionReadinessCheck",
    "ProductionReadinessCheckId",
    "ProductionReadinessReport",
    "ProductionReadinessState",
    "RegulatedModeError",
    "RegulatedModeValidationReport",
    "RegulatedSurfaceAdapter",
    "RegulatedValidationError",
    "RegulatedValidationReport",
    "SurfaceActivationStatus",
    "SurfaceOperation",
    "enforce",
    "is_regulated",
    "load_effective_environment",
    "require_regulated_validation",
    "run_production_readiness",
    "run_regulated_validation",
    "validate_service_selection",
    "would_allow",
]
