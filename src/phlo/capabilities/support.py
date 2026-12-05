"""Structured capability support metadata.

CapabilitySupport lets providers advertise optional behaviour without forcing
every implementation to fake advanced semantics; coerce_capability_support
normalises raw payloads or returns all-False defaults.

Shared foundation of phlo.capabilities: resolver, specs, runtime, and plugin base all import it.
Defines the CapabilitySupport contract and imports nothing else from phlo.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import asdict, dataclass
from typing import Any, Literal


@dataclass(frozen=True, slots=True)
class CapabilitySupport:
    """Describe concrete guarantees a provider supports.

    These flags let providers advertise optional behavior without forcing
    every implementation to fake advanced semantics.
    """

    supports_refs: bool = False
    supports_snapshots: bool = False
    supports_schema_evolution: bool = False
    supports_atomic_validation: bool = False
    supports_promote: bool = False
    supports_time_travel: bool = False
    supports_metrics: bool = False
    supports_logs: bool = False
    supports_dashboards: bool = False
    supports_alerts: bool = False
    supports_permissions: bool = False
    supports_attributes: bool = False
    supports_row_delete: bool = False
    supports_snapshot_expiry: bool = False

    def to_dict(self) -> dict[str, bool]:
        """Return the support metadata as a plain dictionary."""
        return asdict(self)


IngestionPolicyApplication = Literal["in_flight", "staged", "none"]


@dataclass(frozen=True, slots=True)
class IngestionSupport:
    """What an ingestion engine lets Phlo do to rows before they are queryable.

    ``in_flight``: Phlo code runs on rows while the engine extracts them, so a
    row transform can be attached before anything is written (phlo-dlt).
    ``staged``: the engine writes to a private staging location, and Phlo reads
    that as Arrow, applies policies, then commits to the table store and removes
    the staged files (phlo-sling).
    ``none``: the engine moves rows straight to their destination without Phlo
    seeing them (a connector-managed sync), so row policies cannot be honoured.
    """

    policy_application: IngestionPolicyApplication = "none"

    @property
    def can_apply_policies(self) -> bool:
        """Whether row-level ingestion policies (``pii``, ``on_schema_change``) can run."""
        return self.policy_application != "none"


def coerce_capability_support(
    value: CapabilitySupport | Mapping[str, Any] | None,
) -> CapabilitySupport:
    """Normalize raw support metadata into ``CapabilitySupport``."""
    if isinstance(value, CapabilitySupport):
        return value
    if value is None:
        return CapabilitySupport()
    if isinstance(value, Mapping):
        allowed_keys = {
            "supports_refs",
            "supports_snapshots",
            "supports_schema_evolution",
            "supports_atomic_validation",
            "supports_promote",
            "supports_time_travel",
            "supports_metrics",
            "supports_logs",
            "supports_dashboards",
            "supports_alerts",
            "supports_permissions",
            "supports_attributes",
        }
        payload = {key: bool(raw_value) for key, raw_value in value.items() if key in allowed_keys}
        return CapabilitySupport(**payload)
    raise TypeError(f"Unsupported capability support payload: {type(value)!r}")
