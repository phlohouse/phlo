"""``phlo approved``: what someone approved on a page, done in the project's folder.

Observatory's chat can suggest a new text for a file, or a command. When a person
approves one, the helper on the host runs these commands. People have an editor
and a shell for the same, so they are not in the help.

Wired into the phlo CLI command tree by src/phlo/cli/main.py.
"""

from __future__ import annotations

import os
import re
import shutil
import signal
import subprocess
import sys
from contextlib import suppress
from pathlib import Path

import click

from phlo.cli import show
from phlo.cli.authorization_wrappers import require_mutation_authorization
from phlo.cli.contract import PhloCommand, PhloGroup
from phlo.cli.output import echo_json, json_option
from phlo.exceptions import PhloConfigError
from phlo.logging import get_logger

logger = get_logger(__name__)

#: How long a command from a page may take. Nobody is there to press Ctrl-C.
LONGEST_SECONDS = 600
# What the project is loaded from. A mistake in one of these stops every run.
_LOADED = frozenset({".py", ".sql", ".yml", ".yaml", ".toml"})


@click.group("approved", cls=PhloGroup, hidden=True)
def approved_group() -> None:
    """Do what someone approved on a page of Observatory."""


def _root() -> Path:
    from phlo.config.env import resolve_project_root

    return Path(resolve_project_root(None)).resolve()


def _why_not_loaded() -> str | None:
    """Why the project does not load now, or None when it does."""
    # A process of its own, because this one may have read the files of before.
    done = subprocess.run(
        [sys.executable, "-m", "phlo", "approved", "check"],
        capture_output=True,
        text=True,
        check=False,
    )
    return None if done.returncode == 0 else _in_short((done.stderr or done.stdout).strip())


def _in_short(said: str) -> str:
    """What an error of phlo comes from and where, without how Python got there."""
    cause = re.search(r"^Caused by: (.+)$", said, re.MULTILINE)
    if cause is None:
        first = said.partition("\n\n")[0].removeprefix("Error: ")
        return first[-2000:] or "phlo did not say why"
    places = re.findall(rf'File "{re.escape(str(_root()))}/([^"]+)", line (\d+)', said)
    where = f" ({places[-1][0]}, line {places[-1][1]})" if places else ""
    return cause[1][:2000] + where


@approved_group.command("write", cls=PhloCommand)
@click.argument("path")
@click.option("--was", required=True, help="The digest of the text it replaces, or 'new'.")
@click.option("--delete", "deletes", is_flag=True, help="Delete the file instead.")
@json_option
@require_mutation_authorization("approved.write", resource_id=lambda ctx: ctx.params["path"])
def write_cmd(path: str, was: str, deletes: bool, output_json: bool) -> None:
    """Write PATH with the text on standard input, unless the project then no longer loads."""
    from phlo import project_files
    from phlo.changes import live

    root = _root()
    content = None if deletes else sys.stdin.buffer.read().decode("utf-8")
    target = project_files.find_path(root, path)
    if not project_files.is_code(path):
        raise PhloConfigError(message=f"{path} is data, and pages change only the project's code")
    before = project_files.read_if_there(root, path)
    if (project_files.NEW if before is None else project_files.digest(before)) != was:
        raise PhloConfigError(
            message=f"{path} changed since this was written",
            suggestions=["Ask again, so that it starts from the file as it is now"],
        )
    live.replace_text(target, content)
    warnings = []
    if target.suffix in _LOADED and (why := _why_not_loaded()):
        live.replace_text(target, before)
        if _why_not_loaded() is None:
            raise PhloConfigError(
                message=(
                    f"{path} is as it was, because the project does not load with this change: {why}"
                )
            )
        # It was broken before, and may need more than one change.
        live.replace_text(target, content)
        warnings.append(f"The project does not load yet: {why}")
    logger.info("approved_file_written", path=path, deleted=deletes)
    commit = _commit(root, path, warnings)
    if not warnings:
        _reload(warnings)
    echo_json({"path": path, "deleted": deletes, "commit": commit}, warnings=warnings)


def _commit(root: Path, path: str, warnings: list[str]) -> str | None:
    from phlo.changes import live
    from phlo.config.project import load_project_model

    if not load_project_model(root).changes.commit:
        return None
    try:
        return live.commit(root, [path], f"Change {path}")
    except PhloConfigError as exc:
        warnings.append(f"The file is written but not committed: {exc.message}")
        return None


def _reload(warnings: list[str]) -> None:
    """Have the orchestrator use the new file for its schedules too."""
    from phlo.capabilities.interfaces import CodeReloadOrchestrator
    from phlo.cli.commands.exports import run_in_orchestrator
    from phlo.orchestrators.selection import get_active_orchestrator

    orchestrator = get_active_orchestrator()
    if isinstance(orchestrator, CodeReloadOrchestrator) and run_in_orchestrator(
        list(orchestrator.reload_command())
    ):
        warnings.append("The file is written, but the orchestrator could not load it.")


@approved_group.command("check", cls=PhloCommand)
@click.option("--local", is_flag=True, hidden=True)
def check_cmd(local: bool) -> None:
    """Load the project the way a run does, and fail when that does not work."""
    from phlo.application.discovery import discover_capabilities
    from phlo.cli.commands.exports import run_in_orchestrator
    from phlo.orchestrators.selection import get_active_orchestrator

    if not local:
        # The stack's own packages are where its runs are.
        status = run_in_orchestrator(["phlo", "approved", "check", "--local"])
        if status is not None:
            sys.exit(status)
    discover_capabilities()
    get_active_orchestrator().load_user_pipelines()


@approved_group.command("run", cls=PhloCommand)
@require_mutation_authorization("approved.run")
def run_cmd() -> None:
    """Run the command on standard input in the project's folder and environment."""
    from phlo.hostjobs.terminal_shell import environment_folder

    root = _root()
    command = sys.stdin.read()
    environment = {**os.environ, "PYTHONUNBUFFERED": "1"}
    if venv := environment_folder(root):
        environment["VIRTUAL_ENV"] = str(venv)
        environment["PATH"] = os.pathsep.join(
            [str(venv / "bin"), environment.get("PATH", os.defpath)]
        )
    process = subprocess.Popen(
        [shutil.which("bash") or "/bin/sh", "-c", command],
        cwd=root,
        env=environment,
        stdin=subprocess.DEVNULL,
        stderr=subprocess.STDOUT,
        start_new_session=True,
    )
    try:
        sys.exit(process.wait(timeout=LONGEST_SECONDS))
    except subprocess.TimeoutExpired:
        show.failed(f"Stopped after {LONGEST_SECONDS // 60} minutes")
        sys.exit(1)
    finally:
        # Also what it left running behind it.
        with suppress(ProcessLookupError):
            os.killpg(process.pid, signal.SIGKILL)
        process.wait()
