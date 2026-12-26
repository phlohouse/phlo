"""Bring a running stack in line with a setting that was just written to phlo.yaml.

For a setting that the orchestrator reads while it loads the project, such as
``alerts:``: the stack is set up again, a service the setting switches on starts,
one it switches off goes, and the orchestrator loads the project again. A stack
that does not run is left alone; its next start reads the setting anyway.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import click

from phlo.config.project import runs_without_containers
from phlo.plugins.discovery.services import ServiceDiscovery


def regenerate(config: dict[str, Any]) -> bool:
    """Regenerate the stack's Compose files; False when the stack was never set up."""
    from phlo.cli.commands.services.utils import _regenerate_compose, get_phlo_dir

    phlo_dir = get_phlo_dir()
    if not (phlo_dir / "docker-compose.yml").is_file():
        return False
    _regenerate_compose(ServiceDiscovery(), config, phlo_dir)
    return True


def stack():
    from phlo.secret_rotation import RotationStack
    from phlo.upgrade.engine import subprocess_runner

    return RotationStack(Path.cwd(), subprocess_runner)


def bring_up(services: list[str], *, output_json: bool, new: bool = False) -> None:
    """Recreate running ``services``, or start ``new`` ones with what they depend on."""
    from phlo.secret_rotation import RotationError

    compose = stack()
    if not output_json:
        click.echo(f"{'Starting' if new else 'Recreating'} {', '.join(services)}...")
    try:
        if new:
            compose.start(services)
        else:
            compose.recreate(services)
    except RotationError as exc:
        raise click.ClickException(str(exc)) from exc
    unhealthy = compose.wait_healthy(services, 300)
    if unhealthy:
        raise click.ClickException(f"{', '.join(unhealthy)} did not become healthy")


def apply_setting(root: Path, config: dict[str, Any], *, setting: str) -> list[str]:
    """Apply ``setting`` to the running services. Returns the ones that restarted."""
    known = ServiceDiscovery().discover()
    if runs_without_containers(root):
        from phlo.cli.commands.services.containerless import ProcessStack, has_services
        from phlo.cli.commands.services.init import set_up
        from phlo.secret_rotation import RotationError

        if not has_services(root):
            return []
        set_up()
        processes = ProcessStack(root)
        orchestrator = [name for name in processes.running_services() if known[name].orchestrator]
        if not orchestrator:
            return []
        try:
            processes.recreate(orchestrator)
        except RotationError as exc:
            raise click.ClickException(str(exc)) from exc
        return orchestrator

    from phlo.connect.context import load_context

    if not regenerate(config):
        return []
    running = set(stack().running_services())
    if not running:
        return []
    wanted = set(load_context(root).services)
    added = sorted(
        name for name in wanted - running if name in known and known[name].enabled_by == setting
    )
    orchestrator = sorted(
        name for name in running & wanted if name in known and known[name].orchestrator
    )
    if added:
        bring_up(added, output_json=True, new=True)
    # On their own: a new secret would otherwise restart every service that reads secrets.
    if orchestrator:
        bring_up(orchestrator, output_json=True)
    if running - wanted:
        stack().remove_orphans(sorted(running & wanted)[0])
    return orchestrator
