"""Applying one phlo.yaml setting restarts what reads it, and nothing else."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import pytest

import phlo.cli.commands.services.apply as apply_module


def _service(**values):
    return SimpleNamespace(**{"orchestrator": False, "enabled_by": None, **values})


@pytest.fixture
def stack(monkeypatch: pytest.MonkeyPatch):
    calls: list[tuple] = []
    fake = SimpleNamespace(
        running={"postgres", "dagster"},
        wanted=["postgres", "dagster", "alerts-docker"],
        calls=calls,
        running_services=lambda: tuple(fake.running),
        remove_orphans=lambda running: calls.append(("orphans", running)),
    )
    known = {
        "postgres": _service(),
        "dagster": _service(orchestrator="dagster"),
        "alerts-docker": _service(enabled_by="alerts"),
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


def _apply() -> list[str]:
    return apply_module.apply_setting(Path(), {}, setting="alerts")


def test_the_service_it_adds_starts_before_the_orchestrator_restarts(stack) -> None:
    assert _apply() == ["dagster"]
    assert stack.calls == [(True, ["alerts-docker"]), (False, ["dagster"])]


def test_the_service_it_added_goes_again(stack) -> None:
    stack.running, stack.wanted = {"postgres", "dagster", "alerts-docker"}, ["postgres", "dagster"]
    assert _apply() == ["dagster"]
    assert stack.calls == [(False, ["dagster"]), ("orphans", "dagster")]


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
