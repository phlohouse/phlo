"""What the ``alerts:`` setting does: resolve destinations, deliver events.

See :mod:`phlo.alerts` for the setting itself."""

from __future__ import annotations

import os
import re
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from phlo.capabilities.alerts import (
    ALERT_KINDS,
    AlertDeliveryError,
    AlertDestination,
    AlertEvent,
    AlertSource,
)
from phlo.logging_context import get_logger

logger = get_logger(__name__)

__all__ = [
    "ALERT_KINDS",
    "AlertDeliveryError",
    "AlertEvent",
    "AlertsConfigError",
    "ResolvedDestination",
    "alerts_enabled",
    "approval_events",
    "collect_source_events",
    "notify",
    "redact",
    "resolve_destinations",
]

_REFERENCE = re.compile(r"\$\{([A-Za-z_][A-Za-z0-9_]*)\}")
# Recovery follows the kind it recovers from; a test always goes out.
_FOLLOWS = {"service_recovered": "service_unhealthy"}


class AlertsConfigError(ValueError):
    """The ``alerts:`` setting cannot be used as written."""


@dataclass(frozen=True)
class ResolvedDestination:
    """One configured URL and the destination that will deliver to it."""

    url: str
    destination_name: str
    destination: AlertDestination

    @property
    def label(self) -> str:
        """The URL with credentials and path removed, safe to print."""
        return redact(self.url)


def redact(url: str) -> str:
    """Show only the scheme and host of a URL, which may carry a credential."""
    try:
        parts = urlsplit(url)
    except ValueError:
        return "<invalid url>"
    host = parts.hostname or ""
    try:
        port = parts.port
    except ValueError:
        port = None
    if port:
        host = f"{host}:{port}"
    return f"{parts.scheme}://{host}" if parts.scheme else "<invalid url>"


def _project_root(project_root: Path | None) -> Path:
    from phlo.config.project import _default_project_root

    return project_root or _default_project_root()


def _config(project_root: Path | None):
    from phlo.config.project import load_project_model

    return load_project_model(_project_root(project_root)).alerts


def alerts_enabled(project_root: Path | None = None) -> bool:
    """Whether ``phlo.yaml`` turns alerting on."""
    return _config(project_root) is not None


def _secret_lookup(project_root: Path):
    """Read ``${NAME}`` from the process environment, then the project's secrets.

    Inside a phlo container the project's secrets are already in the
    environment; on the host the CLI reads them from the project.
    """
    cache: dict[str, str] | None = None

    def lookup(name: str) -> str | None:
        nonlocal cache
        value = os.environ.get(name)
        if value:
            return value
        if cache is None:
            from phlo.config.project_secrets import ProjectSecretsError, read_project_secrets

            phlo_dir = project_root / ".phlo"
            try:
                cache = read_project_secrets(phlo_dir) if phlo_dir.is_dir() else {}
            except ProjectSecretsError as exc:
                raise AlertsConfigError(
                    f"alerts: cannot read the project's secrets: {exc}"
                ) from exc
        return cache.get(name) or None

    return lookup


def _expand(raw: str, lookup) -> str:
    missing: list[str] = []

    def replace(match: re.Match[str]) -> str:
        value = lookup(match.group(1))
        if value is None:
            missing.append(match.group(1))
            return ""
        return value

    url = _REFERENCE.sub(replace, raw)
    if missing:
        names = ", ".join(sorted(set(missing)))
        raise AlertsConfigError(
            f"alerts: {names} is not set. Set it with `phlo secrets set {missing[0]}` "
            "and restart the services that send alerts."
        )
    return url


def _destinations() -> list[tuple[str, AlertDestination]]:
    from phlo.capabilities.registry import get_capability_registry

    return [
        (spec.name, spec.provider) for spec in get_capability_registry().list("alert_destination")
    ]


def _ensure_discovered() -> None:
    """Load installed destination and source plugins when nothing has yet."""
    if _destinations():
        return
    from phlo.application.discovery import discover_capabilities

    discover_capabilities()


def resolve_destinations(project_root: Path | None = None) -> list[ResolvedDestination]:
    """Resolve every ``alerts.to`` URL to the destination that will deliver to it.

    Raises AlertsConfigError when alerting is off, a secret is missing, or a
    URL is one no installed destination recognises or accepts.
    """
    root = _project_root(project_root)
    config = _config(root)
    if config is None:
        raise AlertsConfigError("alerts: is not set in phlo.yaml, so alerting is off.")
    _ensure_discovered()
    installed = _destinations()
    lookup = _secret_lookup(root)
    resolved: list[ResolvedDestination] = []
    for position, raw in enumerate(config.to, start=1):
        url = _expand(raw, lookup)
        scores = [(provider.match(url), name, provider) for name, provider in installed]
        scores = [item for item in scores if item[0] > 0]
        if not scores:
            available = ", ".join(sorted(name for name, _ in installed)) or "none installed"
            raise AlertsConfigError(
                f"alerts.to[{position}] ({redact(url)}): no installed alert destination "
                f"recognises this URL (installed: {available})."
            )
        scores.sort(key=lambda item: (-item[0], item[1]))
        if len(scores) > 1 and scores[0][0] == scores[1][0]:
            raise AlertsConfigError(
                f"alerts.to[{position}] ({redact(url)}): destinations {scores[0][1]} and "
                f"{scores[1][1]} both claim this URL equally."
            )
        _, name, provider = scores[0]
        try:
            provider.check(url)
        except ValueError as exc:
            raise AlertsConfigError(f"alerts.to[{position}] ({redact(url)}): {exc}") from exc
        resolved.append(ResolvedDestination(url=url, destination_name=name, destination=provider))
    return resolved


def _wanted(event: AlertEvent, kinds: Iterable[str]) -> bool:
    if event.kind == "test":
        return True
    return _FOLLOWS.get(event.kind, event.kind) in set(kinds)


def _project_name(root: Path) -> str | None:
    from phlo.config.project import load_project_model

    return load_project_model(root).name


def notify(
    events: Iterable[AlertEvent],
    project_root: Path | None = None,
    *,
    destination: str | None = None,
) -> int:
    """Send each event the ``alerts:`` setting asks for to every destination.

    ``destination`` limits delivery to destinations of that name (e.g. ``slack``).

    Returns how many events were sent. Does nothing when alerting is off.
    Every destination is tried; if any failed, raises AlertDeliveryError
    afterwards so the caller retries rather than losing the alert.
    """
    root = _project_root(project_root)
    config = _config(root)
    if config is None:
        return 0
    wanted = [event for event in events if _wanted(event, config.events)]
    if not wanted:
        return 0
    destinations = [
        target
        for target in resolve_destinations(root)
        if destination is None or target.destination_name == destination
    ]
    if not destinations:
        raise AlertsConfigError(f"alerts: no destination named {destination!r} in phlo.yaml.")
    project = _project_name(root)
    failures: list[str] = []
    for event in wanted:
        if event.project is None and project:
            event = _with_project(event, project)
        for target in destinations:
            try:
                target.destination.send(target.url, event)
            except Exception as exc:  # one destination must not block the others
                failures.append(f"{target.label}: {exc}")
                logger.error(
                    "alert_delivery_failed",
                    destination=target.destination_name,
                    target=target.label,
                    kind=event.kind,
                    key=event.key,
                    error=str(exc),
                )
            else:
                logger.info(
                    "alert_sent",
                    destination=target.destination_name,
                    target=target.label,
                    kind=event.kind,
                    key=event.key,
                )
    if failures:
        raise AlertDeliveryError("Alert delivery failed: " + "; ".join(failures))
    return len(wanted)


def _with_project(event: AlertEvent, project: str) -> AlertEvent:
    from dataclasses import replace

    return replace(event, project=project)


def approval_events(
    project_root: Path, state: Mapping[str, Any]
) -> tuple[list[AlertEvent], dict[str, Any]]:
    """One event per WAP candidate newly waiting for a person's decision."""
    from phlo.wap_approval import pending_approvals

    seen = set(state.get("waiting") or [])
    events: list[AlertEvent] = []
    waiting: list[str] = []
    for item in pending_approvals(project_root):
        key = f"{item['run_id']}:{item['candidate']}"
        waiting.append(key)
        if key in seen:
            continue
        required = ", ".join(item.get("required_by") or []) or "approve="
        events.append(
            AlertEvent(
                kind="approval_waiting",
                key=f"approval:{key}",
                title=f"Waiting for approval: {item.get('staging_ref') or item['run_id']}",
                message=(
                    f"WAP run {item['run_id']} passed its checks and is held before publish "
                    f"({required}). Review it with `phlo wap approve {item['run_id']}` or "
                    f"`phlo wap reject {item['run_id']}`."
                ),
                severity="warning",
                subject=item.get("target_ref"),
                run_id=item.get("dagster_run_id"),
                details={"wap_run_id": item["run_id"], "candidate": item["candidate"]},
            )
        )
    return events, {"waiting": waiting}


def collect_source_events(
    state: Mapping[str, Any], project_root: Path | None = None
) -> tuple[list[AlertEvent], dict[str, Any]]:
    """Ask approvals and every installed alert source what changed.

    ``state`` is what this returned last time; keep the returned state only
    after the events were delivered. A source that fails is logged and keeps
    its previous state, so one broken source does not silence the others.
    """
    from phlo.capabilities.registry import get_capability_registry

    root = _project_root(project_root)
    config = _config(root)
    events: list[AlertEvent] = []
    new_state: dict[str, Any] = {}
    if config is not None and "approval_waiting" in config.events:
        found, new_state["approvals"] = approval_events(root, state.get("approvals") or {})
        events.extend(found)
    _ensure_discovered()
    for spec in get_capability_registry().list("alert_source"):
        source: AlertSource = spec.provider
        previous = state.get(f"source:{spec.name}") or {}
        try:
            found, kept = source.collect(previous)
        except Exception:
            logger.exception("alert_source_failed", source=spec.name)
            new_state[f"source:{spec.name}"] = previous
            continue
        events.extend(found)
        new_state[f"source:{spec.name}"] = kept
    return events, new_state
