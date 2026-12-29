"""A backup waits for the services it stopped, and not for one that was down before."""

from collections.abc import Generator
from contextlib import contextmanager
from pathlib import Path

import pytest

import phlo.backup.stack as stack_module
from phlo.backup.engine import _serving, _wait_after_restore, _wait_until_serving
from phlo.backup.stack import ComposeStack, StackError
from phlo.hostjobs import steps


class _Stack:
    def __init__(self, silent: list[str] | None) -> None:
        self.silent = silent
        self.waited: dict[tuple[str, ...], float] = {}

    def wait_healthy(self, services: list[str], timeout: float) -> list[str]:
        self.waited[tuple(services)] = timeout
        if self.silent is None:
            raise StackError("the engine does not answer")
        return [name for name in self.silent if name in services]


def test_a_service_that_was_down_before_is_not_waited_for() -> None:
    assert _serving(_Stack(["dashboards"]), ["api", "dashboards"]) == ["api"]


def test_all_are_waited_for_when_nobody_knows() -> None:
    assert _serving(_Stack(None), ["api", "dashboards"]) == ["api", "dashboards"]


def test_a_backup_names_a_service_that_was_down_before_and_still_is() -> None:
    stack = _Stack(["dashboards"])
    (said,) = _wait_until_serving(stack, ["api"], ["dashboards"], lambda _: None)
    assert said.startswith("dashboards did not answer before the backup, and still does not")
    assert stack.waited[("dashboards",)] == 0
    assert _wait_until_serving(_Stack([]), ["api"], ["dashboards"], lambda _: None) == ()


def test_the_services_a_backup_stops_and_starts_are_followed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    noted = tmp_path / "steps"
    monkeypatch.setenv(steps.STEPS_ENV, str(noted))
    monkeypatch.setattr(ComposeStack, "__init__", lambda self: None)
    monkeypatch.setattr(ComposeStack, "compose_cmd", lambda self, *args, **_: args)
    monkeypatch.setattr(ComposeStack, "run", lambda self, *_, **__: b"")
    stack = ComposeStack()
    seen = []
    for act in (stack.stop, stack.start):
        act(["api"])
        seen += [service.state for service in steps.read(noted).services]
    assert seen == ["stopped", "starting"]


def test_a_restore_is_done_also_when_a_broken_service_stays_broken() -> None:
    stack = _Stack(["dashboards"])
    said = _wait_after_restore(stack, ["api", "dashboards"], ["api"], lambda _: None)
    assert said == ("Everything is back, but not ready yet: dashboards. See `phlo status`.",)
    assert stack.waited[("dashboards",)] < stack.waited[("api",)]
    assert _wait_after_restore(_Stack([]), ["api"], ["api"], lambda _: None) == ()


def test_a_service_that_a_backup_stops_was_asked_for(monkeypatch: pytest.MonkeyPatch) -> None:
    noted: list[tuple[str, list[str]]] = []

    @contextmanager
    def asked(action: str, services: list[str]) -> Generator[None]:
        noted.append((action, services))
        yield

    monkeypatch.setattr(stack_module, "Asked", asked)
    monkeypatch.setattr(ComposeStack, "__init__", lambda self: None)
    monkeypatch.setattr(ComposeStack, "compose_cmd", lambda self, *args, **_: args)
    monkeypatch.setattr(ComposeStack, "run", lambda self, *_, **__: b"")
    stack = ComposeStack()
    stack.stop(["api"])
    stack.start(["api"])
    stack.up(["api"], wait=False)
    assert noted == [("stop", ["api"]), ("start", ["api"]), ("start", ["api"])]
