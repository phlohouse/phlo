"""Changing settings of ``phlo.yaml`` on a running project: what restarts, and doing it.

The plan compares the project phlo would generate before and after, so only services that
really get something else restart. When one of them does not come back, the project's files
are put back as they were.
"""

from __future__ import annotations

import copy
import sys
from collections.abc import Callable, Iterable, Mapping
from contextlib import redirect_stdout
from dataclasses import asdict, dataclass, field
from pathlib import Path, PurePosixPath
from typing import TYPE_CHECKING, Any

import click

from phlo import secret_rotation as rotation
from phlo.cli.commands.services import processes
from phlo.cli.commands.services.change_plan import changed_services
from phlo.cli.commands.services.project_before import ProjectBefore
from phlo.cli.commands.services.utils import PlannedStack, plan_stack, write_stack
from phlo.cli.output import user_error
from phlo.cli.settings_files import write_settings
from phlo.config.layout import env_defaults_path
from phlo.config.project import clear_config_cache, runs_without_containers
from phlo.config.project_file import FileChange, read_project_files
from phlo.config.project_secrets import read_project_secrets, update_project_secrets
from phlo.logging import get_logger
from phlo.plugins.compose.beside_processes import is_job
from phlo.plugins.discovery.services import ServiceDefinition, ServiceDiscovery
from phlo.project_settings import ORCHESTRATOR

if TYPE_CHECKING:
    from phlo.plugins.discovery.setting_card import SettingCard

logger = get_logger(__name__)

Report = Callable[[str], None]


@dataclass(slots=True)
class SettingChange:
    """What new settings do to the project."""

    files: list[FileChange]
    config: dict[str, Any]
    restarts: list[str] = field(default_factory=list)
    starts: list[str] = field(default_factory=list)
    stops: list[str] = field(default_factory=list)
    # Those of ``restarts`` that are processes here, as ``phlo services start --native`` does.
    processes: list[str] = field(default_factory=list)
    stack: PlannedStack | None = None
    # Project secrets that go with the settings; None removes one.
    secrets: dict[str, str | None] = field(default_factory=dict)

    @property
    def containers(self) -> list[str]:
        """Those of ``restarts`` that are containers."""
        return [name for name in self.restarts if name not in self.processes]

    def to_dict(self) -> dict[str, Any]:
        """The change as ``--json`` prints it."""
        return {
            "restarts": self.restarts,
            "starts": self.starts,
            "stops": self.stops,
            "files": [asdict(file) for file in self.files],
        }


def plan(root: Path, config: dict[str, Any], cards: Iterable[SettingCard]) -> SettingChange:
    """Work out what ``config`` changes, given the settings that differ. Nothing is written."""
    current = read_project_files(root)
    change = SettingChange(current.changed(config), config)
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
    native = set(processes.running(root))
    was = plan_stack(ServiceDiscovery(), copy.deepcopy(current.document), phlo_dir)
    will = plan_stack(ServiceDiscovery(), copy.deepcopy(config), phlo_dir)
    change.stack = will
    rendered_before, rendered = was.rendered(), will.rendered()
    if running:
        change.starts = sorted(rendered.keys() - rendered_before.keys())
    change.stops = sorted((rendered_before.keys() - rendered.keys()) & running)
    everything = running | native
    touched = changed_services(was, will) | _file_readers(was, will)
    touched |= _told(cards, known, everything)
    change.restarts = sorted((touched & everything & rendered.keys()) - set(change.starts))
    change.processes = sorted(native.intersection(change.restarts))
    return change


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


def services_of(root: Path) -> Any:
    """What stops and starts this project's services: its containers, or its processes."""
    return _processes(root) if runs_without_containers(root) else _containers(root)


def not_working(root: Path, change: SettingChange) -> list[str]:
    """The containers that would restart and do not work now, so nobody waits for them."""
    return services_of(root).wait_healthy(change.containers, 0) if change.containers else []


def apply(
    root: Path,
    change: SettingChange,
    *,
    report: Report,
    broken: list[str] | None = None,
    check: Callable[[], None] | None = None,
) -> None:
    """Write the settings and restart what gets them, or put the project back as it was.

    ``broken`` names the containers that did not work before, for a caller that has stopped
    them all by now. ``check`` looks at the new settings before anything starts with them,
    and raises a ClickException to have the old ones back.
    """
    phlo_dir = root / ".phlo"
    before = ProjectBefore.of(root)
    if change.stack is not None:
        before.keep_generated(phlo_dir, change.stack)
        services = _containers(root)
    else:
        services = _processes(root) if runs_without_containers(root) else None
        before.keep([env_defaults_path(phlo_dir)])
    if broken is None:
        broken = not_working(root, change)
    kept = read_project_secrets(phlo_dir) if change.secrets else {}
    secrets = {name: kept.get(name) for name in change.secrets}
    # Outside of what is put back: refused, it wrote nothing, and someone's edit has to stay.
    write_settings(root, change.files)
    try:
        clear_config_cache()
        if change.stack is not None:
            write_stack(change.stack, copy.deepcopy(change.config), phlo_dir)
        elif services is not None:
            _write_defaults(root)
        if change.secrets:
            update_project_secrets(phlo_dir, change.secrets)
        if check is not None:
            check()
        if services is not None:
            _bring_up(services, change, broken, report)
    except (rotation.RotationError, click.ClickException, OSError) as failure:
        said = failure.format_message() if isinstance(failure, click.ClickException) else failure
        report("Putting the settings back as they were...")
        _put_back(root, change, before, secrets, services, broken, report)
        raise user_error(
            f"{said}\nThe settings are as they were before.", reason_code="settings_put_back"
        ) from failure


def _write_defaults(root: Path) -> None:
    """Take ``env:`` over into the file that a start makes from it, and that wins over it."""
    from phlo.cli.commands.services import containerless

    if env_defaults_path(root / ".phlo").is_file():
        containerless.write_defaults(root)


def _bring_up(services: Any, change: SettingChange, broken: list[str], report: Report) -> None:
    if change.starts:
        report(f"Starting {', '.join(change.starts)}...")
        services.start(change.starts)
    if change.restarts:
        report(f"Restarting {', '.join(change.restarts)}...")
        _recreate(services, change)
    if change.stops and change.stack is not None:
        report(f"Stopping {', '.join(change.stops)}...")
        staying = set(services.running_services()) & change.stack.rendered().keys()
        services.remove_orphans(min(staying))
    started = change.stack.rendered() if change.stack is not None else {}
    stays_up = [name for name in change.starts if not is_job(started[name])]
    _wait(services, stays_up + [name for name in change.containers if name not in broken])


def _recreate(services: Any, change: SettingChange) -> None:
    if change.containers:
        services.recreate(change.containers)
    # Standard output may be a JSON result, so progress goes elsewhere.
    with redirect_stdout(sys.stderr):
        processes.restart(change.processes)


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
    secrets: dict[str, str | None],
    services: Any,
    broken: list[str],
    report: Report,
) -> None:
    before.put_back()
    if secrets:
        update_project_secrets(root / ".phlo", secrets)
    clear_config_cache()
    if services is None or not (change.restarts or change.starts or change.stops):
        return
    try:
        if change.starts and (staying := set(services.running_services()) - set(change.starts)):
            services.remove_orphans(min(staying))
        if change.stops:
            services.start(change.stops)
        _recreate(services, change)
        _wait(services, [name for name in change.containers if name not in broken])
    except (rotation.RotationError, click.ClickException):
        logger.warning("settings_undo_incomplete", exc_info=True)
        report("The old settings are back, but not every service is. Run `phlo services start`.")
