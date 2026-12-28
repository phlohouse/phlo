"""What the notebook kernel host allows, refuses and cleans up, with processes that only pretend.

``test_v1_notebooks_api`` runs real kernels; the host's own rules need none.
"""

from __future__ import annotations

import asyncio
import json
import os
import shutil
import signal
import sys
import threading
import time
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import httpx
import pytest

from phlo_api import notebook_gateway as gateway
from phlo_api.notebook_gateway import HostError, KernelHost

ID = "a" * 16
TOKEN = "t" * 40


class _Process:
    """A kernel's process that runs until something reaps it."""

    pid = 4_000_000  # Above the largest process id that Linux gives out.

    def __init__(self) -> None:
        self.returncode: int | None = None

    def poll(self) -> int | None:
        return self.returncode


class _Launcher(gateway.Launcher):
    """Keeps every process that it was asked for, and which kernels it reaped."""

    def __init__(self, root: Path) -> None:
        super().__init__(root)
        self.uids = list(range(1, 100))
        self.spawned: list[tuple[str, str, _Process]] = []
        self.reaped: list[str] = []
        self.installs: list[tuple[list[str], dict[str, str]]] = []
        self.fail_install: str | None = None
        self.fail_spawn: Exception | None = None
        self.gate = threading.Event()
        self.gate.set()
        self.envs_folder().mkdir(parents=True)

    def allocate(self, kernels: Any) -> int:
        return next(uid for uid in self.uids if uid not in {kernel.uid for kernel in kernels})

    def make_folder(self, kernel: gateway.Kernel) -> Path:
        folder = self.kernel_folder(kernel)
        folder.mkdir(parents=True, exist_ok=True)
        return folder

    def spawn(self, kernel: gateway.Kernel, python: str, connection: Path) -> Any:
        if self.fail_spawn:
            raise self.fail_spawn
        assert connection.exists()
        process = _Process()
        self.spawned.append((kernel.id, python, process))
        return process

    def run_installer(self, command: list[str], env: dict[str, str], log: Path) -> int:
        assert self.gate.wait(10)
        self.installs.append((command, env))
        step = "venv" if command[1] == "venv" else "install"
        if step == self.fail_install:
            log.write_text("\n".join(f"line {number}" for number in range(20)))
            return 1
        if step == "venv":
            folder = Path(command[-1])
            version = f"python{sys.version_info.major}.{sys.version_info.minor}"
            (folder / "lib" / version / "site-packages").mkdir(parents=True)
        return 0

    def reap(self, kernel: gateway.Kernel) -> None:
        self.reaped.append(kernel.id)
        for name, _python, process in self.spawned:
            if name == kernel.id:
                process.returncode = -9
        shutil.rmtree(self.kernel_folder(kernel), ignore_errors=True)

    def running(self) -> list[str]:
        return [name for name, _python, process in self.spawned if process.poll() is None]


@pytest.fixture
def launcher(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> _Launcher:
    pytest.importorskip("jupyter_client")

    async def ready_at_once(self: KernelHost, kernel: gateway.Kernel) -> None: ...

    monkeypatch.setattr(KernelHost, "_wait_ready", ready_at_once)
    monkeypatch.setattr(gateway.shutil, "which", lambda name: f"/bin/{name}")
    return _Launcher(tmp_path)


async def _settled(host: KernelHost) -> None:
    await asyncio.gather(*list(host._tasks))


async def _started(host: KernelHost, kernel_id: str = ID, packages: Any = ()) -> gateway.Kernel:
    kernel = await host.start(kernel_id, list(packages))
    await _settled(host)
    return kernel


def _refused(call: Any) -> HostError:
    with pytest.raises(HostError) as refused:
        asyncio.run(call)
    return refused.value


# -- starting and stopping ------------------------------------------------------------


@pytest.mark.parametrize("kernel_id", ["", "a" * 15, "a" * 33, "A" * 16, "../" + "a" * 16, None])
def test_a_kernel_id_is_16_to_32_hex_characters(launcher, kernel_id) -> None:
    host = KernelHost(launcher)

    refused = _refused(host.start(kernel_id, []))

    assert (refused.status, refused.code) == (422, "kernel_invalid")
    assert host.kernels == {}


@pytest.mark.parametrize("kernel_id", ["a" * 16, "f0" * 16])
def test_a_started_kernel_is_ready_with_the_hosts_own_python(launcher, kernel_id) -> None:
    host = KernelHost(launcher)

    kernel = asyncio.run(_started(host, kernel_id))

    assert launcher.spawned[0][:2] == (kernel_id, sys.executable)
    assert kernel.view() == {
        "id": kernel_id,
        "state": "ready",
        "message": None,
        "packages": [],
        "site": None,
    }
    assert kernel.connection is not None
    assert kernel.connection["ip"] == "127.0.0.1"
    # An empty key would let any process that reaches its ports run code in it.
    assert len(kernel.connection["key"]) == 64


def test_the_same_kernel_does_not_start_twice(launcher) -> None:
    host = KernelHost(launcher)

    async def twice() -> None:
        await _started(host)
        await host.start(ID, [])

    refused = _refused(twice())
    assert (refused.status, refused.code) == (409, "kernel_exists")
    assert len(launcher.spawned) == 1


def test_a_ninth_kernel_waits_for_another_to_stop(launcher) -> None:
    host = KernelHost(launcher)
    names = [f"{number:016x}" for number in range(gateway.MAX_KERNELS)]

    async def scenario() -> None:
        for name in names:
            await _started(host, name)
        with pytest.raises(HostError) as refused:
            await host.start(ID, [])
        assert (refused.value.status, refused.value.code) == (409, "kernel_limit")
        await host.stop(host.get(names[0]))
        await _started(host)

    asyncio.run(scenario())
    assert set(host.kernels) == {*names[1:], ID}
    assert len({kernel.uid for kernel in host.kernels.values()}) == gateway.MAX_KERNELS


@pytest.mark.parametrize(
    ("error", "message"),
    [(OSError("no memory"), "no memory"), (OSError(), "The kernel did not start.")],
)
def test_a_kernel_that_cannot_start_says_why_and_leaves_nothing(launcher, error, message) -> None:
    launcher.fail_spawn = error
    host = KernelHost(launcher)

    kernel = asyncio.run(_started(host))

    assert (kernel.view()["state"], kernel.view()["message"]) == ("failed", message)
    assert launcher.reaped == [ID]
    assert not launcher.kernel_folder(kernel).exists()


def test_a_kernel_whose_process_ended_has_failed(launcher) -> None:
    host = KernelHost(launcher)
    kernel = asyncio.run(_started(host))

    launcher.spawned[0][2].returncode = 1

    assert kernel.view()["state"] == "failed"
    assert kernel.view()["message"] == "The kernel stopped."


def test_a_kernel_stopped_while_its_packages_install_never_starts(launcher) -> None:
    """Its user is free again by then, so the process would run beside another's kernel."""
    host = KernelHost(launcher)
    launcher.gate.clear()

    async def scenario() -> None:
        kernel = await host.start(ID, ["polars"])
        assert kernel.view()["state"] == "installing"
        await asyncio.sleep(0)
        await host.stop(kernel)
        assert host.kernels == {}
        launcher.gate.set()
        await _settled(host)

    asyncio.run(scenario())
    assert launcher.spawned == []


def test_a_kernel_stopped_while_its_process_starts_is_stopped_after_it(
    launcher, monkeypatch
) -> None:
    host = KernelHost(launcher)
    begun, go_on = threading.Event(), threading.Event()
    spawn = launcher.spawn

    def slow(*args: Any) -> Any:
        begun.set()
        assert go_on.wait(10)
        return spawn(*args)

    monkeypatch.setattr(launcher, "spawn", slow)

    async def scenario() -> None:
        kernel = await host.start(ID, [])
        await asyncio.to_thread(begun.wait, 10)
        stopping = asyncio.ensure_future(host.stop(kernel))
        await asyncio.sleep(0)
        assert host.kernels == {ID: kernel}  # Its user stays taken for now.
        go_on.set()
        await stopping
        await _settled(host)

    asyncio.run(scenario())
    assert len(launcher.spawned) == 1
    assert launcher.running() == []
    assert host.kernels == {}


def test_a_late_failure_of_a_stopped_kernel_leaves_the_next_one_alone(
    launcher, monkeypatch
) -> None:
    host = KernelHost(launcher)

    async def scenario() -> None:
        stopped = asyncio.Event()

        async def dies(self: KernelHost, kernel: gateway.Kernel) -> None:
            await stopped.wait()
            raise RuntimeError("Kernel died before replying to kernel_info")

        monkeypatch.setattr(KernelHost, "_wait_ready", dies)
        kernel = await host.start(ID, [])
        while kernel.process is None:
            await asyncio.sleep(0)
        await host.stop(kernel)
        stopped.set()
        await _settled(host)
        await host.stop(kernel)  # Stopping it again does nothing either.

    asyncio.run(scenario())
    assert launcher.reaped == [ID]


def test_a_restart_is_a_new_process_and_a_stopped_kernel_has_none(launcher) -> None:
    host = KernelHost(launcher)

    async def scenario() -> None:
        kernel = await _started(host)
        key = kernel.connection["key"]
        assert await host.restart(kernel) is kernel
        assert kernel.view()["state"] == "ready"
        assert kernel.connection["key"] != key
        assert launcher.reaped == [ID]
        await host.stop(kernel)
        with pytest.raises(HostError) as refused:
            await host.restart(kernel)
        assert refused.value.status == 404

    asyncio.run(scenario())
    assert len(launcher.spawned) == 2
    assert launcher.running() == []


@pytest.mark.parametrize("fails", [True, False])
def test_a_start_that_a_restart_overtook_leaves_the_new_process_alone(
    launcher, monkeypatch, fails: bool
) -> None:
    host = KernelHost(launcher)

    async def scenario() -> None:
        ends = [asyncio.Event(), asyncio.Event()]
        waiting = iter(ends)

        async def wait(self: KernelHost, kernel: gateway.Kernel) -> None:
            mine = next(waiting)
            await mine.wait()
            if fails and mine is ends[0]:
                raise RuntimeError("Kernel died before replying to kernel_info")

        monkeypatch.setattr(KernelHost, "_wait_ready", wait)
        kernel = await host.start(ID, [])
        while kernel.process is None:
            await asyncio.sleep(0)
        restarting = asyncio.ensure_future(host.restart(kernel))
        while len(launcher.spawned) < 2:
            await asyncio.sleep(0)
        ends[0].set()
        await _settled(host)
        assert (kernel.view()["state"], kernel.message) == ("starting", None)
        ends[1].set()
        await restarting
        assert kernel.view()["state"] == "ready"

    asyncio.run(scenario())
    assert launcher.reaped == [ID]
    assert launcher.running() == [ID]


def test_two_restarts_at_once_leave_one_process(launcher) -> None:
    host = KernelHost(launcher)

    async def scenario() -> None:
        kernel = await _started(host)
        await asyncio.gather(host.restart(kernel), host.restart(kernel))
        assert kernel.view()["state"] == "ready"
        assert kernel.process is launcher.spawned[-1][2]

    asyncio.run(scenario())
    assert launcher.running() == [ID]


def test_only_kernels_left_idle_are_stopped(launcher, monkeypatch) -> None:
    now = [1_000_000.0]
    monkeypatch.setattr(gateway, "time", SimpleNamespace(**vars(time) | {"time": lambda: now[0]}))
    host = KernelHost(launcher)
    names = ["1" * 16, "2" * 16, "3" * 16]

    async def scenario() -> None:
        for name in names:
            (await _started(host, name)).last_used = now[0]
        now[0] += gateway.IDLE_SECONDS
        await host.reap_idle()
        assert list(host.kernels) == names
        host.get(names[1])  # Any request about a kernel counts as use.
        now[0] += 1
        await host.reap_idle()

    asyncio.run(scenario())
    assert list(host.kernels) == [names[1]]
    assert launcher.reaped == [names[0], names[2]]


def test_the_host_takes_every_kernel_down_with_it(launcher) -> None:
    host = KernelHost(launcher)

    async def scenario() -> None:
        for name in ("1" * 16, "2" * 16):
            await _started(host, name)
        await host.stop_all()

    asyncio.run(scenario())
    assert host.kernels == {}
    assert launcher.running() == []


def test_there_is_no_client_for_a_kernel_without_a_connection(launcher) -> None:
    host = KernelHost(launcher)
    with pytest.raises(HostError) as refused:
        host.client(gateway.Kernel(id=ID, uid=1, packages=[]))
    assert (refused.value.status, refused.value.code) == (409, "kernel_starting")


def test_an_interrupt_goes_to_a_running_process_only(launcher, monkeypatch) -> None:
    sent: list[tuple[int, int]] = []
    monkeypatch.setattr(gateway.os, "kill", lambda *signal_to: sent.append(signal_to))
    host = KernelHost(launcher)
    kernel = asyncio.run(_started(host))

    host.interrupt(kernel)
    assert sent == [(_Process.pid, signal.SIGINT)]
    launcher.spawned[0][2].returncode = 0
    host.interrupt(kernel)
    host.interrupt(gateway.Kernel(id=ID, uid=1, packages=[]))
    assert len(sent) == 1


# -- packages ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "packages",
    [
        "polars",
        None,
        [f"package{number}" for number in range(gateway.MAX_PACKAGES + 1)],
        [""],
        [3],
        ["a" * 201],
        ["--index-url=http://evil.test"],
        ["./local"],
        ["polars @ http://evil.test/polars.whl"],
        ["polars; python_version > '3'"],
        ["polars\nrequests"],
    ],
)
def test_only_plain_requirements_are_accepted(launcher, packages) -> None:
    refused = _refused(KernelHost(launcher).start(ID, packages))
    assert (refused.status, refused.code) == (422, "packages_invalid")


def test_requirements_are_sorted_and_named_once() -> None:
    packages = ["Zarr", " polars >= 1.0, < 2 ", "polars>=1.0,<2", "dask[array]~=2024.1", "a" * 200]
    assert gateway.normalize_packages(packages) == [
        "a" * 200,
        "dask[array]~=2024.1",
        "polars>=1.0,<2",
        "Zarr",
    ]
    assert len(gateway.normalize_packages([f"p{number}" for number in range(50)])) == 50


def test_packages_install_as_wheels_into_an_environment_that_is_kept(launcher, monkeypatch) -> None:
    monkeypatch.setenv("HTTPS_PROXY", "http://proxy.test")
    monkeypatch.setenv("PHLO_SECRET", "do not pass on")
    host = KernelHost(launcher, package_index="https://index.test/simple")

    async def scenario() -> tuple[gateway.Kernel, gateway.Kernel]:
        first = await _started(host, "1" * 16, ["polars", "dask"])
        # The same packages in another order are the same environment.
        second = await host.start("2" * 16, ["dask", "polars"])
        assert second.state == "starting"
        await _settled(host)
        return first, second

    first, second = asyncio.run(scenario())

    (venv, env), (install, _env) = launcher.installs
    folder = Path(venv[-1])
    python = str(folder / "bin" / "python")
    assert venv[:-1] == ["/bin/uv", "venv", "--python", sys.executable]
    assert install == [
        "/bin/uv",
        "pip",
        "install",
        "--python",
        python,
        "--only-binary",
        ":all:",
        "--index-url",
        "https://index.test/simple",
        "dask",
        "polars",
    ]
    assert env["HTTPS_PROXY"] == "http://proxy.test"
    assert "PHLO_SECRET" not in env
    assert env["HOME"] == str(launcher.root / "installer")
    assert [spawned[1] for spawned in launcher.spawned] == [python, python]
    assert first.site == second.site
    assert Path(first.site).is_relative_to(folder)
    # The host's own packages stay importable, behind the notebook's.
    assert (Path(first.site) / "_phlo_base.pth").read_text().strip()


def test_another_index_or_package_is_another_environment(launcher) -> None:
    keys = {
        KernelHost(launcher, package_index=index)._env_key(packages)
        for index in (None, "https://index.test")
        for packages in (["polars"], ["polars==1"])
    }
    assert len(keys) == 4


@pytest.mark.parametrize(
    ("step", "headline"),
    [
        ("venv", "Creating the package environment failed."),
        ("install", "Installing packages failed."),
    ],
)
def test_a_failed_install_shows_the_end_of_its_log_and_is_tried_again(
    launcher, step, headline
) -> None:
    host = KernelHost(launcher)
    launcher.fail_install = step

    async def scenario() -> None:
        kernel = await _started(host, "1" * 16, ["polars"])
        lines = kernel.view()["message"].splitlines()
        assert kernel.state == "failed"
        assert lines == [headline, *(f"line {number}" for number in range(8, 20))]
        assert launcher.spawned == []
        launcher.fail_install = None
        again = await _started(host, "2" * 16, ["polars"])
        assert again.view()["state"] == "ready"

    asyncio.run(scenario())


def test_without_uv_packages_cannot_be_installed(launcher, monkeypatch) -> None:
    monkeypatch.setattr(gateway.shutil, "which", lambda _name: None)
    kernel = asyncio.run(_started(KernelHost(launcher), packages=["polars"]))
    assert (kernel.state, kernel.message) == (
        "failed",
        "Installing packages needs uv in the kernel host image.",
    )


def test_a_log_that_is_not_there_leaves_the_headline(tmp_path) -> None:
    assert gateway._tail(tmp_path / "none.log", "It failed.") == "It failed."


# -- one user for each kernel -------------------------------------------------------------


def test_a_kernel_user_is_free_when_no_kernel_and_no_process_has_it(tmp_path, monkeypatch) -> None:
    first, last = gateway.KERNEL_UID_FIRST, gateway.KERNEL_UID_LAST
    busy = {first + 1}
    monkeypatch.setattr(gateway, "_user_processes", lambda uid: [1] if uid in busy else [])
    launcher = gateway.IsolatedLauncher(tmp_path)

    def allocate(taken: Any) -> int:
        return launcher.allocate([gateway.Kernel(id=ID, uid=uid, packages=[]) for uid in taken])

    assert allocate([]) == first
    assert allocate([first]) == first + 2
    assert allocate(range(first, last)) == last
    with pytest.raises(HostError) as refused:
        allocate(range(first, last + 1))
    assert (refused.value.status, refused.value.code) == (409, "kernel_limit")


def test_the_isolated_host_refuses_to_run_without_root(tmp_path, monkeypatch) -> None:
    monkeypatch.setattr(gateway.os, "geteuid", lambda: 1000)
    with pytest.raises(SystemExit, match="must start as root"):
        gateway.IsolatedLauncher(tmp_path).prepare()
    assert list(tmp_path.iterdir()) == []


def test_processes_are_found_by_their_user() -> None:
    assert os.getpid() in gateway._user_processes(os.getuid())
    assert gateway._user_processes(gateway.KERNEL_UID_LAST) == []


def test_a_users_processes_are_killed_until_none_is_left(monkeypatch) -> None:
    left = [[11, 12], [12], []]
    killed: list[tuple[int, int]] = []

    def kill(pid: int, signum: int) -> None:
        killed.append((pid, signum))
        if pid == 11:
            raise ProcessLookupError

    monkeypatch.setattr(gateway, "_user_processes", lambda _uid: left.pop(0))
    monkeypatch.setattr(gateway.os, "kill", kill)
    monkeypatch.setattr(gateway, "time", SimpleNamespace(sleep=lambda _seconds: None))

    gateway._kill_user(20001)

    assert killed == [(pid, signal.SIGKILL) for pid in (11, 12, 12)]
    assert left == []


def test_a_kernel_gets_only_a_few_harmless_settings(tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("PATH", "/bin")
    monkeypatch.setenv("TZ", "Europe/London")
    monkeypatch.setenv("PHLO_NOTEBOOK_GATEWAY_TOKEN", TOKEN)

    env = gateway._kernel_environment(tmp_path)

    assert env["PATH"] == "/bin"
    assert env["TZ"] == "Europe/London"
    assert env["HOME"] == env["TMPDIR"] == str(tmp_path / "work")
    assert TOKEN not in env.values()


# -- settings ---------------------------------------------------------------------------


def test_the_token_must_be_long_enough(tmp_path) -> None:
    path = tmp_path / "token"
    path.write_text("x" * 32 + "\n")
    assert gateway.read_token(path) == "x" * 32
    path.write_text("x" * 31 + "\n")
    with pytest.raises(SystemExit, match="at least 32 characters"):
        gateway.read_token(path)


def test_the_package_index_is_a_web_address_or_left_out() -> None:
    assert gateway.package_index(None) is None
    assert gateway.package_index("") is None
    for index in ("https://index.test", "http://index.test"):
        assert gateway.package_index(index) == index
    with pytest.raises(SystemExit, match="must be an http"):
        gateway.package_index("file:///wheels")


# -- HTTP -------------------------------------------------------------------------------


def _ask(host: KernelHost, *requests: tuple, token: str | None = TOKEN) -> list[httpx.Response]:
    """Send each (method, path, options) to the host's own HTTP server, in order."""
    netutil = pytest.importorskip("tornado.netutil")
    httpserver = pytest.importorskip("tornado.httpserver")

    async def scenario() -> list[httpx.Response]:
        [socket] = netutil.bind_sockets(0, "127.0.0.1")
        server = httpserver.HTTPServer(gateway.make_app(host, TOKEN))
        server.add_sockets([socket])
        headers = {"Authorization": f"Bearer {token}"} if token else {}
        base = f"http://127.0.0.1:{socket.getsockname()[1]}"
        answers = []
        try:
            async with httpx.AsyncClient(base_url=base, headers=headers, trust_env=False) as client:
                for method, path, *options in requests:
                    answers.append(
                        await client.request(method, path, **(options[0] if options else {}))
                    )
                    await _settled(host)
        finally:
            server.stop()
            await host.stop_all()
        return answers

    return asyncio.run(scenario())


@pytest.mark.parametrize("token", [None, "", "wrong", TOKEN[:-1], TOKEN + "t"])
def test_only_the_health_check_answers_without_the_token(launcher, token) -> None:
    host = KernelHost(launcher)
    health, *others = _ask(
        host,
        ("GET", "/health"),
        ("GET", "/kernels"),
        ("POST", "/kernels", {"json": {"id": ID}}),
        ("GET", f"/kernels/{ID}"),
        ("DELETE", f"/kernels/{ID}"),
        ("POST", f"/kernels/{ID}/interrupt"),
        ("POST", f"/kernels/{ID}/restart"),
        ("GET", f"/kernels/{ID}/channels"),
        token=token,
    )
    assert (health.status_code, health.json()) == (200, {"status": "ok"})
    assert {(answer.status_code, answer.json()["error"]) for answer in others} == {
        (401, "unauthorized")
    }
    assert launcher.spawned == []


def test_another_scheme_than_bearer_is_no_token(launcher) -> None:
    basic = {"headers": {"Authorization": f"Basic {TOKEN}"}}
    lower = {"headers": {"Authorization": f"bearer {TOKEN}"}}
    answers = _ask(KernelHost(launcher), ("GET", "/kernels", basic), ("GET", "/kernels", lower))
    assert [answer.status_code for answer in answers] == [401, 200]


def test_a_kernel_from_start_to_stop_over_http(launcher) -> None:
    one = f"/kernels/{ID}"
    started, listed, read, interrupted, restarted, stopped, gone, again = _ask(
        KernelHost(launcher),
        ("POST", "/kernels", {"json": {"id": ID}}),
        ("GET", "/kernels"),
        ("GET", one),
        ("POST", f"{one}/interrupt"),
        ("POST", f"{one}/restart"),
        ("DELETE", one),
        ("GET", one),
        ("DELETE", one),
    )
    assert (started.status_code, started.json()["id"]) == (201, ID)
    assert [kernel["state"] for kernel in listed.json()["kernels"]] == ["ready"]
    for answer in (read, interrupted, restarted):
        assert (answer.status_code, answer.json()["state"]) == (200, "ready")
    assert len(launcher.spawned) == 2
    assert (stopped.status_code, again.status_code) == (204, 204)
    assert (gone.status_code, gone.json()["error"]) == (404, "kernel_not_found")


@pytest.mark.parametrize(
    ("body", "status", "error"),
    [
        (b"{", 400, "bad_request"),
        (b"[]", 400, "bad_request"),
        (b"", 422, "kernel_invalid"),
        (b"{}", 422, "kernel_invalid"),
        (json.dumps({"id": ID, "packages": ["-e ."]}).encode(), 422, "packages_invalid"),
    ],
)
def test_a_bad_request_to_start_a_kernel_says_what_is_wrong(launcher, body, status, error) -> None:
    [answer] = _ask(KernelHost(launcher), ("POST", "/kernels", {"content": body}))
    assert (answer.status_code, answer.json()["error"]) == (status, error)
    assert answer.json()["message"]
    assert launcher.spawned == []


def test_a_request_about_a_kernel_that_is_not_there_is_not_found(launcher) -> None:
    answers = _ask(
        KernelHost(launcher),
        ("GET", f"/kernels/{ID}"),
        ("POST", f"/kernels/{ID}/interrupt"),
        ("POST", f"/kernels/{ID}/restart"),
    )
    assert {(answer.status_code, answer.json()["error"]) for answer in answers} == {
        (404, "kernel_not_found")
    }


def test_an_unexpected_failure_tells_no_details(launcher, monkeypatch) -> None:
    def broken(_kernels: Any) -> int:
        raise RuntimeError("/root/secret")

    monkeypatch.setattr(launcher, "allocate", broken)
    [answer] = _ask(KernelHost(launcher), ("POST", "/kernels", {"json": {"id": ID}}))
    assert answer.status_code == 500
    assert answer.json() == {"error": "internal", "message": "The kernel host failed."}


# -- messages -----------------------------------------------------------------------------


def _message(**changes: Any) -> dict[str, Any]:
    msg = {"header": {"msg_type": "execute_request", "msg_id": "m1"}, "content": {"code": "1"}}
    return {"channel": "shell", "msg": msg | changes}


@pytest.mark.parametrize(
    "raw",
    [
        "{",
        "[]",
        "{}",
        json.dumps(_message() | {"channel": "control"}),
        json.dumps(_message() | {"channel": "stdin"}),
        json.dumps(_message(header={"msg_type": "shutdown_request"})),
        json.dumps(_message(header={})),
        json.dumps(_message(header=None)),
        json.dumps(_message(content="1")),
        json.dumps({"channel": "shell"}),
    ],
)
def test_only_the_named_shell_requests_reach_a_kernel(raw) -> None:
    assert gateway._shell_request(raw) is None


@pytest.mark.parametrize(
    "kind", ["execute_request", "complete_request", "kernel_info_request", "inspect_request"]
)
def test_the_named_shell_requests_are_forwarded(kind) -> None:
    message = _message(header={"msg_type": kind})
    assert gateway._shell_request(json.dumps(message)) == message["msg"]


def test_a_forwarded_request_keeps_its_id_and_gets_the_kernels_own_header() -> None:
    session = pytest.importorskip("jupyter_client.session").Session(key=b"kernel")
    request = _message()["msg"]
    request["header"]["username"] = "someone-else"

    sent = gateway._resigned(session, request | {"metadata": {"cell": 1}})
    assert sent["header"]["msg_id"] == "m1"
    assert sent["header"]["session"] == session.session
    assert sent["header"]["username"] == session.username
    assert (sent["content"], sent["metadata"]) == ({"code": "1"}, {"cell": 1})

    del request["header"]["msg_id"]
    fresh = [gateway._resigned(session, request | {"metadata": "x"}) for _ in range(2)]
    assert fresh[0]["header"]["msg_id"] != fresh[1]["header"]["msg_id"]
    assert fresh[0]["metadata"] == {}


def test_a_silent_cell_with_someone_waiting_keeps_its_kernel_in_use(monkeypatch) -> None:
    now = [100.0]
    monkeypatch.setattr(gateway, "time", SimpleNamespace(time=lambda: now[0]))
    written: list[dict[str, Any]] = []

    class Closed(Exception): ...

    async def write(text: str) -> None:
        written.append(json.loads(text))

    kernel = gateway.Kernel(id=ID, uid=1, packages=[], last_used=0.0)
    handler = SimpleNamespace(kernel=kernel, ws_connection=object(), write_message=write)
    seen: list[float] = []

    async def receive(timeout: float) -> dict[str, Any]:
        seen.append(kernel.last_used)
        now[0] += 1
        if len(seen) == 1:
            raise TimeoutError
        if len(seen) == 2:
            return {"msg_type": "stream", "buffers": [b"x"], "date": Path("d")}
        handler.ws_connection = None
        raise TimeoutError

    asyncio.run(gateway._pump_channel(handler, "iopub", receive, Closed))

    assert seen == [0.0, 101.0, 102.0]
    assert written == [{"channel": "iopub", "msg": {"msg_type": "stream", "date": "d"}}]
