"""Opt-in backup overlays on service definitions (``backup:`` in service.yaml).

A service declares what it changes when the project turns a backup feature on,
keyed by the feature's name under ``backup:`` in ``phlo.yaml``. Only ``pitr``
exists today. An overlay holds:

``compose``
    Merged into the service's Compose block like the TLS overlay: mappings
    merge, ``volumes``/``secrets``/``ports`` lists are appended, anything else
    replaces.
``command_args``
    Appended to the service's command (after any TLS overlay), so two opt-in
    features that both pass server flags compose. ``command_default`` is the
    command to start from when the service has none.

With the feature off, services come back untouched, so the render is identical
to a project that never heard of it. Nothing here names a service: the
PostgreSQL package declares its WAL archiving in its own service.yaml.
"""

from __future__ import annotations

import copy
from collections.abc import Mapping
from dataclasses import replace
from typing import TYPE_CHECKING, Any

from phlo.plugins.compose.tls import _merge

if TYPE_CHECKING:
    from phlo.plugins.discovery.services import ServiceDefinition

FEATURES = ("pitr",)


def enabled_features(config: Mapping[str, Any] | None) -> list[str]:
    """The backup features ``phlo.yaml`` turns on, in a stable order."""
    block = (config or {}).get("backup")
    if not isinstance(block, Mapping):
        return []
    found = []
    for feature in FEATURES:
        value = block.get(feature)
        if value is True or (isinstance(value, Mapping) and value.get("enabled") is True):
            found.append(feature)
    return found


def _overlay(service: ServiceDefinition, overlay: Mapping[str, Any]) -> ServiceDefinition:
    compose = copy.deepcopy(service.compose)
    if overlay.get("compose"):
        compose = _merge(compose, overlay["compose"])
    args = list(overlay.get("command_args") or [])
    if args:
        command = compose.get("command") or list(overlay.get("command_default") or [])
        if not isinstance(command, list) or not command:
            raise ValueError(
                f"{service.name}: backup overlay adds command_args but the service has no "
                "command list and the overlay gives no command_default"
            )
        compose["command"] = [*command, *args]
    return replace(service, compose=compose)


def apply_backup_overlays(
    services: list[ServiceDefinition], config: Mapping[str, Any] | None
) -> list[ServiceDefinition]:
    """Return ``services`` with every enabled feature's overlay applied."""
    features = enabled_features(config)
    if not features:
        return services
    result = []
    for service in services:
        for feature in features:
            overlay = (service.backup or {}).get(feature)
            if isinstance(overlay, Mapping):
                service = _overlay(service, overlay)
        result.append(service)
    return result


def pitr_capable(services: list[ServiceDefinition]) -> list[str]:
    """Services whose ``pitr`` overlay makes them archive WAL (they declare the label)."""
    from phlo.backup.capabilities import PITR_LABEL

    found = []
    for service in services:
        overlay = (service.backup or {}).get("pitr")
        labels = ((overlay or {}).get("compose") or {}).get("labels") or {}
        if isinstance(overlay, Mapping) and PITR_LABEL in labels:
            found.append(service.name)
    return sorted(found)
