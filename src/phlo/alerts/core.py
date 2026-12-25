"""What the ``alerts:`` setting does: resolve destinations, deliver events.

See :mod:`phlo.alerts` for the setting itself."""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any

from phlo.capabilities.alerts import (
    ALERT_KINDS,
    AlertDeliveryError,
    AlertDestination,
    AlertEvent,
    AlertSource,
)
from phlo.config.secret_references import redact
from phlo.failed_rows import without_rows
from phlo.logging_context import get_logger

if TYPE_CHECKING:
    from phlo.config_schema import AlertsConfig

logger = get_logger(__name__)

__all__ = [
    "ALERTS_REFERENCE",
    "ALERTS_SECRET",
    "ALERT_KINDS",
    "AlertDeliveryError",
    "AlertEvent",
    "AlertsConfigError",
    "ResolvedDestination",
    "alerts_by_hand",
    "alerts_enabled",
    "alerts_setting",
    "approval_events",
    "collect_source_events",
    "notify",
    "redact",
    "resolve_destinations",
    "send_test",
]

# Recovery follows the kind it recovers from; a test always goes out.
_FOLLOWS = {"service_recovered": "service_unhealthy", "computer_recovered": "computer_low"}


# The project secret that `phlo alerts on` keeps the address in.
ALERTS_SECRET = "ALERTS_URL"
ALERTS_REFERENCE = f"${{{ALERTS_SECRET}}}"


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


def _project_root(project_root: Path | None) -> Path:
    from phlo.config.project import _default_project_root

    return project_root or _default_project_root()


def _config(project_root: Path | None):
    from phlo.config.project import load_project_model

    return load_project_model(_project_root(project_root)).alerts


def alerts_setting(project_root: Path):
    """The ``alerts:`` setting as phlo.yaml has it now, for a process that outlives a change."""
    from phlo.config.project_file import read_project_document
    from phlo.config_schema import AlertsConfig

    value = read_project_document(project_root).get("alerts")
    return None if value is None else AlertsConfig.model_validate(value)


def alerts_by_hand(setting: AlertsConfig) -> bool:
    """Whether someone wrote more than ``phlo alerts on`` writes, which it must not replace."""
    return setting.model_dump() != type(setting).model_validate(ALERTS_REFERENCE).model_dump()


def alerts_enabled(project_root: Path | None = None) -> bool:
    """Whether ``phlo.yaml`` turns alerting on."""
    return _config(project_root) is not None


def _secret_lookup(project_root: Path):
    """Read ``${NAME}`` from the process environment, then the project's secrets."""
    from phlo.config.secret_references import project_secret_lookup

    return project_secret_lookup(project_root)


def _expand(raw: str, lookup) -> str:
    from phlo.config.secret_references import SecretReferenceError, expand_references

    try:
        return expand_references(raw, lookup)
    except SecretReferenceError as exc:
        if not exc.missing:
            raise AlertsConfigError(f"alerts: {exc}") from exc
        raise AlertsConfigError(
            f"alerts: {', '.join(exc.missing)} is not set. Set it with "
            f"`phlo secrets set {exc.missing[0]}` and restart the services that send alerts."
        ) from exc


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
    lookup = _secret_lookup(root)
    return [
        _resolve(_expand(raw, lookup), f"alerts.to[{position}]")
        for position, raw in enumerate(config.to, start=1)
    ]


def _resolve(url: str, where: str) -> ResolvedDestination:
    """The installed destination that delivers to ``url``; ``where`` names it in errors."""
    _ensure_discovered()
    installed = _destinations()
    scores = [(provider.match(url), name, provider) for name, provider in installed]
    scores = [item for item in scores if item[0] > 0]
    if not scores:
        available = ", ".join(sorted(name for name, _ in installed)) or "none installed"
        raise AlertsConfigError(
            f"{where} ({redact(url)}): no installed alert destination "
            f"recognises this URL (installed: {available})."
        )
    scores.sort(key=lambda item: (-item[0], item[1]))
    if len(scores) > 1 and scores[0][0] == scores[1][0]:
        raise AlertsConfigError(
            f"{where} ({redact(url)}): destinations {scores[0][1]} and "
            f"{scores[1][1]} both claim this URL equally."
        )
    _, name, provider = scores[0]
    try:
        provider.check(url)
    except ValueError as exc:
        raise AlertsConfigError(f"{where} ({redact(url)}): {exc}") from exc
    return ResolvedDestination(url=url, destination_name=name, destination=provider)


def send_test(url: str, project_root: Path | None = None) -> ResolvedDestination:
    """Send a test to an address that ``alerts:`` does not hold yet."""
    target = _resolve(url, "the address")
    event = AlertEvent(
        kind="test",
        key="test",
        title="phlo can reach you here",
        message="This is a test. From now on phlo tells you here when something goes wrong.",
        severity="info",
        project=_project_name(_project_root(project_root)),
    )
    try:
        target.destination.send(target.url, event)
    except AlertDeliveryError as exc:
        raise AlertDeliveryError(f"{target.label}: {exc}") from exc
    return target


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
            event = replace(event, project=project)
        # Rows are data: they stay in the project, not in a chat or a mailbox.
        event = replace(event, message=without_rows(event.message))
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


def late_file_events(
    project_root: Path, state: Mapping[str, Any]
) -> tuple[list[AlertEvent], dict[str, Any]]:
    """One event per table made from files that no new file arrived for in time."""
    from phlo.operations.csv_table import FOLDER, files_late, read_contract

    said = dict(state.get("late") or {})
    late: dict[str, str] = {}
    events: list[AlertEvent] = []
    for path in sorted((project_root / FOLDER).glob("*.yml")):
        try:
            spec = read_contract(path)
            overdue = files_late(project_root, spec, datetime.now(UTC))
        except (OSError, ValueError):
            # Loading such a table fails, and that raises an alert of its own.
            logger.warning("late_files_unreadable", file=path.name, exc_info=True)
            if path.stem in said:
                late[path.stem] = said[path.stem]
            continue
        if overdue is None:
            continue
        since = overdue.since.isoformat(timespec="seconds")
        late[spec.table] = since
        if said.get(spec.table) == since:
            continue
        last = (
            f"The last one is from {overdue.since:%d %b %Y, %H:%M} UTC."
            if overdue.has_files
            else "There is none yet."
        )
        events.append(
            AlertEvent(
                kind="check_failed",
                key=f"late_files:{spec.table}:{since}",
                title=f"No new {spec.table} arrived",
                message=(
                    f"A new file was due in {spec.folder} within "
                    f"{spec.expect_within_hours} hours. {last}"
                ),
                severity="warning",
                subject=spec.table,
            )
        )
    return events, {"late": late}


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
    if config is not None and "check_failed" in config.events:
        found, new_state["late_files"] = late_file_events(root, state.get("late_files") or {})
        events.extend(found)
    if config is not None and "load_unusual" in config.events:
        from phlo.load_sizes import load_size_events

        found, new_state["load_sizes"] = load_size_events(
            root, state.get("load_sizes") or {}, config.ignore_unusual_loads
        )
        events.extend(found)
    if config is not None and "computer_low" in config.events:
        from phlo.alerts.computer import computer_events

        found, new_state["computer"] = computer_events(root, state.get("computer") or {})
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
