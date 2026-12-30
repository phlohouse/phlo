"""Fresh lakehouse projects for live package tests.

A live test proves a package the way a user meets it: it creates a new
project with ``phlo init``, adds the package's services with
``phlo services add``, starts them with ``phlo services start`` and then
asks the running service to do its job. Nothing is mocked and nothing is
configured by hand, so a package that needs an extra setting to work fails
here.

Example:
    >>> import pytest
    >>> from phlo_testing.live import live_project
    >>>
    >>> pytestmark = [pytest.mark.integration, pytest.mark.live]
    >>>
    >>> @pytest.fixture(scope="module")
    ... def project():
    ...     with live_project("hasura") as project:
    ...         project.add("hasura")
    ...         project.start("postgres", "hasura")
    ...         yield project

Set ``PHLO_LIVE_KEEP=1`` to leave the project and its containers in place
after a run, and ``PHLO_LIVE_ROOT`` to choose where projects are created
(the container runtime must be able to bind-mount that directory). On a host
that cannot run a service as shipped (a sandbox that forbids raising file
limits, say), ``PHLO_LIVE_COMPOSE_OVERRIDES`` names a Compose file whose
services are layered over the matching services of every live project. Behind a
TLS-inspecting proxy, ``PHLO_LIVE_CA_CERTS`` names a directory of ``*.crt``
files copied into each project's ``.phlo/certs`` so image builds trust it.
"""

from __future__ import annotations

import json
import os
import random
import shutil
import socket
import subprocess
import sys
import time
import uuid
from contextlib import contextmanager, suppress
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Any

import requests
from phlo.yaml_reader import load_yaml
from phlo.yaml_writer import dump_yaml
from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

if TYPE_CHECKING:
    from collections.abc import Callable, Generator, Mapping, Sequence

#: Seconds allowed for a phlo command that does not start containers.
COMMAND_TIMEOUT = 300.0
#: Seconds ``phlo services start`` waits for readiness unless a test says otherwise.
READY_TIMEOUT = 600.0


class LiveSettings(BaseSettings):
    """Where and how live runs happen on this machine, from the process environment."""

    model_config = SettingsConfigDict(env_prefix="PHLO_LIVE_", env_file=None, extra="ignore")

    root: str | None = Field(default=None, description="Directory live projects are created in.")
    keep: bool = Field(
        default=False, description="Leave the project and its containers in place after a run."
    )
    compose_overrides: str | None = Field(
        default=None,
        description="Compose file layered over the services a live project has.",
    )
    ca_certs: str | None = Field(
        default=None,
        description="Directory of extra CA certificates copied into each live project.",
    )


class LiveCommandError(RuntimeError):
    """A phlo command failed in a live project; carries its output."""


@dataclass
class LiveProject:
    """A fresh phlo project on disk and the commands a user would run in it."""

    directory: Path
    phlo_source: Path | None = None
    # Compose settings a test layers over its own services (network aliases,
    # say), merged with PHLO_LIVE_COMPOSE_OVERRIDES at start.
    compose_layer: dict[str, dict[str, Any]] = field(default_factory=dict)
    _started: bool = field(default=False, repr=False)

    @property
    def name(self) -> str:
        """The project name, which is also the Compose project name."""
        return self.directory.name

    @property
    def phlo_dir(self) -> Path:
        """The project's generated ``.phlo`` directory."""
        return self.directory / ".phlo"

    def phlo(
        self,
        *args: str,
        timeout: float = COMMAND_TIMEOUT,
        check: bool = True,
        env: Mapping[str, str] | None = None,
        stdin: str | None = None,
    ) -> subprocess.CompletedProcess[str]:
        """Run ``phlo`` in the project with the interpreter running the tests."""
        return _run(
            [sys.executable, "-m", "phlo", *args],
            cwd=self.directory,
            timeout=timeout,
            check=check,
            env=env,
            stdin=stdin,
        )

    def phlo_json(self, *args: str, timeout: float = COMMAND_TIMEOUT) -> Any:
        """Run a phlo command with ``--json`` and return its ``data``."""
        result = self.phlo(*args, "--json", timeout=timeout)
        return json.loads(result.stdout)["data"]

    def add(self, *services: str) -> None:
        """Add optional services to the project without starting them."""
        for service in services:
            self.phlo("services", "add", service, "--no-start")

    def start(
        self,
        *services: str,
        profiles: Sequence[str] = (),
        ready_timeout: float = READY_TIMEOUT,
        build: bool = False,
    ) -> None:
        """Start services (all default services when none are named) and wait for readiness."""
        command = ["services", "start", "--ready-timeout", str(int(ready_timeout))]
        if services:
            command += ["--service", ",".join(services)]
        for profile in profiles:
            command += ["--profile", profile]
        if build:
            command.append("--build")
        self._started = True
        self._apply_host_overrides()
        self.phlo(*command, timeout=ready_timeout + COMMAND_TIMEOUT)

    def _apply_host_overrides(self) -> None:
        """Layer ``PHLO_LIVE_COMPOSE_OVERRIDES`` and the test's own layer over the services."""
        source = LiveSettings().compose_overrides
        if not source and not self.compose_layer:
            return
        generated = load_yaml((self.phlo_dir / "docker-compose.yml").read_text("utf-8"))
        overrides = (load_yaml(Path(source).read_text(encoding="utf-8")) or {}) if source else {}
        present = {
            name: dict(config)
            for name, config in (overrides.get("services") or {}).items()
            if name in generated.get("services", {})
        }
        for name, config in self.compose_layer.items():
            present[name] = {**present.get(name, {}), **config}
        target = self.phlo_dir / "overrides" / "compose.yaml"
        if present:
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(dump_yaml({"services": present}), encoding="utf-8")
        else:
            target.unlink(missing_ok=True)

    def stop(self) -> None:
        """Stop every service and delete the project's volumes."""
        self.phlo("services", "stop", "--volumes", "--yes", timeout=COMMAND_TIMEOUT, check=False)
        self._started = False

    def host_port(self, service: str, container_port: int | None = None) -> int:
        """Return the host port a running service publishes."""
        for entry in self.phlo_json("services", "ports"):
            if entry["service"] != service or entry.get("host_port") is None:
                continue
            if container_port is None or entry.get("container_port") == container_port:
                return int(entry["host_port"])
        raise LookupError(f"{service} publishes no host port for {container_port or 'any port'}")

    def url(self, service: str, path: str = "", container_port: int | None = None) -> str:
        """Return a loopback URL for a running service's published port."""
        return f"http://127.0.0.1:{self.host_port(service, container_port)}{path}"

    def secret(self, name: str) -> str:
        """Return a generated project secret, as ``phlo secrets get`` prints it."""
        return self.phlo("secrets", "get", name).stdout.strip().splitlines()[-1]

    def setting(self, name: str, default: str | None = None) -> str:
        """Return a non-secret setting from the project's generated environment."""
        env_file = self.phlo_dir / "overrides" / ".env"
        for line in env_file.read_text(encoding="utf-8").splitlines():
            key, separator, value = line.partition("=")
            if separator and key.strip() == name:
                return value.strip()
        if default is None:
            raise LookupError(f"{name} is not set in {env_file}")
        return default

    def exec(
        self,
        service: str,
        *command: str,
        timeout: float = COMMAND_TIMEOUT,
        stdin: str | None = None,
    ) -> subprocess.CompletedProcess[str]:
        """Run a command inside a running service container."""
        return self.phlo(
            "services", "exec", "--no-tty", service, "--", *command, timeout=timeout, stdin=stdin
        )

    def psql(self, sql: str, *, database: str | None = None) -> str:
        """Run SQL in the project's PostgreSQL as its owner and return psql's output."""
        script = (
            'exec psql -v ON_ERROR_STOP=1 -At -U "$POSTGRES_USER" -d "${1:-$POSTGRES_DB}" -c "$0"'
        )
        command = ["sh", "-c", script, sql, *([database] if database else [])]
        return self.exec("postgres", *command).stdout

    def logs(self, service: str, *, tail: int = 200) -> str:
        """Return the recent logs of one service."""
        result = self.phlo("services", "logs", service, "--tail", str(tail), check=False)
        return result.stdout + result.stderr

    def write(self, relative: str, content: str) -> Path:
        """Write a file inside the project, creating parent directories."""
        path = self.directory / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")
        return path


def wait_until(
    probe: Any,
    *,
    timeout: float = 120.0,
    interval: float = 2.0,
    describe: str = "condition",
) -> Any:
    """Call ``probe`` until it returns a truthy value; fail with the last error after ``timeout``."""
    deadline = time.monotonic() + timeout
    last: BaseException | None = None
    while True:
        try:
            value = probe()
            if value:
                return value
        except (AssertionError, requests.RequestException, LookupError, LiveCommandError) as exc:
            last = exc
        if time.monotonic() >= deadline:
            raise AssertionError(f"timed out after {timeout:.0f}s waiting for {describe}: {last!r}")
        time.sleep(interval)


def _live_root() -> Path:
    configured = LiveSettings().root
    root = Path(configured).expanduser() if configured else Path.home() / "tmp" / "phlo-live"
    root.mkdir(parents=True, exist_ok=True)
    return root


def _workspace_source() -> Path | None:
    """The phlo source tree these tests run from, when they run from one."""
    for parent in Path(__file__).resolve().parents:
        if (parent / "packages").is_dir() and (parent / "src" / "phlo").is_dir():
            return parent
    return None


@contextmanager
def live_project(
    label: str,
    *,
    template: str = "basic",
    stack: str = "lake",
    dev: bool = False,
    init_args: Sequence[str] = (),
    init_options: Sequence[str] = (),
    configure: Callable[[dict[str, Any]], None] | None = None,
    packages: Sequence[str] = (),
    services: bool = True,
) -> Generator[LiveProject, None, None]:
    """Create a fresh project, hand it to the test, then stop it and delete it.

    The project is a lake unless the test names another ``stack``, because most live
    tests need its services.

    ``dev`` mounts the source tree these tests run from into the Dagster
    containers, which a test needs when it materialises assets with code that
    is not released yet. Service-only tests leave it off and run the published
    images exactly as a fresh project would. ``configure`` edits the new
    project's ``phlo.yaml`` (as a mapping) before its services are generated,
    the way a user would to choose a different provider. ``init_options`` are
    extra ``phlo init`` options (``init_args`` go to ``phlo services init``). ``packages`` are
    added to the project's dependencies, as ``uv add`` would, so the pipeline
    containers install them. ``services=False`` is for a project that runs on this
    machine alone: nothing is generated or started for it.
    """
    source = _workspace_source()
    if dev and source is None:
        raise RuntimeError("dev live projects need the phlo source tree")
    directory = _live_root() / f"live-{label}-{uuid.uuid4().hex[:6]}"
    project = LiveProject(directory=directory, phlo_source=source)
    init = ["init", directory.name, "--template", template, "--stack", stack]
    init += list(init_options)
    _run([sys.executable, "-m", "phlo", *init], cwd=directory.parent, timeout=COMMAND_TIMEOUT)
    if packages:
        _add_dependencies(directory / "pyproject.toml", packages)
    if configure is not None:
        config_path = directory / "phlo.yaml"
        config = load_yaml(config_path.read_text(encoding="utf-8")) or {}
        configure(config)
        config_path.write_text(dump_yaml(config), encoding="utf-8")
    services_init = ["services", "init", *init_args]
    if dev:
        services_init += ["--dev", "--phlo-source", str(source)]
    else:
        services_init.append("--no-dev")
    keep = LiveSettings().keep
    try:
        # Extra CAs go in before services init, so the TLS trust bundle carries them.
        certs = LiveSettings().ca_certs
        if certs:
            shutil.copytree(certs, project.phlo_dir / "certs", dirs_exist_ok=True)
        if services:
            project.phlo(*services_init)
        yield project
    except BaseException:
        if project._started:
            status = project.phlo("services", "status", check=False)
            sys.stderr.write(f"\n--- {project.name}: services status ---\n{status.stdout}\n")
            _report_troubled_containers(project.name)
        raise
    finally:
        if not keep:
            if services:
                project.stop()
            shutil.rmtree(directory, ignore_errors=True)


def _report_troubled_containers(project_name: str) -> None:
    """Print the last log lines of every container that is not running healthily.

    The project is removed once the failure propagates, so this is the only
    record of why a service never became ready.
    """
    listing = subprocess.run(
        [
            "docker",
            "ps",
            "--all",
            "--filter",
            f"label=com.docker.compose.project={project_name}",
            "--format",
            "{{.Names}}\t{{.Status}}",
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    for line in listing.stdout.splitlines():
        name, _, status = line.partition("\t")
        if status.startswith("Up") and "unhealthy" not in status and "starting" not in status:
            continue
        if status.startswith("Exited (0)"):
            continue
        logs = subprocess.run(
            ["docker", "logs", "--tail", "60", name], capture_output=True, text=True, check=False
        )
        sys.stderr.write(f"\n--- {name} ({status}) ---\n{logs.stdout}{logs.stderr}\n")


# Ports that were given out and may not be listened on yet.
_given_ports: set[int] = set()


def free_port() -> int:
    """Return a host port nothing is listening on, and that no other test was given.

    The port is below the ranges that Linux and macOS give to outgoing connections:
    one of those could take it before the caller's service listens.
    """
    # Each parallel worker has ports of its own.
    workers = int(os.environ.get("PYTEST_XDIST_WORKER_COUNT", "1"))
    worker = int(os.environ.get("PYTEST_XDIST_WORKER", "gw0").removeprefix("gw"))
    left = sorted(set(range(20000 + worker, 32000, workers)) - _given_ports)
    # Not the shared generator: a seed would give separate runs the same ports.
    for port in random.SystemRandom().sample(left, min(100, len(left))):
        with socket.socket() as probe, suppress(OSError):
            probe.bind(("127.0.0.1", port))
            _given_ports.add(port)
            return port
    raise RuntimeError("no free port between 20000 and 32000")


def _add_dependencies(pyproject: Path, packages: Sequence[str]) -> None:
    """Append packages to ``[project].dependencies``, as ``uv add`` does."""
    text = pyproject.read_text(encoding="utf-8")
    marker = "dependencies = [\n"
    if marker not in text:
        raise RuntimeError(f"{pyproject} has no dependencies list to extend")
    added = "".join(f'    "{package}",\n' for package in packages)
    pyproject.write_text(text.replace(marker, marker + added, 1), encoding="utf-8")


def _run(
    command: Sequence[str],
    *,
    cwd: Path,
    timeout: float,
    check: bool = True,
    env: Mapping[str, str] | None = None,
    stdin: str | None = None,
) -> subprocess.CompletedProcess[str]:
    merged = {**os.environ, **(env or {})}
    # The project decides its own stack; settings leaking in from the test
    # process would make the run differ from a user's.
    for leaked in (
        "PHLO_DEFAULT_CAPABILITIES",
        # Set for unit tests; services that run as processes would inherit them.
        "PHLO_ENV",
        "PHLO_OBSERVATORY_SETTINGS_BACKEND",
        "COMPOSE_PROJECT_NAME",
        # A developer's or runner's cloud credentials are not the project's.
        "AWS_ACCESS_KEY_ID",
        "AWS_SECRET_ACCESS_KEY",
        "AWS_SESSION_TOKEN",
        "AWS_CA_BUNDLE",
    ):
        merged.pop(leaked, None)
    result = subprocess.run(
        list(command),
        cwd=cwd,
        capture_output=True,
        text=True,
        timeout=timeout,
        check=False,
        env=merged,
        input=stdin,
    )
    if check and result.returncode != 0:
        shown = " ".join(command[2:] if command[:2] == [sys.executable, "-m"] else command)
        raise LiveCommandError(
            f"`{shown}` exited {result.returncode} in {cwd}\n"
            f"--- stdout ---\n{result.stdout[-4000:]}\n--- stderr ---\n{result.stderr[-4000:]}"
        )
    return result
