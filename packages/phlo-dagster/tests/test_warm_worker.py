"""The warm materialize worker and the command that hands it each run."""

from __future__ import annotations

import json
import os
import signal
import socket
import subprocess
import sys
import textwrap
import threading
import time
from collections.abc import Iterator
from pathlib import Path

import pytest
from phlo_dagster import step_workers, warm_run, warm_worker

# ---------------------------------------------------------------------------
# What the worker compares before serving


def test_per_command_variables_are_left_out_of_the_load() -> None:
    environ = {
        "PATH": "/usr/bin",
        "PHLO_RUN_SESSION": "cli1",
        "PHLO_RUN_JOURNAL": "true",
        "PHLO_AUTO_REFRESH_CONTRACTS": "1",
        "PHLO_CONTRACT_REFRESH_SELECTION": "orders",
        "OBSERVE_DRAINS": "pretty",
        "PHLO_WARM_WORKER_IDLE_SECONDS": "5",
    }

    loaded = warm_worker.loading_environment(environ)

    # The load never refreshes contracts: each command does, before its run.
    assert loaded == {"PATH": "/usr/bin", "PHLO_AUTO_REFRESH_CONTRACTS": "0"}


def test_the_idle_time_is_read_before_loading_strips_it(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("PHLO_WARM_WORKER_IDLE_SECONDS", "42")

    assert warm_worker.configured_idle_seconds() == 42.0
    # Loading strips the worker's own variables, so main reads it first.
    assert "PHLO_WARM_WORKER_IDLE_SECONDS" not in warm_worker.loading_environment(os.environ)
    source = Path(warm_worker.__file__).read_text()
    main = source[source.index("def main()") :]
    assert main.index("configured_idle_seconds()") < main.index("os.environ.clear()")


def test_a_forced_executor_is_part_of_the_definitions_not_the_command() -> None:
    # The executor is chosen while the definitions load.
    assert not warm_worker.is_per_command("PHLO_FORCE_IN_PROCESS_EXECUTOR")
    assert not warm_worker.is_per_command("PHLO_FORCE_MULTIPROCESS_EXECUTOR")


def test_the_environment_fingerprint_ignores_only_per_command_variables() -> None:
    base = {"PATH": "/usr/bin", "PHLO_RUN_SESSION": "cli1"}
    fingerprint = warm_worker.environment_fingerprint(base)

    assert warm_worker.environment_fingerprint({**base, "PHLO_RUN_SESSION": "cli2"}) == fingerprint
    assert warm_worker.environment_fingerprint({**base, "OBSERVE_X": "1"}) == fingerprint
    assert warm_worker.environment_fingerprint({**base, "PHLO_ENV": "prod"}) != fingerprint
    assert warm_worker.environment_fingerprint({"PATH": "/bin"}) != fingerprint


def _project(tmp_path: Path) -> Path:
    root = tmp_path / "project"
    (root / "workflows").mkdir(parents=True)
    (root / "workflows" / "orders.py").write_text("x = 1\n")
    (root / "phlo.yaml").write_text("name: p\n")
    (root / ".phlo" / "runs").mkdir(parents=True)
    (root / ".phlo" / "dagster").mkdir()
    (root / ".phlo" / ".env").write_text("A=1\n")
    (root / "transforms" / "dbt" / "target").mkdir(parents=True)
    return root


def _touch(path: Path, text: str) -> None:
    path.write_text(text)
    # Make sure the modification time moves even on coarse clocks.
    later = time.time_ns() + 5_000_000_000
    os.utime(path, ns=(later, later))


def test_the_files_fingerprint_follows_the_project_sources(tmp_path: Path) -> None:
    root = _project(tmp_path)
    before = warm_worker.files_fingerprint(root, [], [])

    _touch(root / "workflows" / "orders.py", "x = 2\n")

    assert warm_worker.files_fingerprint(root, [], []) != before


def test_the_files_fingerprint_follows_project_configuration(tmp_path: Path) -> None:
    root = _project(tmp_path)
    before = warm_worker.files_fingerprint(root, [], [])

    _touch(root / ".phlo" / ".env", "A=2\n")

    assert warm_worker.files_fingerprint(root, [], []) != before


@pytest.mark.parametrize(
    "written",
    [
        ".phlo/runs/journal/run.jsonl",
        ".phlo/dagster/storage/run.err",
        "transforms/dbt/target/manifest.json",
        "workflows/__pycache__/orders.cpython-312.pyc",
    ],
)
def test_what_runs_write_never_makes_the_worker_stale(tmp_path: Path, written: str) -> None:
    root = _project(tmp_path)
    before = warm_worker.files_fingerprint(root, [], [])

    path = root / written
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("{}")

    assert warm_worker.files_fingerprint(root, [], []) == before


def test_the_files_fingerprint_follows_imported_modules_and_import_paths(tmp_path: Path) -> None:
    root = _project(tmp_path)
    module_file = tmp_path / "lib.py"
    module_file.write_text("x = 1\n")
    module = type(sys)("lib")
    module.__file__ = str(module_file)
    site = tmp_path / "site"
    site.mkdir()
    before = warm_worker.files_fingerprint(root, [module], [str(site)])

    _touch(module_file, "x = 22\n")
    after_module = warm_worker.files_fingerprint(root, [module], [str(site)])
    # Installing a package into an import path changes the directory's time.
    (site / "new_package").mkdir()
    later = time.time_ns() + 10_000_000_000
    os.utime(site, ns=(later, later))

    assert after_module != before
    assert warm_worker.files_fingerprint(root, [module], [str(site)]) != after_module


def test_the_changed_file_is_named(tmp_path: Path) -> None:
    root = _project(tmp_path)
    stamps = warm_worker._project_stamps(root)

    _touch(root / "workflows" / "orders.py", "x = 3\n")

    assert warm_worker.changed_file(root, stamps) == str(root / "workflows" / "orders.py")


@pytest.mark.parametrize(
    ("status", "code"),
    [(0, 0), (3 << 8, 3), (signal.SIGTERM, 128 + signal.SIGTERM)],
)
def test_exit_codes_follow_the_shell(status: int, code: int) -> None:
    assert warm_worker.exit_code_of(status) == code


# ---------------------------------------------------------------------------
# The request handler, without forking


@pytest.fixture
def worker(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[warm_worker._Worker]:
    root = _project(tmp_path)
    monkeypatch.setattr(warm_worker, "_log", lambda message: None)
    served = warm_worker._Worker(root, {"PATH": "/usr/bin"})
    served.listen(tmp_path / "worker.sock")
    yield served
    served.stop_listening()


def _ask(worker: warm_worker._Worker, env: dict[str, str]) -> dict[str, object]:
    client, server = socket.socketpair()
    body = json.dumps({"argv": [], "env": env, "cwd": "/"}).encode()
    socket.send_fds(client, [warm_worker.HEADER.pack(len(body))], [0, 1, 2])
    client.sendall(body)
    worker._handle(server)
    with client:
        return warm_worker.receive_message(client)


def test_a_changed_environment_is_answered_stale_and_stops_the_worker(
    worker: warm_worker._Worker, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(warm_worker, "_fork_child", pytest.fail)

    reply = _ask(worker, {"PATH": "/bin"})

    assert reply == {"status": "stale", "reason": "environment changed"}
    assert worker.listener is None
    assert not worker.path.exists()


def test_a_changed_project_file_is_answered_stale(
    worker: warm_worker._Worker, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(warm_worker, "_fork_child", pytest.fail)
    changed = worker.root / "workflows" / "orders.py"
    _touch(changed, "x = 4\n")

    reply = _ask(worker, {"PATH": "/usr/bin"})

    assert reply == {"status": "stale", "reason": f"{changed} changed"}


def test_a_running_thread_stops_the_worker_before_it_forks(
    worker: warm_worker._Worker, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(warm_worker, "_fork_child", pytest.fail)
    release = threading.Event()
    thread = threading.Thread(target=release.wait, name="sender", daemon=True)
    thread.start()
    try:
        reply = _ask(worker, {"PATH": "/usr/bin", "PHLO_RUN_SESSION": "cli9"})
    finally:
        release.set()
        thread.join()

    assert reply["status"] == "stale"
    assert "sender" in str(reply["reason"])
    assert worker.listener is None


def test_the_socket_belongs_to_the_worker_that_made_it(
    worker: warm_worker._Worker, tmp_path: Path
) -> None:
    # A newer worker replaced the socket: stopping must not remove its socket.
    replacement = tmp_path / "newer.sock"
    replacement.write_text("")
    replacement.replace(worker.path)

    worker.stop_listening()

    assert worker.path.exists()


# ---------------------------------------------------------------------------
# A real worker process, with a stand-in run


_SERVER = textwrap.dedent(
    """
    import os, sys
    from pathlib import Path
    from phlo_dagster import warm_worker

    def run_child(argv, environ, cwd, load_records=()):
        print("ran", " ".join(argv), environ.get("PHLO_RUN_SESSION"), cwd, flush=True)
        print("to stderr", file=sys.stderr, flush=True)
        if argv and argv[0] == "kill":
            os.kill(os.getpid(), 15)
        return int(argv[0]) if argv and argv[0].isdigit() else 0

    warm_worker.run_child = run_child
    worker = warm_worker._Worker(Path(sys.argv[1]), dict(os.environ))
    worker.load_output = (b"loaded out\\n", b"loaded err\\n")
    worker.listen(Path(sys.argv[2]) / warm_worker.SOCKET_NAME)
    worker.serve()
    """
)


@pytest.fixture
def served(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Path]:
    root = _project(tmp_path)
    state = tmp_path / "state"
    state.mkdir(mode=0o700)
    monkeypatch.setattr(warm_worker, "STATE_DIRECTORY", state)
    env = _stable_environment()
    process = subprocess.Popen(
        [sys.executable, "-c", _SERVER, str(root), str(state)], env=env, cwd=root
    )
    socket_path = state / warm_worker.SOCKET_NAME
    deadline = time.monotonic() + 30
    while not socket_path.exists():
        assert process.poll() is None, "the worker exited before serving"
        assert time.monotonic() < deadline, "the worker never listened"
        time.sleep(0.05)
    yield state
    process.terminate()
    process.wait(timeout=10)


def _stable_environment() -> dict[str, str]:
    # pytest changes PYTEST_CURRENT_TEST between a fixture and its test.
    return {name: value for name, value in os.environ.items() if name != "PYTEST_CURRENT_TEST"}


def _run_warm(argv: list[str], **extra: str) -> tuple[int | None, str, str]:
    """Run warm_run.run_warm in a child so the worker writes to pipes we read."""
    code = (
        "import sys; from phlo_dagster import warm_run, warm_worker; from pathlib import Path;"
        f"warm_worker.STATE_DIRECTORY = Path({str(warm_worker.STATE_DIRECTORY)!r});"
        f"result = warm_run.run_warm({argv!r});"
        "print('result', result, file=sys.stderr); sys.exit(0)"
    )
    env = {**_stable_environment(), **extra}
    done = subprocess.run(
        [sys.executable, "-c", code], env=env, capture_output=True, text=True, timeout=60
    )
    result_line = [line for line in done.stderr.splitlines() if line.startswith("result ")][-1]
    value = result_line.split(" ", 1)[1]
    return (None if value == "None" else int(value)), done.stdout, done.stderr


def test_the_worker_runs_the_command_with_the_callers_streams_and_exit_code(
    served: Path,
) -> None:
    result, out, err = _run_warm(["3", "--select", "orders"], PHLO_RUN_SESSION="cli42")

    assert result == 3
    # What loading printed comes first, as a fresh process would print it.
    assert out.splitlines()[0] == "loaded out"
    assert "ran 3 --select orders cli42" in out
    assert err.splitlines()[0] == "loaded err"
    assert "to stderr" in err


def test_a_run_killed_by_a_signal_exits_like_the_shell(served: Path) -> None:
    result, _, _ = _run_warm(["kill"])

    assert result == 128 + signal.SIGTERM


def test_the_worker_serves_one_command_after_another(served: Path) -> None:
    assert _run_warm(["0"])[0] == 0
    assert _run_warm(["5"])[0] == 5


def test_a_stale_worker_hands_the_command_back(served: Path) -> None:
    result, out, _ = _run_warm(["0"], PHLO_ENV="other")

    assert result is None
    assert "ran" not in out
    deadline = time.monotonic() + 10
    while (served / warm_worker.SOCKET_NAME).exists() and time.monotonic() < deadline:
        time.sleep(0.05)
    assert not (served / warm_worker.SOCKET_NAME).exists()


# ---------------------------------------------------------------------------
# The command phlo materialize runs


def test_a_directory_others_can_reach_is_never_used(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    state = tmp_path / "state"
    state.mkdir(mode=0o700)
    monkeypatch.setattr(warm_worker, "STATE_DIRECTORY", state)
    assert warm_worker.private_state_directory()

    state.chmod(0o777)
    connect = pytest.fail
    monkeypatch.setattr(warm_run.socket, "socket", connect)
    monkeypatch.setattr(warm_run.subprocess, "Popen", pytest.fail)

    assert not warm_worker.private_state_directory()
    assert warm_run.run_warm(["--"]) is None
    warm_run.start_worker()


def test_without_a_worker_the_command_is_not_run_warm(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(warm_worker, "STATE_DIRECTORY", tmp_path)

    assert warm_run.run_warm(["--", "-m", "defs"]) is None


def test_a_fresh_run_then_starts_a_worker_for_the_next_command(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(warm_worker, "STATE_DIRECTORY", tmp_path)
    order: list[str] = []
    monkeypatch.setattr(warm_run, "run_fresh", lambda argv: order.append("fresh") or 4)
    monkeypatch.setattr(warm_run, "start_worker", lambda: order.append("worker"))

    assert warm_run.main(["--"]) == 4
    assert order == ["fresh", "worker"]


def test_a_worker_that_refused_is_not_restarted_at_once(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(warm_worker, "STATE_DIRECTORY", tmp_path)
    (tmp_path / warm_worker.REFUSED_NAME).write_text("threads\n")
    monkeypatch.setattr(warm_run.subprocess, "Popen", pytest.fail)

    warm_run.start_worker()


def test_a_worker_starts_in_its_own_session_with_a_log(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(warm_worker, "STATE_DIRECTORY", tmp_path / "state")
    started: list[tuple[list[str], dict[str, object]]] = []
    monkeypatch.setattr(
        warm_run.subprocess, "Popen", lambda args, **kwargs: started.append((args, kwargs))
    )

    warm_run.start_worker()

    [(args, kwargs)] = started
    assert args[1:] == ["-m", "phlo_dagster.warm_worker"]
    assert kwargs["start_new_session"] is True
    assert (tmp_path / "state" / warm_worker.LOG_NAME).exists()


def test_a_fresh_run_returns_the_shells_exit_code() -> None:
    assert warm_run.run_fresh.__module__ == "phlo_dagster.warm_run"
    process = subprocess.run(
        [
            sys.executable,
            "-c",
            "import sys; from phlo_dagster import warm_run;"
            "warm_run.FRESH_COMMAND = ('-c', 'import os; os.kill(os.getpid(), 15)');"
            "sys.exit(warm_run.run_fresh([]))",
        ],
        timeout=60,
    )

    assert process.returncode == 128 + signal.SIGTERM


# ---------------------------------------------------------------------------
# Load-time logging, routed again for each run


def test_records_logged_while_loading_reach_the_routers_again(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import logging

    from phlo.logging import LogRouterHandler

    routed: list[logging.LogRecord] = []

    class _Router(LogRouterHandler):
        def emit(self, record: logging.LogRecord) -> None:
            routed.append(record)

    capture = warm_worker._RecordCapture()
    record = logging.LogRecord(
        "phlo.test.load", logging.WARNING, __file__, 1, "capability missing", None, None
    )
    with capture.attached():
        # As the root logger would hand it over, without the test's real handlers.
        assert capture._handler in logging.getLogger().handlers
        capture._handler.handle(record)
    root = logging.getLogger()
    router = _Router(service_name="test", level=logging.WARNING)
    root.addHandler(router)
    try:
        warm_worker._route_load_records(capture.records)
    finally:
        root.removeHandler(router)

    assert [record.getMessage() for record in routed] == ["capability missing"]
    assert capture._handler not in root.handlers


# ---------------------------------------------------------------------------
# Step workers in a warm run


def test_step_workers_preload_the_definitions_only_when_told_they_fork_safely(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(step_workers, "_definitions_fork_safely", False)
    before = step_workers._with_warm_workers({}, resumes_collection=True)
    step_workers.preload_definitions_in_workers()
    after = step_workers._with_warm_workers({}, resumes_collection=True)
    other_job = step_workers._with_warm_workers({}, resumes_collection=False)

    preload = after["start_method"]["forkserver"]["preload_modules"]
    assert (
        step_workers.DEFINITIONS_PRELOAD_MODULE
        not in (before["start_method"]["forkserver"]["preload_modules"])
    )
    # Last, after the libraries, so loading them is not repeated.
    assert preload[-1] == step_workers.DEFINITIONS_PRELOAD_MODULE
    assert (
        step_workers.DEFINITIONS_PRELOAD_MODULE
        not in (other_job["start_method"]["forkserver"]["preload_modules"])
    )
