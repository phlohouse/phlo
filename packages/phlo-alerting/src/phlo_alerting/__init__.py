"""phlo Alerting package for multi-destination notification management.

This package provides a comprehensive alerting system for phlo pipelines,
supporting multiple notification destinations including Slack, PagerDuty,
and Email. It integrates with the phlo hook system to automatically trigger
alerts on quality check failures and telemetry events.

Examples:
    Basic usage:
        >>> from phlo_alerting import AlertManager, Alert, AlertSeverity
        >>> manager = AlertManager()
        >>> alert = Alert(
        ...     title="Pipeline Failed",
        ...     message="Data quality check failed",
        ...     severity=AlertSeverity.ERROR
        ... )
        >>> manager.send(alert)

"""

from __future__ import annotations

from importlib import import_module
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from phlo_alerting.manager import Alert, AlertManager, AlertSeverity, get_alert_manager
    from phlo_alerting.settings import AlertingSettings, get_settings

_EXPORTS: dict[str, tuple[str, str]] = {
    "Alert": ("phlo_alerting.manager", "Alert"),
    "AlertManager": ("phlo_alerting.manager", "AlertManager"),
    "AlertSeverity": ("phlo_alerting.manager", "AlertSeverity"),
    "get_alert_manager": ("phlo_alerting.manager", "get_alert_manager"),
    "AlertingSettings": ("phlo_alerting.settings", "AlertingSettings"),
    "get_settings": ("phlo_alerting.settings", "get_settings"),
}

__all__ = [
    "AlertManager",
    "Alert",
    "AlertSeverity",
    "AlertingSettings",
    "get_alert_manager",
    "get_settings",
]


def __getattr__(name: str) -> Any:
    target = _EXPORTS.get(name)
    if target is None:
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
    module_name, attr_name = target
    value = getattr(import_module(module_name), attr_name)
    globals()[name] = value
    return value


def __dir__() -> list[str]:
    return sorted([*globals(), *_EXPORTS])
