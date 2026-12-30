"""The model server of ``phlo assistant use here``: the one that runs, or a service of phlo's.

A plugin knows the server itself. This finds out which of them the project can use, and
adds or removes the service.
"""

from __future__ import annotations

import os
import shutil
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any
from urllib.parse import urlsplit

import click

from phlo.capabilities.model_servers import LocalModel, ModelServer, ModelServerError, model_for
from phlo.cli.output import user_error
from phlo.logging import get_logger

if TYPE_CHECKING:
    from collections.abc import Generator

    from phlo.config_schema import AssistantConfig

logger = get_logger(__name__)

# What a computer needs beside the model for everything else that runs.
SPARE_MEMORY = 4_000_000_000


@dataclass(frozen=True, slots=True)
class Place:
    """A model server that answers."""

    # As this process reaches it, without a path.
    address: str
    # As the project's services do.
    written: str
    # The project's own service, and not something that someone runs here.
    ours: bool
    # What to put back when the set-up fails after all.
    before: Any = None


def _servers() -> list[ModelServer]:
    from phlo.application.discovery import discover_capabilities
    from phlo.capabilities.registry import get_capability_registry

    discover_capabilities()
    return [spec.provider for spec in get_capability_registry().list("model_server")]


def service_names() -> set[str]:
    """The services that run a model server."""
    return {server.service for server in _servers()}


def installed() -> ModelServer:
    """The model server that an installed package brings; an error without one."""
    if found := _servers():
        return found[0]
    raise user_error(
        "no installed package can run a model on this computer",
        details=["phlo-core-plugins brings one."],
        run="uv add phlo-core-plugins",
        reason_code="no_model_server",
    )


def suggested(root: Path, server: ModelServer) -> LocalModel:
    """The model that suits the project's query engine."""
    from phlo.capabilities.resolver import resolve_capability

    engine = resolve_capability("query_engine")
    return model_for(server, engine.name if engine else None)


def model_named(server: ModelServer, name: str) -> LocalModel:
    """One of the suggested models, or any other that the server can get."""
    for model in server.models:
        if name in (model.name, model.title):
            return model
    if name.endswith(("-cloud", ":cloud")):
        raise user_error(
            f"{name} answers over the internet, not on this computer", reason_code="not_local"
        )
    return LocalModel(name=name, title=name, about="", download_bytes=0, memory_bytes=0)


def look(root: Path) -> dict[str, Any] | None:
    """What setting a model up here takes, or None when nothing installed can."""
    found = _servers()
    return takes(root, found[0], suggested(root, found[0])) if found else None


def takes(root: Path, server: ModelServer, chosen: LocalModel) -> dict[str, Any]:
    """What is here already, and what it takes to have this model here."""
    place = find(root, server)
    contained = place is None and _in_container(server)

    def here(name: str) -> bool:
        if place:
            return _has(server, place, name)
        # A container keeps its models in a volume, which only its server can read.
        return not contained and server.keeps(name)

    has = {one.name: here(one.name) for one in {*server.models, chosen}}
    ready = place is not None or contained or server.program() is not None
    return {
        "title": server.title,
        "running": place is not None,
        # A container's image is not counted: the engine may have most of it.
        "program_bytes": 0 if ready else server.program_bytes(),
        "in_container": contained,
        "suggests": chosen.name,
        "model_here": has[chosen.name],
        "model_bytes": 0 if has[chosen.name] else chosen.download_bytes,
        "models": [
            {
                "name": one.name,
                "title": one.title,
                "about": one.about,
                "download_bytes": one.download_bytes,
                "memory_bytes": one.memory_bytes,
                "here": has[one.name],
            }
            for one in server.models
        ],
        "memory_bytes": _memory(),
        "free_bytes": None if _in_container(server) else _free(server.model_folder),
    }


def _has(server: ModelServer, place: Place, model: str) -> bool:
    try:
        return server.has(place.address, model)
    except ModelServerError:
        return False


def _memory() -> int | None:
    try:
        return os.sysconf("SC_PHYS_PAGES") * os.sysconf("SC_PAGE_SIZE")
    except (AttributeError, ValueError, OSError):
        return None


def _free(folder: Path) -> int | None:
    while not folder.exists() and folder != folder.parent:
        folder = folder.parent
    try:
        return shutil.disk_usage(folder).free
    except OSError:
        return None


def _in_container(server: ModelServer) -> bool:
    """Whether phlo's own service would run in a container here."""
    from phlo.config.project import runs_without_containers
    from phlo.plugins.compose.beside_processes import never_in_container
    from phlo.plugins.discovery.services import ServiceDiscovery

    service = ServiceDiscovery().discover().get(server.service)
    return (
        service is not None
        and not runs_without_containers(Path.cwd())
        and not never_in_container(service)
    )


def _enabled(root: Path, server: ModelServer) -> bool:
    from phlo.cli.commands.services.utils import project_settings
    from phlo.config.project import get_enabled_disabled_service_names

    return server.service in get_enabled_disabled_service_names(project_settings(root))[0]


def _own_port(root: Path, server: ModelServer) -> int:
    from phlo.config.env import load_project_env

    said = str(load_project_env(root).get(server.port_setting) or "")
    return int(said) if said.isdigit() else server.port


def _own(root: Path, server: ModelServer, *, before: Any = None) -> Place:
    here = f"http://localhost:{_own_port(root, server)}"
    written = server.stack_address if _in_container(server) else here
    return Place(here, written, ours=True, before=before)


def find(root: Path, server: ModelServer) -> Place | None:
    """A server that answers already and that the project's services reach."""
    if _enabled(root, server):
        own = _own(root, server)
        if server.answers(own.address):
            return own
    there = server.running()
    if there is None or not _services_reach(root, there):
        return None
    return Place(there, there, ours=False)


def _services_reach(root: Path, address: str) -> bool:
    """Whether the project's containers get to a program on this computer."""
    from phlo.backup.stack import StackError
    from phlo.config.project import runs_without_containers
    from phlo.plugins.discovery.services import ServiceDiscovery
    from phlo.secret_rotation import RotationError, RotationStack
    from phlo.upgrade.engine import subprocess_runner

    if runs_without_containers(root):
        return True
    known = ServiceDiscovery().discover()
    try:
        stack = RotationStack(root, subprocess_runner)
        asking = [
            name
            for name in stack.running_services()
            if name in known and "PHLO_HOST_ADDRESS" in _environment(known[name].compose)
        ]
        if not asking:
            return False
        port = urlsplit(address).port
        told = (
            "import os, socket; "
            f"socket.create_connection((os.environ['PHLO_HOST_ADDRESS'], {port}), 5).close()"
        )
        return stack.exec_input(asking[0], ["python", "-c", told], input=None).returncode == 0
    except (StackError, RotationError, OSError):
        logger.debug("model_server_reach_unknown", exc_info=True)
        return False


def _environment(compose: Any) -> dict[str, Any]:
    found = (compose or {}).get("environment")
    return found if isinstance(found, dict) else {}


def add(root: Path, server: ModelServer) -> Place:
    """Have the project run one of its own. When it does not start, nothing has changed."""
    from phlo.cli.commands.services.add import _add_services
    from phlo.cli.commands.services.project_before import ProjectBefore

    if not _in_container(server):
        server.get_program(click.echo)
    before = None if _enabled(root, server) else ProjectBefore.of(root)
    with _settings_kept(before):
        _free_port(root, server)
        click.echo(f"Starting {server.title}")
        _add_services(server.service, (), (), False)
        place = _own(root, server, before=before)
        if not server.answers(place.address):
            raise ModelServerError(f"{server.title} started, but does not answer.")
    return place


@contextmanager
def _settings_kept(before: Any) -> Generator[None]:
    from phlo.config.project import clear_config_cache

    try:
        yield
    except BaseException:
        if before is not None:
            before.put_back()
            clear_config_cache()
        raise


def _free_port(root: Path, server: ModelServer) -> None:
    """Give the service another port when a program has the usual one."""
    from phlo.cli.commands.services.ports import _is_host_port_available
    from phlo.cli.commands.services.utils import project_settings
    from phlo.cli.settings_files import write_settings
    from phlo.config.project import clear_config_cache
    from phlo.config.project_file import read_project_files

    port = _own_port(root, server)
    if _is_host_port_available(port):
        return
    free = next((one for one in range(port + 1, port + 50) if _is_host_port_available(one)), None)
    if free is None:
        raise ModelServerError(f"No port near {port} is free for {server.title}.")
    config = project_settings(root)
    environment = {**(config.get("env") or {}), server.port_setting: free}
    write_settings(root, read_project_files(root).changed({**config, "env": environment}))
    clear_config_cache()


def undo(place: Place) -> None:
    """Take away the service that was added for a set-up that failed."""
    if place.before is None:
        return
    retire(Path.cwd())
    with _settings_kept(place.before):
        # Also the port that it got.
        place.before.put_back()


def retire(root: Path) -> None:
    """Remove the project's own model server, once nothing asks it any more."""
    from phlo.cli.commands.services.remove import remove_cmd

    for server in _servers():
        if _enabled(root, server):
            click.get_current_context().invoke(remove_cmd, service_name=server.service, yes=True)


def delete(root: Path, settings: AssistantConfig) -> bool:
    """Delete the model that the settings name, when it is on this computer."""
    for server in _servers():
        place = find(root, server)
        if (
            place is None
            or not settings.model
            or settings.address.rstrip("/") != (f"{place.written}/v1")
        ):
            continue
        try:
            if not server.has(place.address, settings.model):
                return False
            server.delete(place.address, settings.model)
        except ModelServerError as exc:
            raise user_error(f"the model is still there: {exc}") from exc
        return True
    return False
