"""Changing settings of ``phlo.yaml`` on a running project: what restarts, and doing it.

The plan compares the project phlo would generate before and after, so only services that
really get something else restart. When one of them does not come back, the project's files
are put back as they were.
"""

from __future__ import annotations

import copy
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath
from typing import Any

import click

from phlo import secret_rotation as rotation
from phlo.cli.commands.services.change_plan import changed_services, is_job
from phlo.cli.commands.services.project_before import ProjectBefore
from phlo.cli.commands.services.utils import PlannedStack, plan_stack, write_stack
from phlo.cli.output import user_error
from phlo.config.project import clear_config_cache, runs_without_containers
from phlo.config.yaml_blocks import render_changes
from phlo.logging import get_logger
from phlo.plugins.discovery.services import ServiceDefinition, ServiceDiscovery
from phlo.plugins.discovery.setting_card import SettingCard
from phlo.project_settings import ORCHESTRATOR

logger = get_logger(__name__)

Report = Callable[[str], None]


@dataclass(slots=True)
class SettingChange:
    """What new settings do to the project."""

    before: str
    after: str
    config: dict[str, Any]
    restarts: list[str] = field(default_factory=list)
    starts: list[str] = field(default_factory=list)
    stops: list[str] = field(default_factory=list)
    stack: PlannedStack | None = None

    def to_dict(self) -> dict[str, Any]:
        """The change as ``--json`` prints it."""
        return {
            "restarts": self.restarts,
            "starts": self.starts,
            "stops": self.stops,
            "file": {"before": self.before, "after": self.after},
        }


def plan(root: Path, config: dict[str, Any], cards: Iterable[SettingCard]) -> SettingChange:
    """Work out what ``config`` changes, given the settings that differ. Nothing is written."""
    before = (root / "phlo.yaml").read_text(encoding="utf-8")
    change = SettingChange(before, render_changes(before, config), config)
    cards = list(cards)
    known = ServiceDiscovery().discover()
    if runs_without_containers(root):
        running = set(_processes(root).running_services())
        change.restarts = sorted(_told(cards, known, running))
        return change
    phlo_dir = root / ".phlo"
    if not (phlo_dir / "docker-compose.yml").is_file():
        return change
    running = set(_containers(root).running_services())
    was = plan_stack(ServiceDiscovery(), _parsed(before), phlo_dir)
    will = plan_stack(ServiceDiscovery(), copy.deepcopy(config), phlo_dir)
    change.stack = will
    rendered_before, rendered = was.rendered(), will.rendered()
    if running:
        change.starts = sorted(rendered.keys() - rendered_before.keys())
    change.stops = sorted((rendered_before.keys() - rendered.keys()) & running)
    touched = changed_services(was, will) | _file_readers(was, will) | _told(cards, known, running)
    change.restarts = sorted((touched & running & rendered.keys()) - set(change.starts))
    return change


def _parsed(text: str) -> dict[str, Any]:
    from phlo.yaml_reader import load_yaml

    return load_yaml(text) or {}


def _told(
    cards: Iterable[SettingCard], known: Mapping[str, ServiceDefinition], running: set[str]
) -> set[str]:
    """The running services that read one of these settings from phlo.yaml when they start."""
    names = {reader for card in cards for reader in card.read_by}
    return {
        name
        for name in running
        if name in names
        or (ORCHESTRATOR in names and name in known and bool(known[name].orchestrator))
    }


def _content(stack: PlannedStack) -> dict[str, bytes | None]:
    return {
        name: content if content is not None else (path.read_bytes() if path.is_file() else None)
        for name, (path, content) in stack.files.files.items()
    }


def _file_readers(was: PlannedStack, will: PlannedStack) -> set[str]:
    """Services with a generated file mounted that says something else now."""
    old, new = _content(was), _content(will)
    differ = {
        PurePosixPath(name) for name in old.keys() | new.keys() if old.get(name) != new.get(name)
    }
    return {
        service
        for service, spec in will.rendered().items()
        for mounted in _mounted(spec)
        if any(name == mounted or mounted in name.parents for name in differ)
    }


def _mounted(spec: Mapping[str, Any]) -> list[PurePosixPath]:
    """What a service mounts from the generated folder, counted from that folder."""
    sources = [
        volume.get("source") if isinstance(volume, Mapping) else str(volume).split(":", 1)[0]
        for volume in spec.get("volumes") or ()
    ]
    return [
        PurePosixPath(source)
        for source in sources
        if isinstance(source, str) and source.startswith("./") and source != "./"
    ]


def _containers(root: Path) -> rotation.RotationStack:
    from phlo.upgrade.engine import subprocess_runner

    return rotation.RotationStack(root, subprocess_runner)


def _processes(root: Path):
    from phlo.cli.commands.services.containerless import ProcessStack

    return ProcessStack(root)


def apply(root: Path, change: SettingChange, *, report: Report) -> None:
    """Write the settings and restart what gets them, or put the project back as it was."""
    phlo_dir = root / ".phlo"
    before = ProjectBefore.of(root)
    if change.stack is not None:
        before.keep_generated(phlo_dir, change.stack)
        services = _containers(root)
    else:
        services = _processes(root) if runs_without_containers(root) else None
    broken = services.wait_healthy(change.restarts, 0) if services and change.restarts else []
    try:
        (root / "phlo.yaml").write_text(change.after, encoding="utf-8")
        clear_config_cache()
        if change.stack is not None:
            write_stack(change.stack, copy.deepcopy(change.config), phlo_dir)
        if services is not None:
            _bring_up(services, change, broken, report)
    except (rotation.RotationError, click.ClickException, OSError) as failure:
        said = failure.format_message() if isinstance(failure, click.ClickException) else failure
        report("Putting the settings back as they were...")
        _put_back(root, change, before, services, broken, report)
        raise user_error(
            f"{said}\nThe settings are as they were before.", reason_code="settings_put_back"
        ) from failure


def _bring_up(services: Any, change: SettingChange, broken: list[str], report: Report) -> None:
    if change.starts:
        report(f"Starting {', '.join(change.starts)}...")
        services.start(change.starts)
    if change.restarts:
        report(f"Restarting {', '.join(change.restarts)}...")
        services.recreate(change.restarts)
    if change.stops and change.stack is not None:
        report(f"Stopping {', '.join(change.stops)}...")
        staying = set(services.running_services()) & change.stack.rendered().keys()
        services.remove_orphans(min(staying))
    started = change.stack.rendered() if change.stack is not None else {}
    stays_up = [name for name in change.starts if not is_job(started[name])]
    _wait(services, stays_up + [name for name in change.restarts if name not in broken])


def _wait(services: Any, names: list[str]) -> None:
    if not names:
        return
    if unhealthy := services.wait_healthy(names, rotation.HEALTH_TIMEOUT_SECONDS):
        words = [f"{name} did not start with the new settings." for name in unhealthy]
        if last_words := getattr(services, "last_words", None):
            words += ["The last lines of its log:", *last_words(unhealthy[0])]
        raise rotation.RotationError("\n".join(words))


def _put_back(
    root: Path,
    change: SettingChange,
    before: ProjectBefore,
    services: Any,
    broken: list[str],
    report: Report,
) -> None:
    before.put_back()
    clear_config_cache()
    if services is None or not (change.restarts or change.starts or change.stops):
        return
    try:
        if change.starts and (staying := set(services.running_services()) - set(change.starts)):
            services.remove_orphans(min(staying))
        if change.stops:
            services.start(change.stops)
        services.recreate(change.restarts)
        _wait(services, [name for name in change.restarts if name not in broken])
    except (rotation.RotationError, click.ClickException):
        logger.warning("settings_undo_incomplete", exc_info=True)
        report("The old settings are back, but not every service is. Run `phlo services start`.")
