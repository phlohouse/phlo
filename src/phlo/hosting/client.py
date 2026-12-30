"""This computer's side: wake the project's machine, and do something with the project there."""

from __future__ import annotations

import asyncio
import json
import shlex
import subprocess
import tempfile
import time
import uuid
from dataclasses import dataclass
from typing import IO, TYPE_CHECKING, Any

from phlo.capabilities.hosts import HostError, HostPlan, Progress, ProjectHost
from phlo.deploy.answers import last_json
from phlo.hosting import machine, relay
from phlo.runs.code_version import git

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping, Sequence
    from pathlib import Path

_READY_SECONDS = 600.0
_LOOK_SECONDS = 3.0
# So many starts that lead nowhere are a fault, not bad luck.
_ENDS = 3
_LAST_LINES = 25
# The commit to send, under a name of its own: a bundle holds names, and not every commit has one.
_SENT = "refs/phlo/sent"

_PROBE = (
    f"if [ -e {machine.AWAKE} ]; then echo awake; "
    f"elif [ -e {machine.PROJECT}/{machine.MARK.as_posix()} ]; then echo starting; "
    "else echo empty; fi"
)
# Only the newest version is unpacked by hand. Later ones go live with `phlo deploy` there.
_RECEIVE = f"""\
set -eu
mkdir -p {machine.PROJECT} {machine.DATA}/incoming
bundle={machine.DATA}/incoming/$$
trap 'rm -f "$bundle"' EXIT
cat > "$bundle"
cd {machine.PROJECT}
[ -d .git ] || git init --quiet
git fetch --quiet "$bundle" '+{_SENT}:{_SENT}' '+refs/tags/*:refs/tags/*'
"""


@dataclass(frozen=True, slots=True)
class Version:
    """A version of the project here, to send."""

    commit: str
    # Its tag, if someone asked for that, so that the host calls it the same.
    name: str


@dataclass
class HostedProject:
    """The project in ``root`` on its machine."""

    root: Path
    host: ProjectHost
    plan: HostPlan
    report: Progress = lambda _message: None
    # Who sits here, for the records on the machine.
    person: str | None = None
    clock: Callable[[], float] = time.monotonic
    pause: Callable[[float], None] = time.sleep

    # -- commands

    def argv(self, text: str, *, terminal: bool = False) -> list[str]:
        """What to run here to run ``text`` there."""
        return list(self.host.command(self.plan, machine.as_command(text), terminal=terminal))

    def output(self, text: str, *, given: IO[bytes] | bytes | None = None, what: str) -> str:
        """What a command there prints. Raises HostError, with its last words, when it fails."""
        source: dict[str, Any] = (
            {"input": given}
            if isinstance(given, bytes)
            else {"stdin": subprocess.DEVNULL if given is None else given}
        )
        done = subprocess.run(self.argv(text), capture_output=True, check=False, **source)
        out = done.stdout.decode("utf-8", "replace")
        if done.returncode != 0:
            said = (out + "\n" + done.stderr.decode("utf-8", "replace")).strip().splitlines()
            raise HostError(f"{what} did not work:\n" + "\n".join(said[-_LAST_LINES:]))
        return out

    def ask(self, *arguments: str, given: bytes | None = None, what: str) -> Mapping[str, Any]:
        """Ask the phlo that is there something, through :mod:`phlo.hosting.answers`."""
        text = self._from_person(["python", "-m", "phlo.hosting.answers", *arguments])
        said = last_json(self.output(text, given=given, what=what))
        if "error" in said:
            raise HostError(f"{what} did not work:\n{said['error']}")
        return said

    def run(self, command: Sequence[str], *, terminal: bool) -> int:
        """Run a command there with this one's input and output, and return how it ended."""
        return subprocess.run(
            self.argv(self._from_person(command), terminal=terminal), check=False
        ).returncode

    def _from_person(self, command: Sequence[str]) -> str:
        who = [f"{machine.ASKED_BY}={self.person}"] if self.person else []
        return shlex.join(["env", *who, *command])

    def wake(self) -> bool:
        """Have the machine awake with its services up; False when it has no version yet."""
        deadline = self.clock() + _READY_SECONDS
        told, ended = False, 0
        while True:
            now = self.host.state(self.plan)
            state = now.state
            if state == "missing":
                raise HostError(
                    f"{self.host.title} has no machine {self.plan.name}",
                    hint=f"make it: phlo host add {self._provider_name()}",
                )
            if state == "asleep" and told:
                ended += 1
                if ended == _ENDS:
                    raise HostError(
                        f"{self.plan.name} starts and then stops again"
                        + (f"\n{now.problem}" if now.problem else "")
                    )
            if state != "awake" and not told:
                self.report(f"Waking {self.plan.name}")
                told = True
            try:
                self.host.wake(self.plan)
                said = self.output(_PROBE, what="Asking the machine whether it is ready").split()
            except HostError:
                if self.clock() > deadline:
                    raise
                said = []  # It may just have gone to sleep. The next time wakes it.
            if said[-1:] == ["awake"]:
                return True
            if said[-1:] == ["empty"]:
                return False
            if self.clock() > deadline:
                raise HostError(
                    f"The services on {self.plan.name} are still not up after "
                    f"{_READY_SECONDS / 60:g} minutes",
                    hint="check on it: phlo host status",
                )
            self.pause(_LOOK_SECONDS)

    def _provider_name(self) -> str:
        from phlo.hosting.settings import known_hosts

        return next((name for name, host in known_hosts().items() if host is self.host), "")

    # -- versions

    def send(self, version: Version) -> None:
        """Copy the version, its history and the tags in it to the machine."""
        there = self.output(
            f"git -C {machine.PROJECT} rev-parse --verify --quiet {_SENT} || true",
            what="Asking which version the machine has",
        ).split()
        known = there[-1:] if there and git(self.root, "cat-file", "-e", there[-1]) == "" else []
        tags = (git(self.root, "tag", "--merged", version.commit) or "").split()
        # A bundle with nothing in it is refused, and there may be a new tag. An older version
        # than the last one that was sent is there already too.
        if known and git(self.root, "merge-base", "--is-ancestor", version.commit, *known) == "":
            known = []
        git(self.root, "update-ref", _SENT, version.commit)
        with tempfile.TemporaryFile() as bundle:
            made = subprocess.run(
                [
                    "git",
                    "-C",
                    str(self.root),
                    "bundle",
                    "create",
                    "--quiet",
                    "-",
                    _SENT,
                    *(f"refs/tags/{tag}" for tag in tags),
                    *(f"^{commit}" for commit in known),
                ],
                stdout=bundle,
                stderr=subprocess.PIPE,
                check=False,
            )
            if made.returncode != 0:
                raise HostError(f"git could not pack the version: {made.stderr.decode().strip()}")
            bundle.seek(0)
            self.output(_RECEIVE, given=bundle, what="Copying the version")

    def install(self, version: Version) -> None:
        """Unpack the first version and install its Python packages."""
        self.output(
            f"cd {machine.PROJECT} && git checkout --quiet --force --detach {version.commit} "
            "&& uv sync --frozen",
            what="Installing the project",
        )

    def check(self, version: Version) -> None:
        """Load the first version there, as ``phlo deploy`` does with each later one."""
        said = last_json(self.output("python -m phlo.deploy.check", what=f"Loading {version.name}"))
        if "error" in said:
            raise HostError(f"{version.name} does not load on the machine:\n{said['error']}")

    def begin(self) -> None:
        """Let the services start: the project on the machine is complete."""
        self.ask("begin", what="Starting the project")

    def send_secrets(self, values: Mapping[str, str]) -> None:
        """Give the project there these secrets. They go through the command's input only."""
        self.ask("secrets", given=json.dumps(values).encode(), what="Copying the secrets")

    def secret_names(self) -> set[str]:
        """The secrets that have a value there."""
        return set(self.ask("secret-names", what="Reading the names of the secrets")["names"])

    def changed_roles(self, version: Version) -> dict[str, dict[str, str]]:
        """The files about people that were changed there, and that ``version`` changes too."""
        return dict(self.ask("roles", version.commit, what="Asking who was given a role")["files"])

    # -- Observatory

    def shared_at(self) -> str | None:
        """The address that others open it by, when it is shared."""
        return self.ask("shared", what="Asking whether Observatory is shared")["url"]

    async def carry(self, port: int | None, opened: Callable[[int | None], None]) -> None:
        """Pass this computer's ``port`` on to Observatory there, until the way there breaks.

        Without a port nothing listens here, and this only keeps the machine awake.
        """
        there = await asyncio.create_subprocess_exec(
            *self.argv("python -m phlo.hosting.relay"),
            stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.PIPE,
        )
        assert there.stdin is not None and there.stdout is not None
        try:
            async with asyncio.timeout(60):
                await relay.wait_for_hello(there.stdout)
            here = relay.Relay(there.stdout, there.stdin)
            if port is None:
                opened(None)
                await here.run()
                return
            server = await asyncio.start_server(here.accept, "127.0.0.1", port)
            async with server:
                opened(server.sockets[0].getsockname()[1])
                await here.run()
        finally:
            there.stdin.close()
            try:
                async with asyncio.timeout(5):
                    await there.wait()
            except TimeoutError:
                there.kill()

    # -- data

    def bring(self, backup: Path, command: Sequence[str]) -> int:
        """Copy a backup made here to the machine, and restore it there with ``command``."""
        folder = f"{machine.PROJECT}/.phlo/backups"
        half = f"{folder}/.{uuid.uuid4().hex}"
        packed = subprocess.Popen(
            ["tar", "-C", str(backup.parent), "-cf", "-", backup.name], stdout=subprocess.PIPE
        )
        assert packed.stdout is not None
        with packed.stdout:
            self.output(
                f"set -e; mkdir -p {half}; trap 'rm -rf {half}' EXIT; tar -C {half} -xf -; "
                f"rm -rf {folder}/{shlex.quote(backup.name)}; mv {half}/* {folder}/",
                given=packed.stdout,
                what="Copying the tables",
            )
        if packed.wait() != 0:
            raise HostError(
                "The backup could not be read, so the copy on the machine is not complete"
            )
        return self.run(command, terminal=False)
