"""`phlo host`: a machine away from here that runs the project and sleeps between its loads.

``phlo host add`` makes it, and from then on ``phlo deploy`` puts versions live there instead
of in this folder. The other commands reach the project on it.
"""

from __future__ import annotations

import asyncio
import json
import re
import secrets
import subprocess
import sys
import tempfile
from collections.abc import Callable
from datetime import UTC
from pathlib import Path
from typing import TYPE_CHECKING, Any

import click

from phlo.cli import show
from phlo.cli.authorization_wrappers import require_mutation_authorization
from phlo.cli.contract import PhloCommand, PhloGroup
from phlo.cli.output import confirm_action, has_terminal, json_option, report, user_error

if TYPE_CHECKING:
    from phlo.capabilities.hosts import HostPlan, HostState
    from phlo.hosting.client import HostedProject, Version

# A worker has read the schedules of its version by then, or something is wrong with it.
_KNOWN_SECONDS = 60
# What the machine's roles were when this folder got them, so that they are brought only once.
_ROLES_BROUGHT = Path(".phlo") / "host" / "roles-brought.json"


def _guarded[T](work: Callable[[], T]) -> T:
    """Do it, and show an error of the host's as one for the person."""
    from phlo.capabilities.hosts import HostError

    try:
        return work()
    except HostError as exc:
        raise host_error(exc) from exc


def host_error(exc: Any) -> click.ClickException:
    """A host's error, with what to do next."""
    message, *details = str(exc).split("\n")
    return user_error(message, details=[*details, *([f"Next: {exc.hint}"] if exc.hint else [])])


def hosted(root: Path) -> HostedProject | None:
    """The project on its machine; None without one, and on the machine itself."""
    from phlo.cli.authorization import person_here
    from phlo.hosting.client import HostedProject
    from phlo.hosting.machine import on_host
    from phlo.hosting.settings import planned

    if not (root / "phlo.yaml").is_file() or on_host(root):
        return None
    found = _guarded(lambda: planned(root))
    return (
        HostedProject(root, *found, report=show.meanwhile, person=person_here()) if found else None
    )


def _required() -> HostedProject:
    from phlo.hosting.machine import on_host

    root = Path.cwd()
    if on_host(root):
        raise user_error(
            "This is the hosted machine itself", details=["Run this on your own computer"]
        )
    project = hosted(root)
    if project is None:
        raise user_error("This project has no machine yet", run="phlo host add fly")
    _guarded(project.host.ready)
    return project


def awake() -> HostedProject:
    """The project on its machine, awake and with a version on it."""
    project = _required()
    if not _guarded(project.wake):
        raise user_error("The machine has no version of the project yet", run="phlo deploy VERSION")
    return project


@click.group("host", cls=PhloGroup)
def host_group() -> None:
    """Run this project on a machine that sleeps between its loads."""


# -- add


def _refuse_unfit(root: Path) -> None:
    from phlo.capabilities.interfaces import CodeDeployOrchestrator, SleepingOrchestrator
    from phlo.config.project import runs_without_containers
    from phlo.orchestrators.selection import get_active_orchestrator

    if not runs_without_containers(root):
        raise user_error(
            "This project's services run in containers, which this kind of machine cannot run",
            details=["A project made with `phlo init --stack puddle` runs without containers"],
        )
    orchestrator = get_active_orchestrator()
    if not isinstance(orchestrator, SleepingOrchestrator) or not isinstance(
        orchestrator, CodeDeployOrchestrator
    ):
        raise user_error(
            f"{orchestrator.metadata.name} cannot run on a machine that sleeps",
            details=["It cannot say when its next run is due"],
        )


def _enable_worker(root: Path) -> None:
    """Have the process that runs the schedules start as a service."""
    from phlo.cli.commands.services.containerless import process_services
    from phlo.orchestrators.selection import active_orchestrator_name
    from phlo.plugins.discovery.services import ServiceDiscovery

    services = ServiceDiscovery().discover()
    mine = active_orchestrator_name()
    here = process_services(root)
    if any(services[name].orchestrator == mine for name in here):
        return
    worker = next((name for name, item in services.items() if item.orchestrator == mine), None)
    if worker is None:
        raise user_error(f"No installed package has a service that runs {mine}")
    from phlo.config.project import clear_config_cache
    from phlo.config.project_file import read_project_document, write_project_document

    settings = read_project_document(root)
    enabled = dict(settings.get("services") or {})
    enabled["enabled"] = sorted({*(enabled.get("enabled") or []), worker})
    write_project_document(root, {**settings, "services": enabled})
    clear_config_cache()


def _in_containers(root: Path) -> list[str]:
    """The project's tools that this kind of machine cannot run."""
    from phlo.cli.commands.services.processes import _enabled, _selected
    from phlo.cli.commands.services.tool_containers import is_process

    return sorted(item.name for item in _selected(_enabled(root)) if not is_process(item))


def _stop_backups_here(root: Path) -> None:
    """From now on the machine makes them; those of this folder would mix with its own."""
    from phlo.backup import schedule

    try:
        if schedule.remove(root):
            show.fact("Backups", "the machine makes the scheduled ones now, and not this computer")
    except schedule.ScheduleError as exc:
        show.warning(f"This computer may still make the scheduled backups, since {exc}")


def _new_name(root: Path) -> str:
    from phlo.config.project import get_project_name_from_config

    name = re.sub(r"[^a-z0-9]+", "-", (get_project_name_from_config(root) or root.name).lower())
    # Names are shared by everyone who uses the host, so a plain one is taken.
    return f"{name.strip('-')[:40] or 'project'}-{secrets.token_hex(3)}".lstrip("0123456789-")


def _write_host(root: Path, provider: str, plan: HostPlan) -> None:
    from phlo.config.project import clear_config_cache
    from phlo.config.project_file import read_project_document, write_project_document

    settings = read_project_document(root)
    block = {
        "provider": provider,
        "name": plan.name,
        "region": plan.region,
        "size": plan.size,
        "memory_mb": plan.memory_mb,
        "disk_gb": plan.disk_gb,
    }
    write_project_document(root, {**settings, "host": {**(settings.get("host") or {}), **block}})
    clear_config_cache()


def _provider(root: Path) -> str:
    from phlo.config.project import load_project_model

    config = load_project_model(root).host
    assert config is not None  # The project has a machine.
    return config.provider


def _drop_host(root: Path) -> None:
    from phlo.config.project import clear_config_cache
    from phlo.config.project_file import read_project_document, write_project_document

    settings = dict(read_project_document(root))
    settings.pop("host", None)
    write_project_document(root, settings)
    clear_config_cache()


@host_group.command("add", cls=PhloCommand)
@click.argument("provider")
@click.option(
    "--region", default=None, help="Where the machine is. An unknown one gets you the list."
)
@click.option("--size", default=None, help="The provider's name for its processors.")
@click.option(
    "--memory-mb", type=click.IntRange(min=1024), default=None, help="Its memory (default: 2048)."
)
@click.option(
    "--disk-gb", type=click.IntRange(2, 500), default=None, help="Its disk in GB (default: 5)."
)
@click.option("--name", default=None, help="Its name at the provider (default: one is made up).")
@click.option("-y", "--yes", is_flag=True, help="Make it without asking.")
@json_option
@require_mutation_authorization("host.add")
@show.while_working(lambda provider, **_: f"Making a machine at {provider}")
def add(
    provider: str,
    region: str | None,
    size: str | None,
    memory_mb: int | None,
    disk_gb: int | None,
    name: str | None,
    yes: bool,
    output_json: bool,
) -> None:
    """Make a machine for this project at PROVIDER, such as `fly`.

    You pay PROVIDER for it, on your own account. The price is shown first. The machine
    is private: only you can reach it, with `phlo host open`.

    If it stops half-way, run the same command again to finish it.

    \b
    Examples:
      phlo host add fly
      phlo host add fly --region fra --disk-gb 20
    """
    from phlo.capabilities.hosts import HostPlan
    from phlo.config.project import load_project_model
    from phlo.hosting.machine import boot_files
    from phlo.hosting.settings import host_named

    root = Path.cwd()
    if not (root / "phlo.yaml").is_file():
        raise user_error("This folder has no phlo.yaml", details=["Run this in the project"])
    _refuse_unfit(root)
    host = _guarded(lambda: host_named(provider))
    before = load_project_model(root).host
    if before is not None and (
        before.provider != provider or (name is not None and name != before.name)
    ):
        raise user_error(
            f"This project has a machine already: {before.name}",
            details=["Delete it before you make another: phlo host remove"],
        )
    plan = HostPlan(
        name=before.name if before else name or _new_name(root),
        region=region or (before.region if before else host.regions[0].name),
        size=size or (before.size if before else host.sizes[0].name),
        memory_mb=memory_mb or (before.memory_mb if before else 2048),
        disk_gb=disk_gb or (before.disk_gb if before else 5),
    )
    _guarded(lambda: host.check(plan))
    _guarded(host.ready)
    if before is None and _guarded(lambda: host.taken(plan)):
        raise user_error(
            f"{host.title} already has something called {plan.name}, "
            "and it may not be this project",
            details=[
                "Choose another name with --name. If it is this project's machine, put its host "
                "settings back into phlo.yaml"
            ],
        )
    if before is not None and _guarded(lambda: host.state(plan)).state != "missing":
        raise user_error(
            f"{plan.name} already exists", details=["Put a version on it: phlo deploy VERSION"]
        )
    if not output_json:
        show.heading(f"A machine at {host.title}, called {plan.name}")
        show.line()
        show.facts(
            {
                "Where": f"{plan.region}, {_about(host.regions, plan.region)}",
                "Size": f"{plan.size}, {plan.memory_mb / 1024:g} GB memory, {plan.disk_gb} GB disk",
                "Price": "\n".join(host.price(plan)),
                "Not there": f"{', '.join(tools)}, which need Docker"
                if (tools := _in_containers(root))
                else None,
            }
        )
        show.line()
    confirm_action(f"Make {plan.name}?", yes=yes, abort=True)
    _enable_worker(root)
    # Written first: whatever goes wrong from here, `phlo host remove` knows what to delete.
    _write_host(root, provider, plan)
    boot = boot_files(host.private_variables)
    _guarded(lambda: host.create(plan, boot, show.meanwhile))
    _stop_backups_here(root)
    report(
        f"{plan.name} is made, and has no version of the project yet",
        next=[
            ('git add -A && git commit -m "Run on a machine of its own"', ""),
            ("phlo deploy HEAD", "put the project on it"),
        ],
        name=plan.name,
        provider=provider,
        region=plan.region,
        output_json=output_json,
    )


def _about(choices: Any, name: str) -> str:
    return next((item.about for item in choices if item.name == name), "")


# -- resize


@host_group.command("resize", cls=PhloCommand)
@click.option("--size", default=None, help="The provider's name for its processors.")
@click.option("--memory-mb", type=click.IntRange(min=1024), default=None, help="Its memory.")
@click.option(
    "--disk-gb", type=click.IntRange(2, 500), default=None, help="Its disk, which can only grow."
)
@click.option("-y", "--yes", is_flag=True, help="Change it without asking.")
@json_option
@require_mutation_authorization("host.resize")
@show.while_working(lambda **_: "Changing the machine")
def resize(
    size: str | None, memory_mb: int | None, disk_gb: int | None, yes: bool, output_json: bool
) -> None:
    """Give the machine different processors, more memory or a bigger disk.

    The machine restarts to do this. A load that is running then carries on from where it was.

    \b
    Examples:
      phlo host resize --memory-mb 4096
      phlo host resize --size performance-1x
    """
    from dataclasses import replace

    if size is None and memory_mb is None and disk_gb is None:
        raise click.UsageError("Give --size, --memory-mb or --disk-gb.")
    project = _required()
    plan = replace(
        project.plan,
        size=size or project.plan.size,
        memory_mb=memory_mb or project.plan.memory_mb,
        disk_gb=disk_gb or project.plan.disk_gb,
    )
    _guarded(lambda: project.host.check(plan))
    if not output_json:
        show.facts({"Price": "\n".join(project.host.price(plan))})
    confirm_action(f"Change {plan.name}? It will restart.", yes=yes, abort=True)
    _guarded(lambda: project.host.resize(plan, show.meanwhile))
    _write_host(project.root, _provider(project.root), plan)
    report(
        f"{plan.name} has its new size",
        facts={
            "Processors": plan.size,
            "Memory": f"{plan.memory_mb / 1024:g} GB",
            "Disk": f"{plan.disk_gb} GB",
        },
        name=plan.name,
        size=plan.size,
        memory_mb=plan.memory_mb,
        disk_gb=plan.disk_gb,
        output_json=output_json,
    )


# -- remove


@host_group.command("remove", cls=PhloCommand)
@click.option("--confirm", default=None, help="The machine's name, to delete it without asking.")
@json_option
@require_mutation_authorization("host.remove")
@show.while_working(lambda **_: "Deleting the machine")
def remove(confirm: str | None, output_json: bool) -> None:
    """Delete the machine, and the tables and runs on its disk.

    Backups in a bucket stay there. Backups on the machine's own disk are deleted with it.
    To save the newest data first, set up a bucket with `phlo backup remote on`, deploy
    that, and run `phlo host run -- phlo backup create`.

    Examples:
        phlo host remove
    """
    project = _required()
    name = project.plan.name
    if confirm is not None and confirm != name:
        raise user_error(f"The machine is called {name}, not {confirm}")
    confirm_action(
        f"Delete {name}, with all tables and backups on its disk? This cannot be undone.",
        yes=confirm == name,
        abort=True,
    )
    _guarded(lambda: project.host.remove(project.plan, show.meanwhile))
    _drop_host(project.root)
    report(
        f"{name} is gone",
        facts={"Now": "phlo deploy changes the project in this folder again"},
        name=name,
        output_json=output_json,
    )


# -- status


def _in_words(name: str, state: HostState) -> str:
    said = {
        "missing": f"{name} does not exist. Make it: phlo host add",
        "asleep": f"{name} is asleep",
        "waking": f"{name} is waking up",
        "awake": f"{name} is awake",
        "leaving": f"{name} is going to sleep",
    }[state.state]
    if state.state == "asleep":
        said += (
            f", and wakes at {show.minute(state.wakes_at)}"
            if state.wakes_at
            else ". Nothing is scheduled, so it stays asleep until you wake it"
        )
    return said


@host_group.command("status", cls=PhloCommand)
@json_option
def status(output_json: bool) -> None:
    """Say whether the machine is awake, and when it wakes next. This does not wake it.

    Examples:
        phlo host status
    """
    project = _required()
    state = _guarded(lambda: project.host.state(project.plan))
    lines = [_in_words(project.plan.name, state)]
    if state.problem:
        lines.append(f"Problem: {state.problem}")
    report(
        "\n".join(lines),
        name=project.plan.name,
        state=state.state,
        wakes_at=state.wakes_at.astimezone(UTC).isoformat() if state.wakes_at else None,
        problem=state.problem,
        output_json=output_json,
    )


# -- use it


@host_group.command("open", cls=PhloCommand)
@click.option(
    "--port",
    type=click.IntRange(1, 65535),
    default=None,
    help="The port for Observatory on this computer (default: the project's OBSERVATORY_PORT, "
    "else 3001).",
)
@require_mutation_authorization("host.use")
def open_command(port: int | None) -> None:
    """Open the machine's Observatory on this computer, until you press Ctrl-C.

    Nobody else can open it there, because the connection uses your own sign-in at the
    provider. The machine stays awake for as long as this runs. After `phlo share on` you
    use the shared address, like everyone else, and this command keeps the machine awake
    for all of you.

    Examples:
        phlo host open
    """
    from phlo.cli.commands.services.containerless import process_services
    from phlo.infrastructure.sign_in import observatory_port

    project = _required()
    port = port or observatory_port(project.root)
    if "observatory" not in process_services(project.root):
        raise user_error("This project has no Observatory yet", run="phlo services add observatory")
    if not _guarded(project.wake):
        raise user_error("The machine has no version of the project yet", run="phlo deploy VERSION")

    address = _guarded(project.shared_at)

    def opened(there: int | None) -> None:
        show.done(
            f"Observatory for {project.plan.name} is open",
            {
                "Open": address or f"http://localhost:{there}",
                "Until": "you press Ctrl-C; the machine stays awake as long",
            },
        )

    try:
        asyncio.run(project.carry(None if address else port, opened))
    except KeyboardInterrupt:
        show.line("\nClosed. The machine will go to sleep in a few minutes.")
        return
    except (TimeoutError, ConnectionError) as exc:
        raise user_error("The machine did not answer", details=["Try again in a minute"]) from exc
    except OSError as exc:
        raise user_error(
            f"Port {port} on this computer is in use",
            details=[
                "Stop your own Observatory with phlo services stop, or choose another port: "
                f"phlo host open --port {port + 1}"
            ],
        ) from exc
    raise user_error("The connection to the machine ended", run="phlo host open")


@host_group.command("run", cls=PhloCommand, context_settings={"ignore_unknown_options": True})
@click.argument("command", nargs=-1, required=True, type=click.UNPROCESSED)
@require_mutation_authorization("host.use")
def run_command(command: tuple[str, ...]) -> None:
    """Run COMMAND in the project's folder on the machine, waking it first.

    \b
    Examples:
      phlo host run -- phlo status
      phlo host run -- phlo run dlt_orders --partition 2026-01-31
      phlo host run -- bash
    """
    project = awake()
    raise SystemExit(project.run(command, terminal=has_terminal()))


# -- secrets


def _own_secrets(root: Path) -> dict[str, str]:
    from phlo.config.project_secrets import read_project_secrets

    return {name: value for name, value in read_project_secrets(root / ".phlo").items() if value}


def _refuse_kept_elsewhere(root: Path) -> None:
    from phlo.config.project_secrets import secrets_form

    form = secrets_form(root / ".phlo")
    if form == "encrypted":
        raise user_error(
            "This project's secrets are encrypted and travel with each version",
            details=["Change them here, commit, and deploy that version"],
        )
    if form == "provider":
        raise user_error(
            "This project keeps its secrets in a secret manager, "
            "and the machine reads them from there"
        )


@host_group.command("secrets", cls=PhloCommand)
@click.argument("names", nargs=-1)
@click.option("-y", "--yes", is_flag=True, help="Copy them without asking.")
@json_option
@require_mutation_authorization("host.secrets")
@show.while_working(lambda **_: "Copying secrets")
def secrets_command(names: tuple[str, ...], yes: bool, output_json: bool) -> None:
    """Copy secrets of this project to the machine.

    Without NAMES it copies the ones the machine does not have. To replace a value on the
    machine, name that secret. The values are never shown.

    \b
    Examples:
      phlo host secrets
      phlo host secrets SHOP_API_KEY
    """
    project = awake()
    _refuse_kept_elsewhere(project.root)
    mine = _own_secrets(project.root)
    if unknown := [name for name in names if name not in mine]:
        raise user_error(f"This project has no secret {unknown[0]}", run="phlo secrets list")
    there = _guarded(project.secret_names)
    chosen = list(names) or sorted(mine.keys() - there)
    if chosen:
        confirm_action(f"Copy {', '.join(chosen)} to {project.plan.name}?", yes=yes, abort=True)
        _guarded(lambda: project.send_secrets({name: mine[name] for name in chosen}))
        project.report("Restarting the services, so that they see the new secrets")
        _guarded(lambda: project.output("phlo services restart", what="Restarting the services"))
    report(
        f"Copied {len(chosen)} secret{'' if len(chosen) == 1 else 's'} to {project.plan.name}."
        if chosen
        else f"{project.plan.name} already has every secret of this project.",
        copied=chosen,
        output_json=output_json,
    )


# -- data


@host_group.command("bring-tables", cls=PhloCommand)
@click.option("-y", "--yes", is_flag=True, help="Replace what the machine has without asking.")
@require_mutation_authorization("host.tables")
@show.while_working(lambda **_: "Bringing the tables")
def bring_tables(yes: bool) -> None:
    """Copy this folder's tables, runs and secrets to the machine, replacing what it has.

    It makes a backup here, and restores it there. Do it once, right after the first
    `phlo deploy`: from then on the machine loads its own data.

    Examples:
        phlo host bring-tables
    """
    project = awake()
    name = project.plan.name
    confirm_action(
        f"Replace the tables and runs on {name} with those of this folder?", yes=yes, abort=True
    )
    made = subprocess.run(
        [
            *(sys.executable, "-m", "phlo", "backup", "create"),
            *("--no-upload", "--json", "--reason", f"to bring to {name}"),
        ],
        cwd=project.root,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        text=True,
        check=False,
    )
    if made.returncode != 0:
        raise user_error("The backup failed, so nothing was copied")
    data = json.loads(made.stdout[made.stdout.index("{") :])["data"]
    backup = Path(data["path"])
    show.meanwhile(f"Copying it to {name}")
    ended = _guarded(
        lambda: project.bring(backup, ["phlo", "restore", backup.name, "--confirm", backup.name])
    )
    if ended != 0:
        raise SystemExit(ended)
    show.done(
        f"{name} has your tables",
        note="only one of the two should load data from now on",
        next=[("phlo services stop", "stop this one")],
    )


# -- deploy


def deploy_there(
    project: HostedProject,
    version: str | None,
    *,
    options: list[str],
    yes: bool,
    output_json: bool,
    looks: bool,
) -> int:
    """What `phlo deploy` does in a project with a machine. Returns how it ended."""
    _guarded(project.host.ready)
    chosen = _guarded(lambda: _to_send(project, version)) if version else None
    if not _guarded(project.wake):
        if chosen is None:
            raise user_error(
                "The machine has no version of the project yet", run="phlo deploy VERSION"
            )
        if looks:
            _would_be_first(project, chosen, output_json=output_json)
            return 0
        _first(project, chosen, yes=yes)
        if output_json:
            from phlo.cli.output import json_envelope

            show.raw(json_envelope(data={"commit": chosen.commit}, status="deployed"))
        else:
            _tell_times(project)
            show.done(
                f"{chosen.name} is live on {project.plan.name}",
                next=[("phlo host open", "open its Observatory")],
            )
        return 0
    if chosen is not None:
        project.report(f"Sending {chosen.name} to {project.plan.name}")
        _guarded(lambda: project.send(chosen))
        _let_read_secrets(project, chosen, looks=looks)
        if "--replace-roles" not in options and _roles_are_here(project, chosen, looks=looks):
            options = [*options, "--replace-roles"]
    command = ["phlo", "deploy", *([chosen.name] if chosen else []), *options]
    asks = has_terminal() and not (yes or output_json or looks)
    if not asks and not looks:
        confirm_action(f"Put it live on {project.plan.name}?", yes=yes, abort=True)
        command.append("--yes")
    show.leave()  # The command there shows its own steps.
    ended = project.run(command, terminal=asks)
    if ended == 0 and not looks and not output_json:
        _tell_times(project)
    return ended


def _would_be_first(project: HostedProject, version: Version, *, output_json: bool) -> None:
    if output_json:
        from phlo.cli.output import json_envelope

        show.raw(json_envelope(data={"commit": version.commit, "first": True}, status="planned"))
        return
    show.line(f"{version.name} would be the first version on {project.plan.name}.")


def _to_send(project: HostedProject, version: str) -> Version:
    """The commit that the name stands for, if it is one that can run on the machine."""
    from phlo.capabilities.hosts import HostError
    from phlo.config.committed_project import read_committed_document
    from phlo.hosting.client import Version
    from phlo.runs.code_version import git

    root = project.root
    commit = git(root, "rev-parse", "--verify", "--end-of-options", f"{version}^{{commit}}")
    if not commit:
        raise HostError(f"There is no version {version} in this repository", hint="git tag")
    settings = read_committed_document(root, commit)
    if (settings.get("host") or {}).get("name") != project.plan.name:
        raise HostError(
            f"phlo.yaml in {version} does not mention the machine {project.plan.name} yet",
            hint='commit it, and deploy that: git commit -am "Run on a machine of its own"',
        )
    if git(root, "cat-file", "-e", f"{commit}:uv.lock") is None:
        raise HostError(
            f"{version} has no uv.lock, so the packages to install are not pinned",
            hint="run uv lock, commit uv.lock, and deploy that",
        )
    is_tag = git(root, "rev-parse", "--verify", f"refs/tags/{version}") is not None
    return Version(commit, version if is_tag else commit[:10])


def _first(project: HostedProject, version: Version, *, yes: bool) -> None:
    """Put the first version on an empty machine."""
    from phlo.config.project_secrets import secrets_form

    name = project.plan.name
    form = secrets_form(project.root / ".phlo")
    values = _own_secrets(project.root) if form == "plaintext" else {}
    show.heading(f"{version.name} is the first version on {name}")
    if values:
        show.facts({"Secrets": f"copied there too: {', '.join(sorted(values))}"})
    confirm_action(f"Put it live on {name}?", yes=yes, abort=True)
    project.report("Copying the project")
    _guarded(lambda: project.send(version))
    project.report("Installing its Python packages, which takes a few minutes the first time")
    _guarded(lambda: project.install(version))
    _let_read_secrets(project, version)
    if values:
        project.report("Copying the secrets")
        _guarded(lambda: project.send_secrets(values))
    project.report("Loading the project")
    _guarded(lambda: project.check(version))
    project.report("Starting the services")
    _guarded(project.begin)
    _guarded(project.wake)


def _let_read_secrets(project: HostedProject, version: Version, *, looks: bool = False) -> None:
    """See that the machine can open the secrets that come encrypted with the version.

    With ``looks``, nothing in this folder changes.
    """
    from phlo.config import sops_dotenv
    from phlo.config.project_secrets import add_recipient, encrypted_secrets_path, secrets_form
    from phlo.runs.code_version import git

    phlo_dir = project.root / ".phlo"
    where = encrypted_secrets_path(phlo_dir).relative_to(project.root).as_posix()
    sent = git(project.root, "show", f"{version.commit}:{where}")
    if sent is None:
        return
    key = _guarded(
        lambda: project.output("phlo secrets key", what="Making a key for the machine")
    ).split()[0]
    held = sops_dotenv.parse(sent)
    if key in held.recipients:
        names = {item[0] for item in held.items if isinstance(item, tuple)}
        if missing := sorted(_guarded(project.secret_names) - names):
            project.report(
                f"{version.name} does not include these secrets that are on the machine, so they "
                f"will not be used from now on: {', '.join(missing)}"
            )
        return
    problem = f"{project.plan.name} cannot open the secrets of {version.name}"
    if looks:
        raise user_error(
            problem,
            details=[
                "Without --dry-run, phlo deploy adds the machine's key to the encrypted secrets"
            ],
        )
    # The key goes into the files of this folder, so they must be those of the version.
    here = git(project.root, "rev-parse", "HEAD")
    if here != version.commit or secrets_form(phlo_dir) != "encrypted":
        raise user_error(
            problem,
            details=[
                f"The machine's key can only be added when {version.name} is checked out and "
                f"{where} is as it is in that version. Check it out, and deploy again:",
                f"  git checkout {version.name}",
                "  phlo deploy HEAD",
            ],
        )
    add_recipient(phlo_dir, key)
    raise user_error(
        problem,
        details=[
            "The machine's key has been added to the encrypted secrets. Commit that change, "
            "and deploy again:",
            f'  git commit -m "Let {project.plan.name} read the secrets" {where}',
            "  phlo deploy HEAD",
        ],
    )


def _roles_are_here(project: HostedProject, version: Version, *, looks: bool) -> bool:
    """Whether the version may replace the roles there, since they were brought here before.

    People get roles in the machine's Observatory. When the version changes those files too,
    the first deploy brings what the machine has to this folder, for a person to look at.
    """
    from phlo.deploy.hold import write_file
    from phlo.runs.code_version import git

    there = _guarded(lambda: project.changed_roles(version))
    if not there:
        return False
    root, name = project.root, project.plan.name
    problem = f"Somebody changed who may do what on {name}, and {version.name} changes that too"
    if looks:
        raise user_error(
            problem,
            details=[
                "Without --dry-run, phlo deploy copies the machine's changes into this folder"
            ],
        )
    # What this folder has is brought together with the machine's, so it must be that version.
    if git(root, "rev-parse", "HEAD") != version.commit:
        raise user_error(
            problem,
            details=[
                f"The two sets of changes can only be merged when {version.name} is checked out. "
                "Check it out, and deploy again:",
                f"  git checkout {version.name}",
                "  phlo deploy HEAD",
                f"Or keep only the files from {version.name}: "
                f"phlo deploy {version.name} --replace-roles",
            ],
        )
    note = root / _ROLES_BROUGHT
    known = json.loads(note.read_text("utf-8")) if note.is_file() else {}
    files = " ".join(sorted(there))
    then = [
        "Look at them, commit them, and deploy again:",
        f'  git add {files} && git commit -m "Merge the roles from {name}"',
        "  phlo deploy HEAD",
    ]
    if all(known.get(path) == file["now"] for path, file in there.items()):
        if git(root, "status", "--porcelain", "--", *there):
            raise user_error(
                problem, details=[f"The changes are already in {files}. {then[0]}", *then[1:]]
            )
        return True
    conflicts = [
        path for path, file in sorted(there.items()) if not _bring_together(root / path, file)
    ]
    note.parent.mkdir(parents=True, exist_ok=True)
    write_file(note, json.dumps({path: file["now"] for path, file in there.items()}) + "\n")
    raise user_error(
        problem,
        details=[
            f"Both sets of changes are now in {files} in this folder.",
            *(
                f"In {path} both changed the same lines, which are marked with <<<<<<<. "
                "Choose which to keep."
                for path in conflicts
            ),
            *then,
        ],
    )


def _bring_together(mine: Path, there: dict[str, str]) -> bool:
    """Give a file of this folder the machine's changes too. False when both change a line."""
    text = mine.read_bytes().decode("utf-8") if mine.is_file() else there["base"]
    with tempfile.TemporaryDirectory() as folder:
        for name, content in {"here": text, "before": there["base"], "there": there["now"]}.items():
            (Path(folder) / name).write_bytes(content.encode())
        merged = subprocess.run(
            ["git", "merge-file", "-p", "here", "before", "there"],
            cwd=folder,
            capture_output=True,
            check=False,
        )
    if not 0 <= merged.returncode < 128:
        raise user_error(f"git could not merge {mine.name}: {merged.stderr.decode()}")
    mine.parent.mkdir(exist_ok=True)
    mine.write_bytes(merged.stdout)
    return merged.returncode == 0


def _tell_times(project: HostedProject) -> None:
    """When it wakes by itself, and what is not taken care of yet."""
    from phlo.config.project import load_backup_config
    from phlo.config.project_secrets import secrets_form

    said = _guarded(
        lambda: project.ask("wakes", str(_KNOWN_SECONDS), what="Asking when the next load is")
    )
    zones: dict[str, set[str]] = {}
    for item in said["times"]:
        zones.setdefault(item["timezone"], set()).add(item["cron"])
    if zones:
        times = "; ".join(f"{', '.join(sorted(crons))} ({zone})" for zone, crons in zones.items())
        show.fact("Sleeps", f"when nothing runs, and wakes for: {times}")
    else:
        show.fact("Sleeps", "when nothing runs. No schedule wakes it, but phlo host open does")
    if hours := said["hours"]:
        crons = ", ".join(item["cron"] for item in hours)
        zone = hours[0]["timezone"]
        show.fact("Stays awake", f"during the hours set in host.awake: {crons} ({zone})")
    if said["watches"]:
        show.fact(
            "Watched",
            f"{', '.join(said['watches'])}, only while the machine is awake. Times under "
            "host.wake in phlo.yaml wake it for that",
        )
    backup = load_backup_config(project.root)
    if backup.schedule is None or backup.remote is None:
        show.fact(
            "Backups", "none is sent off the machine yet, and its disk is on a single computer"
        )
        show.then(
            "phlo backup remote on --endpoint <url> --bucket <name>", "send backups to a bucket"
        )
    if secrets_form(project.root / ".phlo") == "plaintext":
        there = _guarded(project.secret_names)
        if missing := sorted(_own_secrets(project.root).keys() - there):
            show.fact("Secrets", f"the machine does not have {', '.join(missing)}")
            show.then("phlo host secrets", "copy what is missing")


__all__ = ["awake", "deploy_there", "host_error", "host_group", "hosted"]
