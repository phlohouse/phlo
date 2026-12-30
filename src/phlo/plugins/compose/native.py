"""
Native Process Manager

Manages native (subprocess) execution of services without Docker.
Used for running phlo-api and Observatory natively.
"""

from __future__ import annotations

import asyncio
import json
import os
import re
import shutil
import signal
import socket
import subprocess
import sys
import time
from contextlib import suppress
from dataclasses import dataclass, field
from pathlib import Path
from re import Match
from typing import TYPE_CHECKING, TextIO
from urllib.parse import urlsplit

import click
import httpx

from phlo.logging import get_logger
from phlo.plugins.compose.generator import SERVICE_NAME_VARIABLE

if TYPE_CHECKING:
    from collections.abc import Callable, Iterable

    from phlo.plugins.discovery.services import ServiceDefinition

logger = get_logger(__name__)

NATIVE_STATE_FILE = "native-processes.json"
#: The services that someone stopped, of which no process or container is left to tell.
NATIVE_STOPPED_FILE = "native-stopped.json"


def native_state_path(project_root: Path) -> Path:
    """Where a project keeps which of its services are processes here."""
    return project_root / ".phlo" / NATIVE_STATE_FILE


def read_native_state(project_root: Path) -> dict[str, dict]:
    """The services that were started as processes; empty when none were."""
    path = native_state_path(project_root)
    return (json.loads(path.read_text(encoding="utf-8")) or {}) if path.exists() else {}


def stopped_processes(project_root: Path) -> list[str]:
    """The services someone stopped, and whose process or container is gone, until they start."""
    try:
        found = json.loads(_stopped_path(project_root).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    return sorted(map(str, found)) if isinstance(found, list) else []


def note_stopped(project_root: Path, names: Iterable[str]) -> None:
    """Keep that someone stopped these, so that they do not look broken or gone."""
    _keep_stopped(project_root, {*stopped_processes(project_root), *names})


def forget_stopped(project_root: Path, names: Iterable[str] = ()) -> None:
    """These start again or are removed; without names, all of them."""
    names = set(names)
    _keep_stopped(project_root, set(stopped_processes(project_root)) - names if names else set())


def _stopped_path(project_root: Path) -> Path:
    return project_root / ".phlo" / NATIVE_STOPPED_FILE


def _keep_stopped(project_root: Path, names: set[str]) -> None:
    path = _stopped_path(project_root)
    if names:
        path.write_text(json.dumps(sorted(names)), encoding="utf-8")
    else:
        path.unlink(missing_ok=True)


@dataclass
class NativeProcess:
    """Represents a running native process."""

    name: str
    process: subprocess.Popen[str]
    health_check_url: str | None = None
    started_at: float = field(default_factory=time.time)

    @property
    def is_running(self) -> bool:
        """Check if process is still running."""
        return self.process.poll() is None

    @property
    def pid(self) -> int:
        """Get process ID."""
        return self.process.pid


# The first start after an install also compiles every Python file, which takes a slow
# computer more than a minute.
START_SECONDS = 180


class NativeProcessManager:
    """Manages native processes for services in dev mode (no Docker)."""

    def __init__(
        self,
        project_root: Path,
        log_dir: Path | None = None,
        start_seconds: float = START_SECONDS,
    ):
        """Initialize a native process manager.

        ``project_root`` resolves service paths; ``log_dir`` optionally receives
        per-service log files; ``start_seconds`` is how long a service may take
        until it answers.
        """
        self.start_seconds = start_seconds

        self.project_root = project_root
        self.log_dir = log_dir
        self._processes: dict[str, NativeProcess] = {}

    def can_run_dev(self, service: ServiceDefinition) -> bool:
        """Check if a service can run in dev mode as a subprocess."""
        return bool(service.dev and service.dev.get("command"))

    def _expand_env_vars(self, value: str, env: dict[str, str]) -> str:
        """Expand ``${VAR}``, ``${VAR:-default}`` and ``${VAR:?why}`` in ``value``.

        As in Compose, ``:-`` and ``:?`` treat an empty value as missing. Raise
        KeyError when a placeholder has neither a usable value nor a default.
        """

        pattern = re.compile(r"\$\{([A-Z0-9_]+)(?::([-?])([^}]*))?\}")

        def repl(match: Match[str]) -> str:
            """Resolve a single environment placeholder match."""

            var, operator, argument = match.groups()
            if env.get(var) or (operator is None and var in env):
                return env[var]
            if operator == "-":
                return argument
            raise KeyError(var)

        return pattern.sub(repl, value)

    async def start_service(
        self,
        service: ServiceDefinition,
        env_overrides: dict[str, str] | None = None,
    ) -> NativeProcess | None:
        """Start a service as a subprocess in dev mode.

        Return the NativeProcess handle, or None when the service is not supported.
        """
        try:
            prepared = self._prepare_service_start(service, env_overrides)
            if prepared is None:
                return None
            command, env, cwd = prepared
            health_check_url = service.dev.get("health_check")
            if isinstance(health_check_url, str):
                health_check_url = self._expand_env_vars(health_check_url, env)
        except KeyError as missing:
            # A required ${NAME} with no value: nothing was launched yet.
            logger.error(
                "service_dev_value_unset", service_name=service.name, variable=missing.args[0]
            )
            return None
        if shutil.which(command[0], path=env.get("PATH")) is None:
            logger.error("service_program_missing", service_name=service.name, program=command[0])
            click.echo(
                f"    {service.name} runs the program {command[0]}, which is not installed here.",
                err=True,
            )
            return None
        if health_check_url and self._port_taken(health_check_url):
            # Its answer would pass for the service's own.
            logger.error("service_port_in_use", service_name=service.name, address=health_check_url)
            click.echo(
                f"    {urlsplit(health_check_url).port} is in use by another program; stop it, "
                f"or give {service.name} another port under env: in phlo.yaml.",
                err=True,
            )
            return None
        launched = self._launch_service_process(service, command, env, cwd)
        if launched is None:
            return None
        process, previous_signal_mask = launched

        try:
            native_process = NativeProcess(
                name=service.name,
                process=process,
                health_check_url=health_check_url,
            )
            self._processes[service.name] = native_process
        except BaseException:
            self._stop_untracked_process(process)
            raise
        finally:
            if previous_signal_mask is not None:
                signal.pthread_sigmask(signal.SIG_SETMASK, previous_signal_mask)

        if not native_process.is_running:
            logger.warning("service_exited_during_start", service_name=service.name)
            del self._processes[service.name]
            return None

        if health_check_url and not await self._wait_for_health(health_check_url, native_process):
            logger.warning("service_health_check_failed_after_start", service_name=service.name)
            if native_process.is_running:
                longer = max(600, 2 * self.start_seconds)
                click.echo(
                    f"    {service.name} still ran, but did not answer within "
                    f"{self.start_seconds:g} s, so it was stopped. On a slow computer, allow "
                    f"longer: phlo services start --ready-timeout {longer:g} "
                    "(add a new service with --no-start first).",
                    err=True,
                )
            await self.stop_service(service.name)
            return None

        if not native_process.is_running:
            logger.warning("service_exited_during_start", service_name=service.name)
            del self._processes[service.name]
            return None
        return native_process

    def environment_of(
        self, service: ServiceDefinition, env_overrides: dict[str, str]
    ) -> dict[str, str]:
        """The environment the service's process gets, for a command run on its behalf."""
        prepared = self._prepare_service_start(service, env_overrides)
        return prepared[1] if prepared else {}

    def _prepare_service_start(
        self,
        service: ServiceDefinition,
        env_overrides: dict[str, str] | None,
    ) -> tuple[list[str], dict[str, str], Path] | None:
        if not self.can_run_dev(service):
            logger.warning("service_dev_mode_not_supported", service_name=service.name)
            return None

        dev_config = service.dev
        command = dev_config.get("command", [])

        if not command:
            logger.error("service_missing_dev_command", service_name=service.name)
            return None

        # Build environment. The manifest's dev environment is expanded against
        # the project's values too, so it can hand a project secret to a process
        # under another name (SEAWEEDFS_SECRET_KEY as AWS_SECRET_ACCESS_KEY);
        # the project's values still win over it.
        env = os.environ.copy()
        overrides: dict[str, str] = {}
        if env_overrides:
            overrides = {k: self._expand_env_vars(v, env) for k, v in env_overrides.items()}
        if dev_env := dev_config.get("environment"):
            context = {**env, **overrides}
            env.update(
                {
                    k: self._expand_env_vars(v, context) if isinstance(v, str) else str(v)
                    for k, v in dev_env.items()
                }
            )
        env.update(overrides)
        # Without a name of its own, every process's logs and traces say they are from "phlo".
        env[SERVICE_NAME_VARIABLE] = overrides.get(SERVICE_NAME_VARIABLE) or service.name

        project_venv = self.project_root / ".venv"
        project_venv_bin = project_venv / "bin"
        if project_venv_bin.exists():
            env["PATH"] = f"{project_venv_bin}{os.pathsep}{env.get('PATH', '')}"
            env["VIRTUAL_ENV"] = str(project_venv)
        else:
            # Without an environment of its own, the project uses the one phlo runs in.
            env["PATH"] = f"{Path(sys.executable).parent}{os.pathsep}{env.get('PATH', '')}"

        command = [self._expand_env_vars(arg, env) for arg in command if isinstance(arg, str)]

        # Resolve working directory
        cwd_template = dev_config.get("cwd", ".")
        cwd = self._resolve_path(cwd_template, service)

        if not self._run_service_build(service, dev_config, cwd, env):
            return None
        return command, env, cwd

    def _run_service_build(
        self,
        service: ServiceDefinition,
        dev_config: dict,
        cwd: Path,
        env: dict[str, str],
    ) -> bool:
        if not dev_config.get("requires_build"):
            return True
        build_if_missing = dev_config.get("build_if_missing")
        if isinstance(build_if_missing, str) and (cwd / build_if_missing).resolve().exists():
            return True
        build_cmd = dev_config.get("build_command", [])
        if not build_cmd:
            return True
        logger.info("service_build_started", service_name=service.name)
        try:
            build_result = subprocess.run(
                build_cmd,
                cwd=cwd,
                env=env,
                capture_output=True,
                text=True,
                timeout=300,
            )
        except subprocess.TimeoutExpired:
            logger.error("service_build_timed_out", service_name=service.name)
            return False
        if build_result.returncode:
            logger.error(
                "service_build_failed",
                service_name=service.name,
                stderr=build_result.stderr,
            )
            return False
        return True

    def _launch_service_process(
        self,
        service: ServiceDefinition,
        command: list[str],
        env: dict[str, str],
        cwd: Path,
    ) -> tuple[subprocess.Popen[str], set[int] | None] | None:
        logger.info(
            "service_dev_starting",
            service_name=service.name,
            command=" ".join(command),
        )
        log_file: TextIO | None = None
        previous_signal_mask: set[int] | None = None
        try:
            stdout = None
            if self.log_dir is not None:
                self.log_dir.mkdir(parents=True, exist_ok=True)
                log_path = self.log_dir / f"{service.name}.log"
                log_file = log_path.open("a", encoding="utf-8")  # noqa: SIM115
                stdout = log_file
            restore_child_signal_mask: Callable[[], object] | None = None
            if hasattr(signal, "pthread_sigmask"):
                signal_mask = signal.pthread_sigmask(
                    signal.SIG_BLOCK, {signal.SIGINT, signal.SIGTERM}
                )
                previous_signal_mask = signal_mask

                def _restore_child_signal_mask() -> None:
                    """Restore the invoking process signal mask before native exec."""
                    signal.pthread_sigmask(signal.SIG_SETMASK, signal_mask)

                restore_child_signal_mask = _restore_child_signal_mask
            process = subprocess.Popen(
                command,
                cwd=cwd,
                env=env,
                # With the terminal's, a terminal or an ssh command would stay open for as
                # long as the service runs.
                stdin=subprocess.DEVNULL,
                stdout=stdout,
                stderr=subprocess.STDOUT,
                text=True,
                start_new_session=True,
                preexec_fn=restore_child_signal_mask,
            )
        except Exception:
            logger.exception("service_start_failed", service_name=service.name)
            if previous_signal_mask is not None:
                signal.pthread_sigmask(signal.SIG_SETMASK, previous_signal_mask)
            return None
        finally:
            if log_file is not None:
                log_file.close()  # The process has its own handle.
        return process, previous_signal_mask

    async def stop_service(self, name: str, timeout: float = 10) -> bool:
        """Stop a native service, waiting up to ``timeout`` seconds for shutdown.

        Return True when stopped; False when not found or shutdown failed.
        """
        native_process = self._processes.get(name)
        if not native_process:
            return False

        process = native_process.process
        if not native_process.is_running:
            del self._processes[name]
            return True

        # Each subprocess starts a session, so target its whole process group.
        # A service command can delegate to children which would otherwise keep
        # its port bound after the leader exits.
        logger.info("service_stopping", service_name=name, pid=process.pid)
        try:
            self._signal_process_group(process, signal.SIGTERM)
        except ProcessLookupError:
            pass
        except Exception:
            logger.exception("service_stop_failed", service_name=name)
            return False

        deadline = time.monotonic() + timeout
        if not await self._wait_for_process_group_exit(process, deadline):
            logger.warning("service_force_kill", service_name=name)
            try:
                self._signal_process_group(process, signal.SIGKILL)
            except ProcessLookupError:
                pass
            except Exception:
                logger.exception("service_force_kill_failed", service_name=name)
                return False
            # A successful group SIGKILL terminates every live member. Do not
            # wait for killpg(..., 0) to fail: Linux still reports zombies as
            # process-group members until their eventual parent reaps them.

        try:
            process.wait(timeout=5)
        except subprocess.TimeoutExpired:
            logger.error("service_leader_survived_shutdown", service_name=name)
            return False
        except Exception:
            logger.exception("service_reap_failed", service_name=name)
            return False

        del self._processes[name]
        return True

    async def stop_all(self, timeout: int = 10) -> None:
        """Stop all running native services."""
        for name in list(self._processes.keys()):
            await self.stop_service(name, timeout)

    def get_running_services(self) -> list[str]:
        """Get list of running service names."""
        return [name for name, proc in self._processes.items() if proc.is_running]

    def get_process(self, name: str) -> NativeProcess | None:
        """Get a native process by name."""
        return self._processes.get(name)

    def _signal_process_group(self, process: subprocess.Popen[str], sig: signal.Signals) -> None:
        """Signal a native process group, falling back to its leader."""
        try:
            os.killpg(process.pid, sig)
        except (AttributeError, OSError):
            process.send_signal(sig)

    def _stop_untracked_process(self, process: subprocess.Popen[str]) -> None:
        """Terminate and reap a process that failed before manager registration."""
        try:
            self._signal_process_group(process, signal.SIGTERM)
            process.wait(timeout=5)
        except subprocess.TimeoutExpired:
            try:
                self._signal_process_group(process, signal.SIGKILL)
                process.wait(timeout=5)
            except Exception:
                logger.exception("service_untracked_cleanup_failed", pid=process.pid)
        except Exception:
            logger.exception("service_untracked_cleanup_failed", pid=process.pid)

    async def _wait_for_process_group_exit(
        self, process: subprocess.Popen[str], deadline: float
    ) -> bool:
        """Wait until a native process group is gone before ``deadline``."""
        while True:
            with suppress(subprocess.TimeoutExpired):
                process.wait(timeout=0)
            if not self._process_group_exists(process):
                return True
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                return False
            await asyncio.sleep(min(remaining, 0.1))

    def _process_group_exists(self, process: subprocess.Popen[str]) -> bool:
        """Return whether a native process group still has a member."""
        try:
            os.killpg(process.pid, 0)
        except ProcessLookupError:
            return False
        except (AttributeError, OSError):
            return process.poll() is None
        return True

    def _resolve_path(self, template: str, service: ServiceDefinition) -> Path:
        """Resolve path template."""
        resolved = template
        if "{project_root}" in resolved:
            resolved = resolved.replace("{project_root}", str(self.project_root))
        if "{source}" in resolved and service.source_path:
            resolved = resolved.replace("{source}", str(service.source_path))
        if "{source_path}" in resolved and service.source_path:
            resolved = resolved.replace("{source_path}", str(service.source_path))
        return Path(resolved)

    async def _wait_for_health(self, url: str, native_process: NativeProcess) -> bool:
        """Wait until the service answers at ``url`` (http, or tcp for a bare connection).

        A process that has ended will never answer, so waiting stops with it.
        """
        deadline = time.monotonic() + self.start_seconds
        async with httpx.AsyncClient(timeout=5.0, trust_env=False) as client:
            while native_process.is_running and time.monotonic() < deadline:
                try:
                    if await self._answers(client, url):
                        return True
                except (OSError, httpx.HTTPError):
                    logger.debug("health_check_poll_failed", url=url)
                await asyncio.sleep(0.25)
        return False

    async def _answers(self, client: httpx.AsyncClient, url: str) -> bool:
        """Whether something serves ``url`` now."""
        parts = urlsplit(url)
        if parts.scheme != "tcp":
            return (await client.get(url)).status_code < 500
        _, writer = await asyncio.wait_for(
            asyncio.open_connection(parts.hostname, parts.port), timeout=5
        )
        writer.close()
        await writer.wait_closed()
        return True

    def _port_taken(self, url: str) -> bool:
        """Whether another program already listens where the service is about to."""
        parts = urlsplit(url)
        if parts.hostname is None or parts.port is None:
            return False
        try:
            with socket.create_connection((parts.hostname, parts.port), timeout=1):
                return True
        except OSError:
            return False
