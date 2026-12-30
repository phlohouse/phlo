"""Drive one project's Compose stack from its own files on disk.

Backup and restore must work from whatever Compose and environment files the
project holds at that moment (including a rolled-back set during an upgrade
rollback), so nothing here consults installed plugins or service discovery.
"""

from __future__ import annotations

import json
import os
import subprocess
import tempfile
from contextlib import contextmanager, suppress
from dataclasses import dataclass, field
from pathlib import Path
from typing import IO, TYPE_CHECKING, Any

from phlo.config.project_file import read_project_document
from phlo.hostjobs import steps
from phlo.infrastructure.container_backend import (
    ContainerBackend,
    select_container_backend,
    wait_for_healthy_services,
)
from phlo.infrastructure.utils import stack_name
from phlo.runs.recorder import Asked

if TYPE_CHECKING:
    from collections.abc import Generator, Iterable, Mapping, Sequence

POSTGRES_SERVICE = "postgres"
_ALL_PROFILES = ("*",)
_DEFAULT_TIMEOUT = 600
HELPER_LABEL = "phlo.backup.helper"


def _say(names: list[str], state: steps.ServiceState) -> None:
    """Tell a page that follows how these services are. Without one it does nothing."""
    for name in names:
        steps.service(name, state)


class StackError(RuntimeError):
    """A container command failed; the message names the command, never secrets."""


@dataclass(frozen=True, slots=True)
class Mount:
    """One service mount as Compose resolved it."""

    type: str
    source: str
    target: str
    read_only: bool


@dataclass(frozen=True, slots=True)
class ServiceSpec:
    """The parts of a resolved Compose service that backup needs."""

    name: str
    image: str
    mounts: tuple[Mount, ...] = ()
    environment: dict[str, str] = field(default_factory=dict)
    labels: dict[str, str] = field(default_factory=dict)
    depends_on: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class StackModel:
    """The resolved project: services and named volumes (key -> engine name)."""

    services: dict[str, ServiceSpec]
    volumes: dict[str, str]


class Session:
    """A command in a service's container that stays open: write lines, read its answers."""

    def __init__(
        self, process: subprocess.Popen[bytes], said: IO[bytes], cmd: Sequence[str]
    ) -> None:
        """Wrap ``process``, whose errors go to the file ``said``."""
        self._process = process
        self._said = said
        self._cmd = cmd

    def send(self, text: str) -> None:
        """Write ``text`` to the command."""
        assert self._process.stdin is not None
        try:
            self._process.stdin.write(text.encode())
            self._process.stdin.flush()
        except OSError as exc:
            raise self._ended() from exc

    def read_until(self, marker: str) -> list[str]:
        """The non-empty lines the command prints before the line ``marker``."""
        assert self._process.stdout is not None
        lines: list[str] = []
        for raw in self._process.stdout:
            line = raw.decode().rstrip("\r\n")
            if line == marker:
                return lines
            if line:
                lines.append(line)
        raise self._ended()

    def _ended(self) -> StackError:
        code = self._process.wait()
        self._said.seek(0)
        detail = self._said.read().decode("utf-8", errors="replace").strip()
        return StackError(
            f"command ended early (exit {code}): {_describe(self._cmd)}"
            + (f"\n{detail[-2000:]}" if detail else "")
        )


def _settings(project_dir: Path) -> dict[str, Any]:
    if not (project_dir / "phlo.yaml").is_file():
        return {}
    return read_project_document(project_dir)


def project_name(project_dir: Path) -> str:
    """The name the project's stack and its backups carry."""
    return stack_name(_settings(project_dir).get("name"), project_dir)


def _read_backend_name(project_dir: Path) -> str | None:
    infrastructure = _settings(project_dir).get("infrastructure")
    if isinstance(infrastructure, dict):
        value = infrastructure.get("container_backend")
        return str(value) if value else None
    return None


def require_containers(project_dir: Path) -> None:
    """Refuse a project without containers for what only a container stack has."""
    if _read_backend_name(project_dir) == "none":
        raise StackError(
            "This project runs without containers, so it has no container stack to do this with."
        )


class ComposeStack:
    """A project's Compose stack, addressed only through its files on disk."""

    def __init__(
        self,
        project_dir: Path,
        *,
        backend: ContainerBackend | None = None,
        beside_processes: bool = False,
        name: str | None = None,
        settings: Mapping[str, str] | None = None,
    ) -> None:
        """Address the stack; ``beside_processes`` allows one that only holds added tools.

        ``name`` is what the engine calls it, when that is not the project's own name.
        ``settings`` go before what its files say, as variables of the shell do.
        """
        self.project_dir = Path(project_dir).resolve()
        self.phlo_dir = self.project_dir / ".phlo"
        configured = _read_backend_name(self.project_dir)
        if beside_processes:
            configured = "auto" if configured == "none" else configured
        else:
            require_containers(self.project_dir)
        if not (self.phlo_dir / "docker-compose.yml").is_file():
            raise StackError(
                f"{self.project_dir} has no .phlo/docker-compose.yml. "
                "Run `phlo services init` in the project first."
            )
        self.project_name = name or project_name(self.project_dir)
        self.backend = backend or select_container_backend(
            cli_backend=None, config_backend=configured
        )
        self._settings = dict(settings or {})
        self._model: StackModel | None = None

    # -- command plumbing -------------------------------------------------

    @property
    def engine(self) -> str:
        """The container engine binary (docker or podman)."""
        return self.backend.name

    def _environment(self) -> dict[str, str]:
        # Read for each command: making a Compose command puts the project's secrets there.
        return {**os.environ, **self._settings}

    def compose_cmd(self, *args: str, all_profiles: bool = False) -> list[str]:
        """Return a compose command for this project's own layered files."""
        base = self.backend.compose_base_cmd(
            phlo_dir=self.phlo_dir,
            project_name=self.project_name,
            profiles=_ALL_PROFILES if all_profiles else (),
        )
        return [*base, *args]

    def run(
        self,
        cmd: Sequence[str],
        *,
        stdin: IO[bytes] | bytes | None = None,
        stdout: IO[bytes] | None = None,
        timeout: int | None = _DEFAULT_TIMEOUT,
    ) -> bytes:
        """Run ``cmd`` in the project directory; raise StackError on failure."""
        input_bytes = stdin if isinstance(stdin, bytes) else None
        stdin_stream = None if isinstance(stdin, bytes) or stdin is None else stdin
        try:
            completed = subprocess.run(
                list(cmd),
                cwd=self.project_dir,
                env=self._environment(),
                input=input_bytes,
                stdin=stdin_stream,
                stdout=stdout if stdout is not None else subprocess.PIPE,
                stderr=subprocess.PIPE,
                timeout=timeout,
                check=False,
            )
        except FileNotFoundError as exc:
            raise StackError(f"{cmd[0]} is not installed or not on PATH") from exc
        except subprocess.TimeoutExpired as exc:
            raise StackError(f"timed out after {timeout}s: {_describe(cmd)}") from exc
        if completed.returncode != 0:
            detail = (completed.stderr or b"").decode("utf-8", errors="replace").strip()
            raise StackError(
                f"command failed (exit {completed.returncode}): {_describe(cmd)}"
                + (f"\n{detail[-2000:]}" if detail else "")
            )
        return completed.stdout or b""

    # -- model ------------------------------------------------------------

    def config(self, *, interpolate: bool = True) -> dict[str, Any]:
        """The merged Compose files, with every profile.

        Without ``interpolate`` the ``${NAME}`` references stay, so it holds no secrets.
        """
        options = () if interpolate else ("--no-interpolate",)
        return json.loads(
            self.run(self.compose_cmd("config", *options, "--format", "json", all_profiles=True))
        )

    def model(self) -> StackModel:
        """Resolve every service in every profile from the project's Compose files."""
        if self._model is None:
            self._model = parse_model(self.config())
        return self._model

    def reload(self) -> None:
        """Forget the cached model so the next read sees changed files."""
        self._model = None

    def running_services(self) -> list[str]:
        """Return the services with a running container in this project.

        The backend knows both the Docker and Podman Compose label schemes.
        """
        try:
            containers = self.backend.list_project_containers(self.project_name)
        except OSError as exc:
            raise StackError(f"cannot list the project's containers: {exc}") from exc
        names = {
            info.service for info in containers if info.service and info.state.lower() == "running"
        }
        return sorted(names)

    # -- lifecycle --------------------------------------------------------

    def stop(self, services: Iterable[str]) -> None:
        """Stop the named services, leaving their containers and volumes."""
        names = list(services)
        if names:
            _say(names, "stopping")
            with Asked("stop", names):
                self.run(self.compose_cmd("stop", *names, all_profiles=True))
            _say(names, "stopped")

    def start(self, services: Iterable[str]) -> None:
        """Start existing containers of the named services again, unchanged."""
        names = list(services)
        if names:
            _say(names, "starting")
            with Asked("start", names):
                self.run(self.compose_cmd("start", *names, all_profiles=True), timeout=1200)

    def wait_healthy(self, services: Iterable[str], timeout: float) -> list[str]:
        """Wait for the named services; return those not healthy within ``timeout``."""
        try:
            return wait_for_healthy_services(
                self.backend, self.project_name, list(services), timeout
            )
        except (OSError, subprocess.SubprocessError) as exc:
            raise StackError(f"cannot read the project's service states: {exc}") from exc

    def up(self, services: Iterable[str], *, wait: bool = True) -> None:
        """Create or recreate the named services so they pick up current files."""
        names = list(services)
        if not names:
            return
        args = ["up", "-d"]
        if wait:
            args.append("--wait")
        _say(names, "starting")
        with Asked("start", names):
            self.run(self.compose_cmd(*args, *names, all_profiles=True), timeout=1800)

    def exec(
        self,
        service: str,
        command: Sequence[str],
        *,
        stdin: IO[bytes] | bytes | None = None,
        stdout: IO[bytes] | None = None,
        timeout: int | None = 3600,
    ) -> bytes:
        """Run ``command`` inside the service's running container (no TTY)."""
        return self.run(
            self.compose_cmd("exec", "-T", service, *command, all_profiles=True),
            stdin=stdin,
            stdout=stdout,
            timeout=timeout,
        )

    @contextmanager
    def session(self, service: str, command: Sequence[str]) -> Generator[Session]:
        """Keep ``command`` open inside the service's running container for the block."""
        cmd = self.compose_cmd("exec", "-T", service, *command, all_profiles=True)
        with tempfile.TemporaryFile() as said:
            try:
                process = subprocess.Popen(
                    cmd,
                    cwd=self.project_dir,
                    env=self._environment(),
                    stdin=subprocess.PIPE,
                    stdout=subprocess.PIPE,
                    stderr=said,
                )
            except FileNotFoundError as exc:
                raise StackError(f"{cmd[0]} is not installed or not on PATH") from exc
            try:
                yield Session(process, said, cmd)
            finally:
                # The end of its input ends the command.
                for stream in (process.stdin, process.stdout):
                    if stream is not None:
                        with suppress(OSError):
                            stream.close()
                try:
                    process.wait(timeout=30)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait()

    # -- volumes ----------------------------------------------------------

    def volume_exists(self, name: str) -> bool:
        """Return whether the engine has a volume called ``name``."""
        try:
            self.run([self.engine, "volume", "inspect", name])
        except StackError:
            return False
        return True

    def create_volume(self, key: str, name: str) -> None:
        """Create a volume labelled so Compose adopts it as its own."""
        self.run(
            [
                self.engine,
                "volume",
                "create",
                "--label",
                f"com.docker.compose.project={self.project_name}",
                "--label",
                f"com.docker.compose.volume={key}",
                name,
            ]
        )

    def helper_run_args(self) -> list[str]:
        """The start of a ``run`` command for a throwaway helper container.

        Helpers stream whole volumes through their stdout. The engine's logging
        driver would otherwise write that stream a second time, several times
        larger, into the container's log (Docker's default json-file driver
        has no size limit), filling the engine's disk while the backup runs.
        The label lets a later backup remove helpers a crashed run left behind.
        """
        return [
            self.engine,
            "run",
            "--rm",
            "--log-driver",
            "none",
            "--label",
            f"{HELPER_LABEL}={self.project_name}",
            "--network",
            "none",
            "--user",
            "0:0",
        ]

    def helper(
        self,
        volume: str,
        script: str,
        *,
        image: str,
        read_only: bool,
        stdin: IO[bytes] | bytes | None = None,
        stdout: IO[bytes] | None = None,
        timeout: int | None = 3600,
    ) -> bytes:
        """Run a shell ``script`` in a throwaway, network-less container on ``volume``."""
        mount = f"{volume}:/volume" + (":ro" if read_only else "")
        cmd = [*self.helper_run_args(), "--entrypoint", "sh"]
        if stdin is not None:
            cmd.append("-i")
        cmd += ["-v", mount, image, "-c", script]
        return self.run(cmd, stdin=stdin, stdout=stdout, timeout=timeout)


def parse_model(config: dict[str, Any]) -> StackModel:
    """Build a StackModel from ``compose config --format json`` output."""
    services: dict[str, ServiceSpec] = {}
    for name, spec in (config.get("services") or {}).items():
        mounts = []
        for volume in spec.get("volumes") or ():
            if not isinstance(volume, dict):
                continue
            mounts.append(
                Mount(
                    type=str(volume.get("type") or ""),
                    source=str(volume.get("source") or ""),
                    target=str(volume.get("target") or ""),
                    read_only=bool(volume.get("read_only")),
                )
            )
        environment = spec.get("environment") or {}
        if isinstance(environment, list):
            environment = dict(item.split("=", 1) for item in environment if "=" in item)
        labels = spec.get("labels") or {}
        if isinstance(labels, list):
            labels = dict(item.split("=", 1) for item in labels if "=" in item)
        depends_on = spec.get("depends_on") or {}
        services[str(name)] = ServiceSpec(
            name=str(name),
            image=str(spec.get("image") or ""),
            mounts=tuple(mounts),
            environment={str(k): "" if v is None else str(v) for k, v in environment.items()},
            labels={str(k): "" if v is None else str(v) for k, v in labels.items()},
            depends_on=tuple(sorted(str(item) for item in depends_on)),
        )
    volumes = {
        str(key): str((value or {}).get("name") or key)
        for key, value in (config.get("volumes") or {}).items()
    }
    return StackModel(services=services, volumes=volumes)


def _describe(cmd: Sequence[str]) -> str:
    """Name the command without arguments that could carry secrets."""
    head = list(cmd[:2])
    for verb in ("exec", "run", "up", "stop", "start", "config", "ps", "volume"):
        if verb in cmd:
            return " ".join([*head, verb, "..."])
    return " ".join([*head, "..."])
