"""Tests for NativeProcessManager.

Units cover dev-command gating, environment expansion with defaults, path
placeholder resolution (project root, source path, alias), process tracking
and stopping, and PATH setup prepending the project venv bin directory.
"""

from __future__ import annotations

import asyncio
import os
import signal
import socket
import sys
import time
from contextlib import suppress
from pathlib import Path
from unittest.mock import MagicMock

import pytest
from phlo_testing.live import free_port

import phlo.plugins.compose.native as compose_native
from phlo.plugins.compose.native import NativeProcess, NativeProcessManager
from phlo.plugins.discovery import ServiceDefinition


def _svc(name: str, dev: dict | None = None, **kwargs) -> ServiceDefinition:
    """Build a ServiceDefinition fixture, passing extra fields straight through."""
    return ServiceDefinition(
        name=name,
        description=f"{name} service",
        category="core",
        dev=dev if dev is not None else {},
        **kwargs,
    )


def _process_is_live(pid: int) -> bool:
    """Return false for exited processes, including Linux zombies."""
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False

    stat_path = Path(f"/proc/{pid}/stat")
    try:
        if not stat_path.exists():
            return True
        state = stat_path.read_text().rsplit(") ", 1)[1].split(maxsplit=1)[0]
    except (FileNotFoundError, ProcessLookupError):
        return False
    return state != "Z"


class TestCanRunDev:
    """Tests for `NativeProcessManager.can_run_dev`."""

    def test_returns_true_when_dev_has_command(self) -> None:
        """Verify services with a dev command are runnable."""
        mgr = NativeProcessManager(Path("/tmp"))
        svc = _svc("api", dev={"command": ["npm", "start"]})
        assert mgr.can_run_dev(svc) is True

    def test_returns_false_when_no_dev(self) -> None:
        """Verify services without dev config are not runnable."""
        mgr = NativeProcessManager(Path("/tmp"))
        svc = _svc("postgres")
        assert mgr.can_run_dev(svc) is False

    def test_returns_false_when_dev_has_no_command(self) -> None:
        """Verify missing dev command marks service as non-runnable."""
        mgr = NativeProcessManager(Path("/tmp"))
        svc = _svc("api", dev={"environment": {"PORT": "3000"}})
        assert mgr.can_run_dev(svc) is False


class TestExpandEnvVars:
    """Tests for `NativeProcessManager._expand_env_vars`."""

    def test_expands_simple_var(self) -> None:
        """Verify simple placeholder expansion."""
        mgr = NativeProcessManager(Path("/tmp"))
        result = mgr._expand_env_vars(
            "http://${HOST}:${PORT}", {"HOST": "localhost", "PORT": "3000"}
        )
        assert result == "http://localhost:3000"

    def test_uses_default_when_var_missing(self) -> None:
        """Verify default values are used for missing variables."""
        mgr = NativeProcessManager(Path("/tmp"))
        result = mgr._expand_env_vars("${HOST:-0.0.0.0}", {})
        assert result == "0.0.0.0"

    def test_prefers_env_value_over_default(self) -> None:
        """Verify explicit values override defaults."""
        mgr = NativeProcessManager(Path("/tmp"))
        result = mgr._expand_env_vars("${HOST:-0.0.0.0}", {"HOST": "myhost"})
        assert result == "myhost"

    def test_raises_key_error_for_missing_var_without_default(self) -> None:
        """Verify missing required placeholders raise `KeyError`."""
        mgr = NativeProcessManager(Path("/tmp"))
        with pytest.raises(KeyError, match="MISSING"):
            mgr._expand_env_vars("${MISSING}/path", {})

    def test_no_substitution_when_no_vars(self) -> None:
        """Verify plain strings are returned unchanged."""
        mgr = NativeProcessManager(Path("/tmp"))
        assert mgr._expand_env_vars("plain-string", {}) == "plain-string"


class TestResolvePath:
    """Tests for `NativeProcessManager._resolve_path`."""

    def test_replaces_project_root(self) -> None:
        """Verify `{project_root}` placeholders are resolved."""
        mgr = NativeProcessManager(Path("/my/project"))
        svc = _svc("api")
        result = mgr._resolve_path("{project_root}/dist", svc)
        assert result == Path("/my/project/dist")

    def test_replaces_source_path(self) -> None:
        """Verify `{source_path}` placeholders are resolved."""
        mgr = NativeProcessManager(Path("/my/project"))
        svc = _svc("api", source_path=Path("/pkg/src"))
        result = mgr._resolve_path("{source_path}/build", svc)
        assert result == Path("/pkg/src/build")

    def test_replaces_source_alias(self) -> None:
        """Verify `{source}` placeholders are resolved."""
        mgr = NativeProcessManager(Path("/my/project"))
        svc = _svc("api", source_path=Path("/pkg/src"))
        result = mgr._resolve_path("{source}/build", svc)
        assert result == Path("/pkg/src/build")

    def test_returns_plain_path_when_no_placeholders(self) -> None:
        """Verify plain path inputs are converted directly."""
        mgr = NativeProcessManager(Path("/my/project"))
        svc = _svc("api")
        result = mgr._resolve_path("./dist", svc)
        assert result == Path("./dist")


class TestProcessTracking:
    """Tests for process tracking helpers."""

    def test_get_running_services_empty(self) -> None:
        """Verify no processes yields an empty running-service list."""
        mgr = NativeProcessManager(Path("/tmp"))
        assert mgr.get_running_services() == []

    def test_get_process_returns_none_for_unknown(self) -> None:
        """Verify unknown process names return `None`."""
        mgr = NativeProcessManager(Path("/tmp"))
        assert mgr.get_process("nonexistent") is None

    def test_stop_unknown_service_returns_false(self) -> None:
        """Verify stopping unknown services returns `False`."""
        mgr = NativeProcessManager(Path("/tmp"))
        result = asyncio.run(mgr.stop_service("nonexistent"))
        assert result is False

    def test_get_running_services_filters_by_poll(self) -> None:
        """Verify running list excludes exited processes by polling state."""
        mgr = NativeProcessManager(Path("/tmp"))
        running = MagicMock()
        running.poll.return_value = None  # still running
        stopped = MagicMock()
        stopped.poll.return_value = 0  # exited

        mgr._processes["alive"] = NativeProcess(name="alive", process=running)
        mgr._processes["dead"] = NativeProcess(name="dead", process=stopped)

        assert mgr.get_running_services() == ["alive"]

    def test_get_process_returns_process(self) -> None:
        """Verify stored process objects are returned by name."""
        mgr = NativeProcessManager(Path("/tmp"))
        mock_proc = MagicMock()
        mock_proc.poll.return_value = None
        native = NativeProcess(name="api", process=mock_proc)
        mgr._processes["api"] = native

        assert mgr.get_process("api") is native
        assert mgr.get_process("other") is None


class TestNativeEnvSetup:
    """Tests for native subprocess environment setup."""

    def test_start_service_prepends_project_venv_bin_to_path(self, monkeypatch, tmp_path) -> None:
        mgr = NativeProcessManager(tmp_path)
        venv_bin = tmp_path / ".venv" / "bin"
        venv_bin.mkdir(parents=True)
        service = _svc("api", dev={"command": ["python", "-m", "http.server"]})

        captured_env: dict[str, str] = {}

        class _Proc:
            pid = 123

            def poll(self):
                return None

        def fake_popen(command, **kwargs):
            captured_env.update(kwargs["env"])
            return _Proc()

        monkeypatch.setattr(compose_native.subprocess, "Popen", fake_popen)
        monkeypatch.setattr(
            NativeProcessManager,
            "_wait_for_health",
            lambda self, url, timeout=30: asyncio.sleep(0, result=True),
        )

        asyncio.run(mgr.start_service(service))

        assert captured_env["PATH"].split(os.pathsep)[0] == str(venv_bin)
        assert captured_env["VIRTUAL_ENV"] == str(tmp_path / ".venv")


@pytest.mark.skipif(not hasattr(os, "openpty"), reason="needs a terminal")
def test_a_service_does_not_hold_the_terminal_that_started_it(tmp_path) -> None:
    """A terminal, or an ssh command, ends only when nothing has it open any more."""
    seen = tmp_path / "seen"
    script = (
        "import os, pathlib, time; "
        f"pathlib.Path({str(seen)!r}).write_text(str(os.isatty(0))); time.sleep(60)"
    )
    mgr = NativeProcessManager(tmp_path)
    terminal, side = os.openpty()
    kept = os.dup(0)
    try:
        os.dup2(side, 0)
        asyncio.run(mgr.start_service(_svc("api", dev={"command": [sys.executable, "-c", script]})))
        until = time.monotonic() + 10
        while not (seen.exists() and seen.read_text()) and time.monotonic() < until:
            time.sleep(0.05)
        asyncio.run(mgr.stop_service("api"))
    finally:
        os.dup2(kept, 0)
        for descriptor in (kept, terminal, side):
            os.close(descriptor)
    assert seen.read_text() == "False"


def test_start_service_discards_process_when_declared_health_check_fails(
    monkeypatch, tmp_path
) -> None:
    """A failed declared health check is a failed native start."""
    mgr = NativeProcessManager(tmp_path)
    service = _svc(
        "api",
        dev={"command": ["python", "-m", "http.server"], "health_check": "http://bad"},
    )

    class _Proc:
        pid = 123

        def poll(self):
            return None

        def send_signal(self, _signal):
            pass

        def wait(self, timeout):
            del timeout

    monkeypatch.setattr(compose_native.subprocess, "Popen", lambda *_args, **_kwargs: _Proc())
    monkeypatch.setattr(
        NativeProcessManager,
        "_wait_for_health",
        lambda self, url, timeout=30: asyncio.sleep(0, result=False),
    )

    result = asyncio.run(mgr.start_service(service))

    assert result is None
    assert mgr.get_process("api") is None


def test_start_service_cleans_process_when_registration_is_interrupted(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """An interrupt between spawning and registration reaps the new process."""
    manager = NativeProcessManager(tmp_path)
    service = _svc("api", dev={"command": ["python", "-m", "http.server"]})
    signals: list[int] = []

    class _Proc:
        pid = 123

        def poll(self):
            return None

        def send_signal(self, sig):
            signals.append(sig)

        def wait(self, timeout):
            del timeout

    def interrupted_registration(**_kwargs):
        raise SystemExit

    monkeypatch.setattr(compose_native.subprocess, "Popen", lambda *_args, **_kwargs: _Proc())
    monkeypatch.setattr(compose_native, "NativeProcess", interrupted_registration)

    with pytest.raises(SystemExit):
        asyncio.run(manager.start_service(service))

    assert signals == [signal.SIGTERM]
    assert manager.get_process("api") is None


@pytest.mark.skipif(not hasattr(os, "killpg"), reason="process groups require POSIX")
def test_failed_health_cleanup_terminates_native_process_group(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Failed health cleanup reaps the native leader and its child process."""
    pid_file = tmp_path / "child.pid"
    wrapper = (
        "import pathlib, subprocess, sys, time; "
        "child = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(60)']); "
        "pathlib.Path(sys.argv[1]).write_text(str(child.pid)); "
        "time.sleep(60)"
    )
    service = _svc(
        "api",
        dev={
            "command": [sys.executable, "-c", wrapper, str(pid_file)],
            "health_check": "http://unhealthy",
        },
    )
    manager = NativeProcessManager(tmp_path)

    async def fail_after_child_starts(_self, _url: str, _process, timeout: int = 30) -> bool:
        """Wait until the wrapper has published its child before failing health."""
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if pid_file.exists() and pid_file.read_text().strip():
                break
            await asyncio.sleep(0.01)
        return False

    monkeypatch.setattr(NativeProcessManager, "_wait_for_health", fail_after_child_starts)

    try:
        result = asyncio.run(manager.start_service(service))

        assert result is None
        assert manager.get_process("api") is None
        assert pid_file.exists()
        child_pid = int(pid_file.read_text())

        deadline = time.monotonic() + 5
        while time.monotonic() < deadline:
            if not _process_is_live(child_pid):
                break
            time.sleep(0.05)
        else:
            pytest.fail("failed health cleanup left the native child process running")
    finally:
        if pid_file.exists() and pid_file.read_text().strip():
            with suppress(ProcessLookupError):
                os.kill(int(pid_file.read_text()), signal.SIGKILL)


@pytest.mark.skipif(not hasattr(os, "killpg"), reason="process groups require POSIX")
def test_stop_service_escalates_after_leader_exits_but_child_ignores_sigterm(
    tmp_path: Path,
) -> None:
    """Shutdown escalates when a native descendant outlives its leader."""
    pid_file = tmp_path / "ignoring-child.pid"
    wrapper = (
        "import subprocess, sys, time; "
        "child = subprocess.Popen([sys.executable, '-c', "
        "'import os, pathlib, signal, sys, time; "
        "signal.signal(signal.SIGTERM, signal.SIG_IGN); "
        "pathlib.Path(sys.argv[1]).write_text(str(os.getpid())); time.sleep(60)', sys.argv[1]]); "
        "time.sleep(60)"
    )
    service = _svc(
        "api",
        dev={"command": [sys.executable, "-c", wrapper, str(pid_file)]},
    )
    manager = NativeProcessManager(tmp_path, log_dir=tmp_path / "logs")
    native_process = asyncio.run(manager.start_service(service))
    assert native_process is not None
    leader_pid = native_process.pid

    try:
        # write_text creates the file before writing, so wait for the PID itself.
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline:
            if pid_file.exists() and pid_file.read_text().strip():
                break
            time.sleep(0.01)
        child_pid = int(pid_file.read_text())

        assert asyncio.run(manager.stop_service("api", timeout=0.1)) is True
        assert manager.get_process("api") is None

        while time.monotonic() < deadline:
            if not _process_is_live(child_pid):
                break
            time.sleep(0.05)
        else:
            pytest.fail("native child ignoring SIGTERM survived group cleanup")
    finally:
        # Reap the leader so a failure here cannot leak
        # ResourceWarnings into a later test on the same worker.
        with suppress(ProcessLookupError):
            os.killpg(leader_pid, signal.SIGKILL)
        native_process.process.wait(timeout=5)


class TestDevEnvironment:
    """The dev environment reads project values, and the project's values win."""

    def test_dev_environment_expands_project_values_under_another_name(
        self, tmp_path: Path
    ) -> None:
        """A project secret reaches the process under the name the program reads."""
        mgr = NativeProcessManager(tmp_path)
        svc = _svc(
            "store",
            dev={
                "command": ["weed", "mini"],
                "environment": {"AWS_SECRET_ACCESS_KEY": "${STORE_SECRET_KEY}"},
            },
        )
        prepared = mgr._prepare_service_start(svc, {"STORE_SECRET_KEY": "generated"})
        assert prepared is not None
        _, env, _ = prepared
        assert env["AWS_SECRET_ACCESS_KEY"] == "generated"
        assert env["STORE_SECRET_KEY"] == "generated"

    def test_project_values_win_over_dev_environment(self, tmp_path: Path) -> None:
        """A value the project sets is not replaced by the manifest's dev value."""
        mgr = NativeProcessManager(tmp_path)
        svc = _svc("api", dev={"command": ["api"], "environment": {"PORT": "3000"}})
        prepared = mgr._prepare_service_start(svc, {"PORT": "4100"})
        assert prepared is not None
        assert prepared[1]["PORT"] == "4100"

    def test_each_process_has_its_own_name_in_logs_and_traces(self, tmp_path: Path) -> None:
        """Without one, every process of a project is "phlo"."""
        mgr = NativeProcessManager(tmp_path)
        svc = _svc("api", dev={"command": ["api"]})
        for project, name in (({}, "api"), ({"PHLO_SERVICE_NAME": "mine"}, "mine")):
            prepared = mgr._prepare_service_start(svc, project)
            assert prepared is not None
            assert prepared[1]["PHLO_SERVICE_NAME"] == name

    def test_unset_required_value_refuses_to_start(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """A dev variable with no value and no default stops the start (fail closed)."""
        monkeypatch.delenv("STORE_SECRET_KEY", raising=False)
        mgr = NativeProcessManager(tmp_path)
        svc = _svc(
            "store",
            dev={
                "command": ["weed", "mini"],
                "environment": {"AWS_SECRET_ACCESS_KEY": "${STORE_SECRET_KEY}"},
            },
        )
        assert asyncio.run(mgr.start_service(svc, {})) is None

    def test_empty_required_value_refuses_to_start(self, tmp_path: Path) -> None:
        """An empty secret must not start a store with no key at all."""
        mgr = NativeProcessManager(tmp_path)
        svc = _svc(
            "store",
            dev={
                "command": ["weed", "mini"],
                "environment": {"AWS_SECRET_ACCESS_KEY": "${STORE_SECRET_KEY:?set it}"},
            },
        )
        assert asyncio.run(mgr.start_service(svc, {"STORE_SECRET_KEY": ""})) is None

    def test_empty_value_uses_the_default(self, tmp_path: Path) -> None:
        """An empty value falls back to the default, as it does in Compose."""
        mgr = NativeProcessManager(tmp_path)
        assert mgr._expand_env_vars("${PORT:-8333}", {"PORT": ""}) == "8333"
        assert mgr._expand_env_vars("a${NOTE}b", {"NOTE": ""}) == "ab"

    @pytest.mark.parametrize(
        ("dev", "overrides"),
        [
            ({"command": ["store", "--port=${STORE_PORT}"]}, {}),
            ({"command": ["store"], "health_check": "http://127.0.0.1:${STORE_PORT}/"}, {}),
            ({"command": ["store"]}, {"URL": "http://${STORE_PORT}"}),
        ],
    )
    def test_unset_value_anywhere_in_dev_refuses_before_launch(
        self,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
        dev: dict,
        overrides: dict[str, str],
    ) -> None:
        """Command, health check and project values fail the same way, with nothing launched."""
        monkeypatch.delenv("STORE_PORT", raising=False)
        mgr = NativeProcessManager(tmp_path)
        launched: list[object] = []
        monkeypatch.setattr(mgr, "_launch_service_process", lambda *args: launched.append(args))
        assert asyncio.run(mgr.start_service(_svc("store", dev=dev), overrides)) is None
        assert launched == []


class TestWithoutContainers:
    """What a project whose every service is a process relies on."""

    def test_a_service_that_only_accepts_connections_is_waited_for(self, tmp_path: Path) -> None:
        """A tcp:// health check passes once something listens, not before."""
        port = free_port()
        script = (
            "import socket, sys, time; time.sleep(0.5); "
            "s = socket.create_server(('127.0.0.1', int(sys.argv[1]))); time.sleep(60)"
        )
        dev = {
            "command": [sys.executable, "-c", script, str(port)],
            "health_check": f"tcp://127.0.0.1:{port}",
        }

        async def run() -> bool:
            mgr = NativeProcessManager(tmp_path)
            started = await mgr.start_service(_svc("store", dev=dev))
            await mgr.stop_all()
            return started is not None

        assert asyncio.run(run())

    def test_waiting_ends_with_the_process(self, tmp_path: Path) -> None:
        """A service that dies at once fails at once, not when the wait runs out."""
        dev = {
            "command": [sys.executable, "-c", "raise SystemExit(1)"],
            "health_check": f"tcp://127.0.0.1:{free_port()}",
        }
        before = time.monotonic()
        assert asyncio.run(NativeProcessManager(tmp_path).start_service(_svc("s", dev=dev))) is None
        assert time.monotonic() - before < 10

    def test_one_that_is_too_slow_says_how_to_allow_longer(
        self, tmp_path: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        """A slow computer stopped phlo-api while it loaded, and nothing said why."""
        dev = {
            "command": [sys.executable, "-c", "import time; time.sleep(60)"],
            "health_check": f"tcp://127.0.0.1:{free_port()}",
        }
        mgr = NativeProcessManager(tmp_path, start_seconds=0.5)
        assert asyncio.run(mgr.start_service(_svc("store", dev=dev))) is None
        said = capsys.readouterr().err
        assert "did not answer within 0.5 s" in said
        assert "phlo services start --ready-timeout 600" in said

    def test_an_address_in_use_is_refused_before_launch(
        self, tmp_path: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        """Another program's answer must not pass for the service's own."""
        with socket.create_server(("127.0.0.1", 0)) as other:
            port = other.getsockname()[1]
            dev = {"command": [sys.executable], "health_check": f"tcp://127.0.0.1:{port}"}
            mgr = NativeProcessManager(tmp_path)
            assert asyncio.run(mgr.start_service(_svc("store", dev=dev))) is None
        assert f"{port} is in use by another program" in capsys.readouterr().err

    def test_a_program_that_is_not_installed_is_named(
        self, tmp_path: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        """Some services run a program that no Python package brings."""
        service = _svc("store", dev={"command": ["no-such-program"]})
        assert asyncio.run(NativeProcessManager(tmp_path).start_service(service)) is None
        assert "store runs the program no-such-program" in capsys.readouterr().err

    def test_a_project_without_an_environment_uses_the_one_phlo_runs_in(
        self, tmp_path: Path
    ) -> None:
        """A command such as ``python`` then finds the installed packages."""
        environment = NativeProcessManager(tmp_path).environment_of(
            _svc("api", dev={"command": ["python"]}), {}
        )
        assert environment["PATH"].split(os.pathsep)[0] == str(Path(sys.executable).parent)


def test_what_someone_stopped_is_kept_until_it_starts_again(tmp_path: Path) -> None:
    (tmp_path / ".phlo").mkdir()
    assert compose_native.stopped_processes(tmp_path) == []
    compose_native.note_stopped(tmp_path, ["web"])
    compose_native.note_stopped(tmp_path, ["api"])
    assert compose_native.stopped_processes(tmp_path) == ["api", "web"]
    compose_native.forget_stopped(tmp_path, ["web", "other"])
    assert compose_native.stopped_processes(tmp_path) == ["api"]
    compose_native.forget_stopped(tmp_path)
    assert compose_native.stopped_processes(tmp_path) == []
    assert not list((tmp_path / ".phlo").iterdir())
    (tmp_path / ".phlo" / compose_native.NATIVE_STOPPED_FILE).write_text("{half")
    assert compose_native.stopped_processes(tmp_path) == []
