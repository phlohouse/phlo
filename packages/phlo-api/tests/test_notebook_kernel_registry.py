"""Who gets a notebook kernel, and when one is stopped, with a kernel host that only answers.

``test_v1_notebooks_api`` runs real kernels; the rules here need none.
"""

from __future__ import annotations

import asyncio
import json
import time
from functools import partial
from types import SimpleNamespace

import httpx
import pytest

from phlo_api import notebook_kernels
from phlo_api.notebook_kernels import (
    IDLE_SECONDS,
    MAX_KERNELS,
    MAX_KERNELS_PER_ACTOR,
    KernelLimitReached,
    KernelRecord,
    KernelRegistry,
    KernelsUnavailable,
    RunRecord,
)


class _Host:
    """The kernel host's side of the conversation: every kernel is ready at once."""

    def __init__(self) -> None:
        self.kernels: set[str] = set()
        self.interrupted: list[str] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        _, _, kernel, *action = [*request.url.path.split("/"), ""]
        if request.method == "POST" and not kernel:
            self.kernels.add(json.loads(request.content)["id"])
            return httpx.Response(200, json={"state": "starting"})
        if not kernel:
            listed = [{"id": name, "state": "ready"} for name in sorted(self.kernels)]
            return httpx.Response(200, json={"kernels": listed})
        if kernel not in self.kernels:
            return httpx.Response(404)
        if request.method == "DELETE":
            self.kernels.remove(kernel)
        elif action[0] == "interrupt":
            self.interrupted.append(kernel)
        else:
            return httpx.Response(200, json={"state": "ready"})
        return httpx.Response(204)


class _Channel:
    """A kernel that finishes every cell at once, except one that waits."""

    def __init__(self, *_args: object) -> None:
        self.waits = False

    async def open(self) -> None: ...

    async def close(self) -> None: ...

    async def wait_for_ready(self, timeout: float) -> None: ...

    def execute(self, code: str, **_options: object) -> str:
        self.waits = code == "wait"
        return "cell"

    async def get_iopub_msg(self, timeout: float) -> dict:
        if self.waits:
            await asyncio.sleep(timeout)  # reason: a silent kernel uses up the wait it is given
            raise TimeoutError
        done = {"execution_state": "idle"}
        return {"parent_header": {"msg_id": "cell"}, "msg_type": "status", "content": done}


@pytest.fixture
def host(monkeypatch: pytest.MonkeyPatch) -> _Host:
    host = _Host()
    client = partial(httpx.AsyncClient, transport=httpx.MockTransport(host))
    monkeypatch.setattr(httpx, "AsyncClient", client)
    monkeypatch.setattr(notebook_kernels, "HostChannel", _Channel)
    return host


@pytest.fixture
def registry(tmp_path, host: _Host) -> KernelRegistry:
    return KernelRegistry(tmp_path / "k", gateway_url="http://kernels.test", gateway_token="token")


def _start(registry: KernelRegistry, actor: str, path: str, env: str = "prod") -> KernelRecord:
    return asyncio.run(
        registry.start(actor=actor, env=env, path=path, packages=[], allow_packages=False)
    )


def test_a_notebook_keeps_its_kernel_and_shares_it_with_no_other_environment(registry) -> None:
    prod = _start(registry, "ann", "a.ipynb")

    assert _start(registry, "ann", "a.ipynb").id == prod.id
    # Its variables hold rows of the environment that they were read from.
    assert _start(registry, "ann", "a.ipynb", env="sandbox").id != prod.id
    assert {(r.env, r.state) for r in registry.records()} == {
        ("prod", "ready"),
        ("sandbox", "ready"),
    }


def test_kernels_are_limited_for_a_person_and_for_everyone(registry, host: _Host) -> None:
    people = [f"person-{index}" for index in range(MAX_KERNELS // MAX_KERNELS_PER_ACTOR)]
    for person in people:
        for index in range(MAX_KERNELS_PER_ACTOR):
            _start(registry, person, f"{index}.ipynb")
        if person == people[0]:
            with pytest.raises(KernelLimitReached, match="You already have"):
                _start(registry, person, "more.ipynb")

    with pytest.raises(KernelLimitReached, match="All notebook kernels are in use"):
        _start(registry, "late", "a.ipynb")
    assert len(host.kernels) == MAX_KERNELS

    # Asking again for a kernel that is there takes no new place.
    assert _start(registry, people[0], "0.ipynb").state == "ready"


def test_only_kernels_that_nobody_uses_are_stopped(registry, host: _Host, monkeypatch) -> None:
    now = [1_000_000.0]
    clock = SimpleNamespace(**vars(time) | {"time": lambda: now[0]})
    monkeypatch.setattr(notebook_kernels, "time", clock)
    idle = _start(registry, "ann", "idle.ipynb")
    running = _start(registry, "ann", "running.ipynb")
    now[0] += IDLE_SECONDS - 10
    recent = _start(registry, "bob", "recent.ipynb")
    host.kernels.add("f" * 16)  # Left by an API that lost its records.

    with registry.busy(running):
        now[0] += 11
        asyncio.run(registry.prune())

    assert host.kernels == {running.id, recent.id}
    assert idle.id not in {record.id for record in registry.records()}


def test_a_cell_that_passes_its_time_limit_is_interrupted(registry, host: _Host) -> None:
    kernel = _start(registry, "ann", "a.ipynb")

    result = asyncio.run(registry.execute(kernel, "wait", timeout=0.05))

    assert result.status == "timeout"
    assert host.interrupted == [kernel.id]


def test_a_run_whose_worker_went_away_is_reported_as_lost(registry) -> None:
    kernel = _start(registry, "ann", "a.ipynb")
    run = RunRecord(id="a" * 32, kernel=kernel.id, kind="python")
    registry._save_run(run)

    with registry.busy(kernel):
        assert registry.get_run(kernel, run.id).status == "running"
    lost = registry.get_run(kernel, run.id)

    assert lost.status == "error"
    assert lost.result["outputs"][0]["ename"] == "RunLost"


def test_a_kernel_folder_that_others_can_read_is_refused(registry) -> None:
    _start(registry, "ann", "a.ipynb")
    registry.root.chmod(0o750)

    with pytest.raises(KernelsUnavailable, match="private directory"):
        registry.records()
