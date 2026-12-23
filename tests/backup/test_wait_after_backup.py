"""A backup waits for the services it stopped, and not for one that was down before."""

from phlo.backup.engine import _serving, _wait_after_restore, _wait_until_serving
from phlo.backup.stack import StackError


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


def test_a_restore_is_done_also_when_a_broken_service_stays_broken() -> None:
    stack = _Stack(["dashboards"])
    said = _wait_after_restore(stack, ["api", "dashboards"], ["api"], lambda _: None)
    assert said == ("Everything is back, but not ready yet: dashboards. See `phlo status`.",)
    assert stack.waited[("dashboards",)] < stack.waited[("api",)]
    assert _wait_after_restore(_Stack([]), ["api"], ["api"], lambda _: None) == ()
