"""Applying one phlo.yaml setting restarts what reads it, and nothing else."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import pytest

import phlo.cli.commands.services.apply as apply_module

pytestmark = pytest.mark.usefixtures("installed_once")


def _service(**values):
    return SimpleNamespace(
        **{"orchestrator": False, "enabled_by": None, "phlo_dev": False, **values}
    )


@pytest.fixture
def stack(monkeypatch: pytest.MonkeyPatch):
    calls: list[tuple] = []
    fake = SimpleNamespace(
        running={"postgres", "dagster"},
        wanted=["postgres", "dagster", "alerts-docker"],
        calls=calls,
        running_services=lambda: tuple(fake.running),
        remove_orphans=lambda running: calls.append(("orphans", running)),
        join_networks=lambda services, networks: calls.append(("join", services, networks)),
    )
    known = {
        "postgres": _service(),
        "dagster": _service(orchestrator="dagster", phlo_dev=True),
        "alerts-docker": _service(enabled_by="alerts", project_code_networks=["alerts-net"]),
    }
    monkeypatch.setattr(
        apply_module, "ServiceDiscovery", lambda: SimpleNamespace(discover=lambda: known)
    )
    monkeypatch.setattr(apply_module, "runs_without_containers", lambda root: False)
    monkeypatch.setattr(apply_module, "regenerate", lambda config: True)
    monkeypatch.setattr(apply_module, "stack", lambda: fake)
    monkeypatch.setattr(
        "phlo.connect.context.load_context", lambda root: SimpleNamespace(services=fake.wanted)
    )
    monkeypatch.setattr(
        apply_module,
        "bring_up",
        lambda services, *, output_json, new=False: calls.append((new, list(services))),
    )
    return fake


def _apply(**options: bool) -> list[str]:
    return apply_module.apply_setting(Path(), {}, setting="alerts", **options)


def test_the_service_it_adds_starts_before_the_orchestrator_restarts(stack) -> None:
    assert _apply() == ["dagster"]
    assert stack.calls == [(True, ["alerts-docker"]), (False, ["dagster"])]


def test_without_a_restart_the_orchestrator_only_joins_what_was_added(stack) -> None:
    assert _apply(restart=False) == []
    assert stack.calls == [(True, ["alerts-docker"]), ("join", ["dagster"], ["alerts-net"])]

    stack.calls.clear()
    stack.running, stack.wanted = {"postgres", "dagster", "alerts-docker"}, ["postgres", "dagster"]
    assert _apply(restart=False) == []
    # Not by way of the orchestrator, which Compose would start anew without that network.
    assert stack.calls == [("orphans", "postgres")]


def test_the_service_it_added_goes_again(stack) -> None:
    stack.running, stack.wanted = {"postgres", "dagster", "alerts-docker"}, ["postgres", "dagster"]
    assert _apply() == ["dagster"]
    assert stack.calls == [(False, ["dagster"]), ("orphans", "postgres")]


def test_a_stopped_stack_without_containers_stays_stopped(stack, monkeypatch) -> None:
    from phlo.cli.commands.services import containerless, init

    started: list[object] = []
    monkeypatch.setattr(apply_module, "runs_without_containers", lambda root: True)
    monkeypatch.setattr(init, "set_up", lambda: None)
    monkeypatch.setattr(containerless, "_load_native_state", lambda root: {})
    monkeypatch.setattr(containerless, "stop", started.append)
    monkeypatch.setattr(containerless, "start", started.append)
    assert _apply() == []
    containerless.ProcessStack(Path()).recreate([])
    assert started == []


def test_a_stack_that_is_not_running_is_left_for_its_next_start(stack) -> None:
    stack.running = set()
    assert _apply() == []
    assert stack.calls == []


def test_a_process_that_stops_while_it_reads_its_settings_did_not_start(
    monkeypatch, tmp_path: Path
) -> None:
    """A worker answers nowhere, so only staying up shows that it started."""
    from phlo.cli.commands.services import containerless

    looks = iter([["worker"], ["worker"], []])
    known = {
        "worker": SimpleNamespace(dev={}),
        "api": SimpleNamespace(dev={"health_check": "http://127.0.0.1:1"}),
    }
    monkeypatch.setattr(
        containerless, "ServiceDiscovery", lambda: SimpleNamespace(discover=lambda: known)
    )
    monkeypatch.setattr(containerless, "running", lambda root: next(looks, []))
    monkeypatch.setattr(containerless, "sleep", lambda seconds: None)
    logs = tmp_path / ".phlo/native-logs"
    logs.mkdir(parents=True)
    (logs / "worker.log").write_text("starting\ncannot read RUNS\n")
    processes = containerless.ProcessStack(tmp_path)
    assert processes.wait_healthy(["worker"], 60) == ["worker"]
    assert processes.last_words("worker") == ["starting", "cannot read RUNS"]
    # One with an address answered already, so nobody waits for it.
    monkeypatch.setattr(containerless, "running", lambda root: ["api"])
    assert processes.wait_healthy(["api"], 60) == []


def test_a_project_without_services_hears_nothing_about_services(
    stack, tmp_path, monkeypatch, capsys
) -> None:
    (tmp_path / "phlo.yaml").write_text("name: shop\ninfrastructure: {container_backend: none}\n")
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(apply_module, "runs_without_containers", lambda root: True)

    assert apply_module.apply_setting(tmp_path, {}, setting="alerts") == []
    assert capsys.readouterr().out == ""
