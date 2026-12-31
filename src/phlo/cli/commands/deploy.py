"""`phlo deploy VERSION | --back | --status`: change the live version of the project's code."""

from __future__ import annotations

import subprocess
import sys
from collections.abc import Iterable, Mapping
from pathlib import Path
from typing import TYPE_CHECKING, Any, NoReturn

import click

from phlo.cli import show
from phlo.cli.authorization_wrappers import require_mutation_authorization
from phlo.cli.contract import PhloCommand
from phlo.cli.output import confirm_action, json_envelope, user_error

if TYPE_CHECKING:
    from phlo.deploy.engine import Deployment, LiveVersion, Plan, Versions
    from phlo.upgrade.engine import CommandResult

_FILES_SHOWN = 20
_START_SECONDS = 600


def _fail(exc: Any) -> NoReturn:
    message, *details = str(exc).split("\n")
    raise user_error(message, details=[*details, *([f"Next: {exc.hint}"] if exc.hint else [])])


def _quiet(command: list[str], root: Path, what: str) -> None:
    """Run one of phlo's own commands without its output, unless it fails."""
    from phlo.deploy.engine import DeployError

    done = subprocess.run(
        [sys.executable, "-m", "phlo", *command],
        cwd=root,
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        check=False,
    )
    if done.returncode != 0:
        said = (done.stdout + "\n" + done.stderr).strip().splitlines()
        raise DeployError(f"{what} failed:\n" + "\n".join(said[-25:]))


class _Processes:
    """A project without containers: its services, if any, are processes here."""

    def __init__(self, root: Path) -> None:
        self._root = root

    def ask(self, module: str, *arguments: str) -> Mapping[str, Any]:
        """Run the module in this environment, where runs execute too."""
        from phlo.upgrade.engine import CommandResult

        done = subprocess.run(
            [sys.executable, "-m", module, *arguments],
            cwd=self._root,
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            check=False,
        )
        return _answer(CommandResult(done.returncode, done.stdout, done.stderr))

    def can_ask(self) -> bool:
        """Always: nothing has to be up."""
        return True

    def running(self) -> set[str]:
        """The services whose process is alive. A tool in a container has no project code."""
        from phlo.cli.commands.services.processes import running

        return set(running(self._root))

    def with_project(self) -> set[str]:
        """All of them: a process sees the project's folder as it is."""
        return self.running()

    def stop(self, services: Iterable[str]) -> None:
        """End the processes."""
        from phlo.cli.commands.services.processes import stop

        if names := sorted(services):
            _to_stderr(lambda: stop(names))

    def start(self, services: Iterable[str]) -> None:
        """Start the processes with the project's present settings."""
        if names := sorted(services):
            _quiet(["services", "start", "--service", ",".join(names)], self._root, "Starting them")

    def apply(self, services: Iterable[str], *, packages: bool) -> None:
        """Start the processes; the start reads ``phlo.yaml`` and this environment anew."""
        from phlo.cli.commands.services.processes import _enabled

        self.start(set(services) & set(_enabled(self._root)))

    def of_version(self, commit: str) -> set[str]:
        """The services its ``phlo.yaml`` enables."""
        from phlo.config.committed_project import read_committed_document
        from phlo.config.project import get_enabled_disabled_service_names

        settings = read_committed_document(self._root, commit)
        return set(get_enabled_disabled_service_names(settings)[0])


def _to_stderr(work: Any) -> None:
    from contextlib import redirect_stdout

    with redirect_stdout(sys.stderr):
        work()


def _answer(result: CommandResult) -> Mapping[str, Any]:
    from phlo.deploy.answers import last_json
    from phlo.deploy.engine import DeployError

    if result.returncode != 0:
        raise DeployError(result.tail())
    try:
        said = last_json(result.stdout)
    except ValueError as exc:
        raise DeployError(f"{exc}:\n{result.tail()}") from exc
    if "error" in said:
        raise DeployError(said["error"])
    return said


class _Containers:
    """A project whose services are containers."""

    def __init__(self, root: Path, service: str | None) -> None:
        from phlo.secret_rotation import RotationStack
        from phlo.upgrade.engine import subprocess_runner

        self._root = root
        self._service = service
        self._stack = RotationStack(root, subprocess_runner)

    def ask(self, module: str, *arguments: str) -> Mapping[str, Any]:
        """Run the module in the service that has the project's runtime."""
        from phlo.cli.infrastructure.compose import host_identity_exec_args
        from phlo.plugins.compose.secret_env import with_secret_env

        if self._service is None:
            return _Processes(self._root).ask(module, *arguments)
        command = with_secret_env(["python", "-m", module, *arguments])
        identity = host_identity_exec_args(self._service)
        user = identity[identity.index("--user") + 1] if identity else None
        home = [item for item in identity if item.startswith("HOME=")]
        return _answer(
            self._stack.exec_input(
                self._service, ["env", *home, *command] if home else command, input=None, user=user
            )
        )

    def can_ask(self) -> bool:
        """Whether that service is up."""
        return self._service is None or self._service in self.running()

    def running(self) -> set[str]:
        """The services whose container is running."""
        return set(self._stack.running_services())

    def _compose(self) -> dict[str, Any]:
        from phlo.yaml_reader import load_yaml

        text = (self._root / ".phlo" / "docker-compose.yml").read_text(encoding="utf-8")
        return (load_yaml(text) or {}).get("services") or {}

    def with_project(self) -> set[str]:
        """The services that mount the project's folder."""
        found = set()
        for name, service in self._compose().items():
            for volume in service.get("volumes") or ():
                source = volume.get("source") if isinstance(volume, dict) else volume.split(":")[0]
                if source and (self._root / ".phlo" / source).resolve() == self._root.resolve():
                    found.add(name)
        return found

    def stop(self, services: Iterable[str]) -> None:
        """Stop the containers; each gets its own grace period."""
        names = sorted(services)
        self._stack.stop_services(names, self._stack.profiles_for(names))

    def start(self, services: Iterable[str]) -> None:
        """Start the containers and wait until they are healthy."""
        from phlo.deploy.engine import DeployError

        names = sorted(services)
        self._stack.start_services(names, self._stack.profiles_for(names))
        if unhealthy := self._stack.wait_healthy(names, _START_SECONDS):
            raise DeployError(f"Not healthy after {_START_SECONDS} seconds: {', '.join(unhealthy)}")

    def apply(self, services: Iterable[str], *, packages: bool) -> None:
        """Start them as ``phlo services start`` does: hooks, images and checks included."""
        names = sorted(set(services) & set(self._compose()))
        if not names:
            return  # Without a name, the command starts the whole stack.
        command = ["services", "start", "--service", ",".join(names)]
        _quiet([*command, *(["--build"] if packages else [])], self._root, "Starting the services")

    def of_version(self, commit: str) -> set[str]:
        """Those in its committed Compose file without a profile, or enabled in ``phlo.yaml``."""
        from phlo.config.committed_project import read_committed_document
        from phlo.config.project import get_enabled_disabled_service_names
        from phlo.runs.code_version import git
        from phlo.yaml_reader import load_yaml

        compose = git(self._root, "show", f"{commit}:.phlo/docker-compose.yml")
        services = (load_yaml(compose or "") or {}).get("services") or {}
        enabled, disabled = get_enabled_disabled_service_names(
            read_committed_document(self._root, commit)
        )
        return {
            name
            for name, service in services.items()
            if name not in disabled and (name in enabled or not service.get("profiles"))
        }


def _deployment(root: Path, *, wait_minutes: float) -> Deployment:
    from phlo.cli.authorization import person_here
    from phlo.config.project import runs_without_containers
    from phlo.deploy.engine import Deployment
    from phlo.orchestrators.selection import get_active_orchestrator

    orchestrator = get_active_orchestrator()
    services = (
        _Processes(root)
        if runs_without_containers(root)
        else _Containers(root, orchestrator.exec_service_name())
    )
    return Deployment(
        root=root,
        services=services,
        orchestrator=orchestrator,
        # Not part of a --json answer, which has standard output to itself.
        report=show.meanwhile,
        by=person_here(),
        wait_seconds=wait_minutes * 60,
    )


def _show_plan(plan: Plan) -> None:
    count = len(plan.changed)
    show.heading(f"{plan.target.label} replaces {plan.current.label}")
    show.line()
    more = (
        f"and {count - _FILES_SHOWN} more: "
        f"git diff --stat {plan.current.commit[:10]} {plan.target.commit[:10]}"
    )
    files = [f"{kind:<8} {path}" for kind, path in plan.changed[:_FILES_SHOWN]]
    release = plan.release
    show.facts(
        {
            "Loads": f"yes, with {show.count(plan.assets, 'asset')}",
            "Files": "\n".join([*files, *([more] if count > _FILES_SHOWN else [])])
            or "none change",
            release[0] if release else "Release": f"{release[1]} to {release[2]}, after a backup"
            if release
            else None,
            "Packages": "others get installed, which can take a few minutes"
            if plan.packages
            else None,
            "Running jobs": "finish first; new ones wait until the version is live",
        }
    )
    show.line()


def _written(root: Path, live: LiveVersion | None) -> list[dict[str, Any]]:
    from dataclasses import asdict

    from phlo.deploy.engine import written_since

    if live is None or not live.at:
        return []
    return [asdict(table) for table in written_since(root, live.at)]


def _show_written(tables: list[dict[str, Any]], live: LiveVersion) -> None:
    if not tables:
        show.line(f"No table was written since {live.label} went live.\n")
        return
    show.heading(f"Written since {live.label} went live", "going back changes no data")
    show.table(
        ["Table", "Runs", "Last"],
        [[table["asset"], table["runs"], show.minute(table["last_at"])] for table in tables],
    )
    show.line()


def _status(root: Path, output_json: bool) -> None:
    from phlo.deploy.engine import read_versions, unfinished, version_before
    from phlo.deploy.hold import current_hold, deploy_at_work
    from phlo.runs.code_version import read_code_version

    versions = read_versions(root)
    folder = read_code_version(root)
    hold = current_hold(root)
    at_work = hold is not None and deploy_at_work(root)
    left = None if at_work else unfinished(root)
    written = _written(root, versions.live)
    if output_json:
        show.raw(json_envelope(data=_status_data(versions, folder, hold, at_work, left, written)))
        return
    if at_work and hold is not None:
        show.line(
            f"{hold.version} is being put live, since {show.minute(hold.since)}.\n", symbol="●"
        )
    elif left is not None:
        show.attention(
            f"The deploy of {left.target.label} stopped half-way, and no run starts",
            next=[("phlo deploy --back", f"return to {left.current.label}")],
        )
        show.line()
    elif hold is not None and not hold.version:
        show.line("The machine is going to sleep.\n")
    elif hold is not None:
        show.attention(
            f"The deploy of {hold.version} stopped before it changed anything, and no run starts",
            next=[("phlo deploy --back", "let runs start again")],
        )
        show.line()
    live = versions.live
    if live is None and (left is not None or hold is not None):
        return
    if live is None:
        show.line("No version was put live with phlo deploy yet.")
        show.facts({"Folder": folder.label if folder else "the project has no git commit"})
        show.what_next([("phlo deploy <version>", "put a git tag or commit live")])
        return
    changed = folder is not None and (folder.commit != live.commit or folder.modified)
    tables = ", ".join(table["asset"] for table in written[:5])
    back = version_before(root, versions)
    show.answer(
        "✓",
        f"{live.label} is live",
        {
            "Since": show.minute(live.at),
            "By": live.by or None,
            "Folder": f"changed since: it has {folder.label}" if changed and folder else None,
            "Written since": tables + (f" and {len(written) - 5} more" if len(written) > 5 else "")
            if written
            else None,
            "Before it": "\n".join(
                item.label + (f", live since {show.minute(item.at)}" if item.at else "")
                for item in reversed(versions.before[-5:])
            )
            or None,
        },
        next=[("phlo deploy --back", f"return to {back.label}")] if back else [],
    )


def _status_data(
    versions: Versions, folder: Any, hold: Any, at_work: bool, left: Any, written: list[Any]
) -> dict[str, Any]:
    from dataclasses import asdict

    stopped = (
        left.target.label if left else (hold.version or None) if hold and not at_work else None
    )
    return {
        "live": asdict(versions.live) if versions.live else None,
        "before": [asdict(item) for item in reversed(versions.before)],
        "folder": {"commit": folder.commit, "name": folder.name, "modified": folder.modified}
        if folder
        else None,
        "deploying": hold.version if at_work else None,
        "stopped_half_way": stopped,
        "written_since": written,
        "history": versions.log,
    }


def _doing(version: str | None, status: bool, dry_run: bool, **_: Any) -> str | None:
    if status:
        return None
    if dry_run:
        return f"Checking {version or 'the version before'}"
    return f"Putting {version} live" if version else "Going back"


@click.command("deploy", cls=PhloCommand)
@click.argument("version", required=False)
@click.option("--back", is_flag=True, help="Return to the version that was live before.")
@click.option("--status", is_flag=True, help="Show what is live, since when, and what came before.")
@click.option("--dry-run", is_flag=True, help="Check the version and show what changes, no more.")
@click.option(
    "--wait-minutes",
    type=click.FloatRange(min=0),
    default=60,
    show_default=True,
    help="How long to wait for running jobs before giving up without a change.",
)
@click.option(
    "--replace-roles",
    is_flag=True,
    help="Use the version's files in access/, even where the project's were changed since.",
)
@click.option("-y", "--yes", is_flag=True, help="Put it live without asking.")
@click.option("--json", "output_json", is_flag=True, help="Emit a structured command result.")
@require_mutation_authorization(
    "deploy", when=lambda given: not (given.get("status") or given.get("dry_run"))
)
@show.while_working(_doing)
def deploy_cmd(
    version: str | None,
    back: bool,
    status: bool,
    dry_run: bool,
    wait_minutes: float,
    replace_roles: bool,
    yes: bool,
    output_json: bool = False,
) -> None:
    """Put one version of this project live, or go back to the one before it.

    VERSION is a git tag or commit. It is first loaded in a separate copy, so a
    version that does not load never reaches the live project. Running jobs then
    finish while new ones wait, the project's folder changes to VERSION, and
    what became due meanwhile starts on it. If the live project does not load
    afterwards, it returns to the version it had.

    Going back changes the code only. Tables keep their rows and columns.

    Roles that people were given in Observatory since the last version are kept. When
    VERSION changes the same file in access/, phlo asks you to merge the two first.

    If the project has a machine from `phlo host add`, all of this happens on that
    machine. The first version is copied and installed there. `--dry-run` wakes the
    machine, copies the version and loads it there, but puts nothing live.

    \b
    Examples:
      phlo deploy v12
      phlo deploy --back
      phlo deploy --status
    """
    if sum((bool(version), back, status)) != 1:
        raise click.UsageError("Give a VERSION, or one of --back and --status.")
    root = Path.cwd()
    if not (root / "phlo.yaml").is_file():
        raise user_error("This folder has no phlo.yaml", details=["Run this in the project"])
    from phlo.cli.commands.host import deploy_there, hosted

    if there := hosted(root):
        given = [
            *(["--back"] if back else []),
            *(["--status"] if status else []),
            *(["--dry-run"] if dry_run else []),
            *(["--json"] if output_json else []),
            *(["--replace-roles"] if replace_roles else []),
            *([] if status else ["--wait-minutes", f"{wait_minutes:g}"]),
        ]
        raise SystemExit(
            deploy_there(
                there,
                version,
                options=given,
                yes=yes,
                output_json=output_json,
                looks=status or dry_run,
            )
        )
    if status:
        _status(root, output_json)
        return
    from phlo.deploy.engine import DeployError

    deployment = _deployment(root, wait_minutes=wait_minutes)
    deployment.replace_roles = replace_roles
    try:
        _deploy(deployment, version, dry_run=dry_run, yes=yes, output_json=output_json)
    except DeployError as exc:
        _fail(exc)


def _deploy(
    deployment: Deployment, version: str | None, *, dry_run: bool, yes: bool, output_json: bool
) -> None:
    from phlo.deploy import engine
    from phlo.runs.code_version import read_code_version

    root = deployment.root
    if not dry_run and engine.drop_stale_hold(deployment) and version is None:
        # The version before this one is not what a deploy that changed nothing asks for.
        here = read_code_version(root)
        if output_json:
            show.raw(json_envelope(data={"live": here.commit if here else None}, status="restored"))
        else:
            what = here.label if here else "The project"
            show.done(
                "Jobs start again",
                {"Live": what, "Last deploy": "stopped before it changed anything"},
            )
        return
    if version is None and engine.unfinished(root) is not None and not dry_run:
        restored = engine.finish_back(deployment)
        if output_json:
            show.raw(json_envelope(data={"live": restored.commit}, status="restored"))
        else:
            show.done(f"{restored.label} is live again")
        return
    plan = (
        engine.plan_back(deployment) if version is None else engine.plan_deploy(deployment, version)
    )
    if plan is None:
        if output_json:
            show.raw(json_envelope(data={"version": version}, status="unchanged"))
        else:
            show.done(f"Nothing changed: {version} is live already")
        return
    replaced = engine.read_versions(root).live
    written = _written(root, replaced) if plan.back else []
    if not output_json:
        _show_plan(plan)
        if plan.back and replaced is not None:
            _show_written(written, replaced)
    result = {**plan.to_dict(), **({"written_since": written} if plan.back else {})}
    if dry_run:
        if output_json:
            show.raw(json_envelope(data=result, status="planned"))
        else:
            show.note("Nothing changed: this only looked.")
        return
    confirm_action(f"Put {plan.target.label} live?", yes=yes, abort=True)
    if plan.release:
        deployment.report("Making a backup")
        _quiet(["backup", "create", "--reason", f"before {plan.target.label}"], root, "The backup")
    live = engine.put_live(deployment, plan)
    if output_json:
        show.raw(json_envelope(data={**result, "live_since": live.at}, status="deployed"))
        return
    show.done(
        f"{live.label} is live",
        note="every run from now on is marked with it",
        next=[]
        if plan.back
        else [
            ("phlo deploy --status", "see what is live"),
            ("phlo deploy --back", "return to the version before it"),
        ],
    )
