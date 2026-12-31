"""What phlo runs once when the computer has started, by the computer's own scheduler.

On Linux and macOS it is a line in the user's crontab, on Windows a task of Task Scheduler
that starts when its user signs in. Neither needs an administrator. Everything else that phlo
does by itself has its times in :mod:`phlo.hostjobs.upkeep`.
"""

from __future__ import annotations

import hashlib
import os
import shlex
import subprocess
import sys
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from pathlib import Path

Run = Callable[..., "subprocess.CompletedProcess[str]"]

# What a command needs to reach the container engine and to open the secrets.
_PASS_THROUGH = (
    "PATH",
    "DOCKER_HOST",
    "DOCKER_CONTEXT",
    "DOCKER_CONFIG",
    "CONTAINER_HOST",
    "SOPS_AGE_KEY_FILE",
    # Where phlo looks for the age keys when no variable names the file.
    "XDG_CONFIG_HOME",
)
# What cron itself gives a command.
_CRON_GIVES = ("HOME", "LOGNAME", "USER")


class BootError(RuntimeError):
    """The entry could not be made or read; the message says what to do."""


class NoCronError(BootError):
    """This computer has no cron, so nothing starts with it either."""


@dataclass(frozen=True, slots=True)
class BootCommand:
    """A phlo command that runs for one project when its computer has started."""

    name: str
    arguments: tuple[str, ...]
    log: Path

    @property
    def marker(self) -> str:
        """What tells this command's crontab line from the others."""
        return f"# phlo-{self.name} "

    def argv(self) -> list[str]:
        """The command: this interpreter's phlo, so the same install."""
        return [sys.executable, "-m", "phlo", *self.arguments]


#: The services of a project without containers.
SERVICES = BootCommand("start-at-boot", ("services", "start"), Path(".phlo/logs/start-at-boot.log"))
#: The helper, which has the times of phlo's own jobs.
HELPER = BootCommand("helper-at-boot", ("helper", "start"), Path(".phlo/logs/helper-at-boot.log"))


@dataclass(frozen=True, slots=True)
class Installed:
    """What the computer's scheduler holds for this project."""

    scheduler: str
    entry: str | None


def given_after_boot(env: Mapping[str, str]) -> dict[str, str]:
    """The part of a shell's variables that a command has after a restart."""
    return {name: env[name] for name in (*_CRON_GIVES, *_PASS_THROUGH) if env.get(name)}


def _tag(root: Path) -> str:
    return hashlib.sha256(str(root.resolve()).encode()).hexdigest()[:12]


def _read_crontab(run: Run) -> list[str]:
    try:
        completed = run(["crontab", "-l"], capture_output=True, text=True, check=False)
    except FileNotFoundError as exc:
        raise NoCronError(
            "this computer has no cron, which starts commands with the computer. Install it, for "
            "example with `apt install cron`"
        ) from exc
    if completed.returncode != 0:
        # "no crontab for <user>" is an empty table, anything else is a failure.
        if "no crontab" in (completed.stderr or "").lower():
            return []
        raise BootError(f"crontab -l failed: {(completed.stderr or '').strip()}")
    return completed.stdout.splitlines()


def _write_crontab(lines: list[str], run: Run) -> None:
    text = "\n".join(lines).strip("\n")
    completed = run(
        ["crontab", "-"],
        input=(text + "\n") if text else "",
        capture_output=True,
        text=True,
        check=False,
    )
    if completed.returncode != 0:
        raise BootError(f"crontab could not be written: {(completed.stderr or '').strip()}")


def cron_line(root: Path, command: BootCommand, env: Mapping[str, str] | None = None) -> str:
    """The crontab line for this project, tagged so that it can be found and removed."""
    root = root.resolve()
    env = os.environ if env is None else env
    exports = "".join(
        f"{name}={shlex.quote(env[name])} " for name in _PASS_THROUGH if env.get(name)
    )
    log = root / command.log
    argv = " ".join(shlex.quote(part) for part in command.argv())
    line = (
        f"cd {shlex.quote(str(root))} && mkdir -p {shlex.quote(str(log.parent))}"
        f" && {exports}{argv} >> {shlex.quote(str(log))} 2>&1"
        f" {command.marker}{_tag(root)} {root}"
    )
    # cron turns an unescaped % anywhere in the command into a newline.
    return "@reboot " + line.replace("%", "\\%")


def _is_ours(line: str, root: Path, command: BootCommand) -> bool:
    return f"{command.marker}{_tag(root)} " in line


def _task_name(root: Path, command: BootCommand) -> str:
    return f"phlo-{command.name}-{_tag(root)}"


def schtasks_args(root: Path, command: BootCommand) -> list[str]:
    """What makes the task on Windows."""
    argv = " ".join(f'"{part}"' if " " in part else part for part in command.argv())
    line = f'cmd /c cd /d "{root.resolve()}" && {argv}'
    name = _task_name(root, command)
    return ["schtasks", "/Create", "/F", "/TN", name, "/TR", line, "/SC", "ONLOGON"]


def install(
    root: Path, command: BootCommand, *, run: Run = subprocess.run, windows: bool | None = None
) -> Installed:
    """Run a command whenever the computer starts, in place of an entry that was there."""
    if os.name == "nt" if windows is None else windows:
        completed = run(schtasks_args(root, command), capture_output=True, text=True, check=False)
        if completed.returncode != 0:
            raise BootError(f"schtasks failed: {(completed.stderr or '').strip()}")
        return Installed("task-scheduler", _task_name(root, command))
    before = _read_crontab(run)
    line = cron_line(root, command)
    if line not in before:  # Writing it can make macOS ask for permission.
        _write_crontab([*(one for one in before if not _is_ours(one, root, command)), line], run)
    return Installed("cron", line)


def remove(
    root: Path, command: BootCommand, *, run: Run = subprocess.run, windows: bool | None = None
) -> bool:
    """Take the entry away; return whether there was one."""
    if os.name == "nt" if windows is None else windows:
        completed = run(
            ["schtasks", "/Delete", "/F", "/TN", _task_name(root, command)],
            capture_output=True,
            text=True,
            check=False,
        )
        return completed.returncode == 0
    try:
        lines = _read_crontab(run)
    except NoCronError:
        return False
    kept = [line for line in lines if not _is_ours(line, root, command)]
    if len(kept) == len(lines):
        return False
    _write_crontab(kept, run)
    return True


def installed(
    root: Path, command: BootCommand, *, run: Run = subprocess.run, windows: bool | None = None
) -> Installed:
    """This project's entry, if there is one."""
    if os.name == "nt" if windows is None else windows:
        name = _task_name(root, command)
        completed = run(
            ["schtasks", "/Query", "/TN", name], capture_output=True, text=True, check=False
        )
        return Installed("task-scheduler", name if completed.returncode == 0 else None)
    try:
        lines = _read_crontab(run)
    except BootError:
        return Installed("cron", None)
    return Installed("cron", next((line for line in lines if _is_ours(line, root, command)), None))
