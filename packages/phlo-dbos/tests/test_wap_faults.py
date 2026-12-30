"""Publishing a staged launch when any one step of it goes wrong.

Publishing asks the catalogue and writes its report many times over. Here each of those steps in
turn fails, loses its answer, or is the last thing the process does. Whichever it was, main never
holds a part of the launch or the launch twice, and the next passes finish what was begun.
"""

from __future__ import annotations

import contextlib
from datetime import UTC, datetime, timedelta
from itertools import count
from typing import TYPE_CHECKING, Any

import pytest
from phlo.orchestrators.wap import promotion
from phlo.orchestrators.wap.launch import _evidence

from phlo_dbos import wap

if TYPE_CHECKING:
    from collections.abc import Callable, Iterator

CATALOG_STEPS = (
    "get_branch_hash",
    "merge_branch",
    "rebase_branch",
    "was_published",
    "delete_branch",
)
# More steps than publishing one launch has.
MANY = 200


class Died(BaseException):
    """Stands for the process being killed."""


class Faults:
    """Lets one step go wrong: the ``at``-th after :meth:`arm`."""

    def __init__(self, how: str) -> None:
        self.how = how
        self.at: int | None = None
        self.steps: list[str] = []

    def arm(self, at: int) -> None:
        self.at, self.steps = at, []

    def disarm(self) -> None:
        self.at = None

    def around(self, name: str, step: Callable[..., Any], refused: Any = None) -> Callable:
        """Wrap one step. ``refused`` is what a step answers that reports a failure itself."""

        def call(*args: Any, **kwargs: Any) -> Any:
            if self.at is None:
                return step(*args, **kwargs)
            self.steps.append(name)
            if len(self.steps) != self.at:
                return step(*args, **kwargs)
            if self.how in ("answer lost", "died after"):
                step(*args, **kwargs)
            if self.how.startswith("died"):
                raise Died(name)
            if refused is not None:
                return refused
            raise ConnectionError(f"{name}: {self.how}")

        return call


@pytest.fixture
def faults(request, shop, lake_of, monkeypatch) -> Iterator[tuple[Faults, Any]]:
    """The faults of a project's catalogue and reports, and that catalogue."""
    lake = lake_of(shop)
    faults = Faults(request.param)
    for name in CATALOG_STEPS:
        monkeypatch.setattr(lake, name, faults.around(name, getattr(lake, name)))
    monkeypatch.setattr(
        promotion,
        "write_wap_report",
        faults.around("write_wap_report", promotion.write_wap_report, refused=False),
    )
    return faults, lake


def _pass(shop) -> None:
    cursor = (datetime.now(UTC) - timedelta(hours=1)).isoformat()
    wap.publish(shop.store, shop.locks, shop.project, cursor=cursor, wait=5)


def _staged(shop, monkeypatch, asset: str) -> str:
    """Build a launch that nobody publishes yet."""
    launch = shop.plan(asset)
    with monkeypatch.context() as patch:
        patch.setattr(wap, "publish", lambda *_args, **_options: None)
        assert shop.run(launch) == "success"
    return launch


@pytest.mark.parametrize(
    "faults", ["request lost", "answer lost", "died before", "died after"], indirect=True
)
@pytest.mark.parametrize("someone_was_first", [False, True])
def test_a_launch_is_published_once_and_whole_whatever_step_goes_wrong(
    shop, faults, asset, monkeypatch, someone_was_first
):
    faults, lake = faults

    def build(runtime):
        ref = runtime.tags["phlo/ref"]
        lake.write(ref, f"orders of {ref}")
        lake.write(ref, f"lines of {ref}")

    shop.add(asset("orders", body=build))
    main: list[str] = []
    for at in count(1):
        launch = _staged(shop, monkeypatch, "orders")
        ref = f"pipeline-run-dbos-{launch}"
        if someone_was_first:
            lake.write("main", f"stock {at}")
            main.append(f"stock {at}")
        whole = [*main, f"orders of {ref}", f"lines of {ref}"]

        faults.arm(at)
        with contextlib.suppress(Died, ConnectionError):
            _pass(shop)
        faults.disarm()
        what = f"step {at}, {faults.steps[-1]}, {faults.how}"
        assert lake.contents("main") in (main, whole), what
        if len(faults.steps) < at:
            break

        for _ in range(3):
            _pass(shop)
        assert lake.contents("main") == whole, what
        report = _evidence().read_report(f"dbos-{launch}")
        assert report["status"] == "promoted", (what, report)
        assert set(lake.heads) == {"main"}, what
        outcome = wap.outcome(shop.store.launch(launch))
        assert outcome is not None and outcome.published, what
        main = whole
        assert at < MANY
    # Every kind of step was reached, or this proves less than it says.
    assert {"merge_branch", "write_wap_report", "delete_branch"} <= set(faults.steps)
