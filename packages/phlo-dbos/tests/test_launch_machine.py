"""Any order of launching, stopping, cancelling and resuming, against a model.

The launches run for real on DBOS. A stop reaches a launch the way a signal does, in the
middle of an asset, and the test then stands for the next process. Whatever happened
before, a finished asset is never built again, one runner has a launch at a time, and
only what was built counts as loaded.
"""

from __future__ import annotations

import signal
import sys
import threading
import time
from collections import Counter
from dataclasses import dataclass, field
from itertools import count
from typing import TYPE_CHECKING, Any

import pytest
from hypothesis import Phase, settings
from hypothesis import strategies as st
from hypothesis.stateful import (
    RuleBasedStateMachine,
    invariant,
    precondition,
    rule,
    run_state_machine_as_test,
)

from phlo_dbos import engine
from phlo_dbos.interrupted import interrupted_launches
from phlo_dbos.locks import FileLocks

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

# Each asset with what it needs, in the order that a launch builds them one at a time.
NEEDS = {"raw": (), "clean": ("raw",), "report": ("clean",)}
ENDED = ("success", "failed", "cancelled")


@dataclass
class Launch:
    assets: list[str]
    state: str = "waiting"
    starts: int = 0
    stops: int = 0
    cancel_asked: bool = False
    done: dict[str, str] = field(default_factory=dict)

    @property
    def left(self) -> list[str]:
        return [asset for asset in self.assets if asset not in self.done]


class LaunchMachine(RuleBasedStateMachine):
    """Runs launches of one small project, whose assets do what the test tells them."""

    def __init__(self, shop: Any, asset: Callable[..., Any], left: type[BaseException]) -> None:
        super().__init__()
        self.shop = shop
        self.left = left
        self.launches: dict[str, Launch] = {}
        self.built: Counter[tuple[str, str]] = Counter()
        self.loaded: set[str] = set()
        self.running = ""
        self.fate: dict[str, Callable[[], None]] = {}
        shop.add(*(asset(key, needs, body=self._body(key)) for key, needs in NEEDS.items()))

    def _body(self, key: str) -> Callable[[Any], None]:
        def build(_runtime: Any) -> None:
            self.fate.get(key, lambda: None)()
            self.built[self.running, key] += 1

        return build

    def teardown(self) -> None:
        self.shop.locks.close()
        self.shop.store.close()

    def _runnable(self) -> list[str]:
        return [name for name, launch in self.launches.items() if launch.state not in ENDED]

    def _start(self, name: str, fate: dict[str, Callable[[], None]]) -> None:
        self.running, self.fate = name, fate
        self.launches[name].starts += 1

    @rule(assets=st.lists(st.sampled_from(list(NEEDS)), min_size=1, unique=True))
    def ask_for_a_launch(self, assets: list[str]) -> None:
        self.launches[self.shop.plan(*assets)] = Launch(sorted(assets, key=list(NEEDS).index))

    @precondition(lambda self: self._runnable())
    @rule(data=st.data(), breaks=st.booleans())
    def run_to_its_end(self, data: st.DataObject, breaks: bool) -> None:
        name = data.draw(st.sampled_from(self._runnable()))
        launch = self.launches[name]
        if launch.cancel_asked:
            assert self.shop.run(name) == "cancelled"
            launch.done |= dict.fromkeys(launch.left, "cancelled")
            launch.state = "cancelled"
            return
        broken = data.draw(st.sampled_from(launch.left)) if breaks and launch.left else None

        def fail() -> None:
            raise ValueError("no good")

        self._start(name, {broken: fail} if broken else {})
        ended = self.shop.run(name)
        for asset in launch.left:
            # Everything here needs what comes before it, also through an asset left out.
            held_up = "failed" in launch.done.values()
            launch.done[asset] = (
                "failed" if asset == broken else "skipped" if held_up else "success"
            )
        self.loaded |= {key for key, state in launch.done.items() if state == "success"}
        launch.state = "failed" if broken else "success"
        assert ended == launch.state

    @precondition(lambda self: any(self._stoppable(name) for name in self._runnable()))
    @rule(data=st.data(), how=st.sampled_from(["stop", "stop", "ctrl-c", "someone else"]))
    def stop_in_the_middle(self, data: st.DataObject, how: str) -> None:
        """The launch's process ends while it builds an asset."""
        name = data.draw(st.sampled_from([n for n in self._runnable() if self._stoppable(n)]))
        launch = self.launches[name]
        at = data.draw(st.sampled_from(launch.left))

        def stopped() -> None:
            if how == "someone else":
                self.shop.store.request_cancel(name, "not needed")
            else:
                signal.raise_signal(signal.SIGTERM if how == "stop" else signal.SIGINT)
            # The launch interrupts this. Without that the asset would count as built.
            deadline = time.monotonic() + 20
            while time.monotonic() < deadline:
                time.sleep(0.005)  # reason: the interrupt lands between two bytecodes

        self._start(name, {at: stopped})
        with pytest.raises(self.left) as ended:
            self.shop.run(name)
        for asset in launch.left[: launch.left.index(at)]:
            launch.done[asset] = "success"
            self.loaded.add(asset)
        if how == "stop":
            assert ended.value.args == (engine.EXIT_INTERRUPTED,)
            launch.state = "running"
            launch.stops += 1
        else:
            assert ended.value.args == (engine.EXIT_CANCELLED,)
            launch.done |= dict.fromkeys(launch.left, "cancelled")
            launch.state = "cancelled"
            launch.cancel_asked = how == "someone else"

    def _stoppable(self, name: str) -> bool:
        return bool(self.launches[name].left) and not self.launches[name].cancel_asked

    @precondition(lambda self: self.launches)
    @rule(data=st.data())
    def ask_to_cancel(self, data: st.DataObject) -> None:
        name = data.draw(st.sampled_from(list(self.launches)))
        launch = self.launches[name]
        assert self.shop.store.request_cancel(name, "not needed") is (launch.state not in ENDED)
        launch.cancel_asked = launch.cancel_asked or launch.state not in ENDED

    @precondition(lambda self: self.launches)
    @rule(data=st.data())
    def another_process_has_it(self, data: st.DataObject) -> None:
        name = data.draw(st.sampled_from(list(self.launches)))
        others = FileLocks(self.shop.locks._folder)
        try:
            with engine.claimed(others, name):
                assert name not in self._interrupted()
                with pytest.raises(engine.LaunchBusy, match="already running"):
                    self.shop.run(name)
        finally:
            others.close()

    @precondition(lambda self: len(self._runnable()) < len(self.launches))
    @rule(data=st.data())
    def start_one_that_ended(self, data: st.DataObject) -> None:
        ended = [name for name in self.launches if name not in self._runnable()]
        with pytest.raises(engine.LaunchBusy, match="already ended"):
            self.shop.run(data.draw(st.sampled_from(ended)))

    def _interrupted(self) -> set[str]:
        found = interrupted_launches(self.shop.store, self.shop.locks)
        return {launch["launch_id"] for launch in found}

    @invariant()
    def the_run_database_tells_what_happened(self) -> None:
        for name, launch in self.launches.items():
            row = self.shop.store.launch(name)
            assert (row["state"], row["starts"], row["stops"]) == (
                launch.state,
                launch.starts,
                launch.stops,
            )
            assert bool(row["cancel_requested"]) is launch.cancel_asked
            states = self.shop.states(name)
            assert {key: states[key] for key in launch.done} == launch.done
            assert not {states[key] for key in launch.left} & {"success", "failed", "skipped"}
            for asset in launch.assets:
                assert self.built[name, asset] == (launch.done.get(asset) == "success")
        assert self._interrupted() == set(self._runnable())
        assert {load["asset"] for load in self.shop.store.loads()} == self.loaded


@pytest.mark.skipif(sys.platform == "win32", reason="Windows ends a process without asking it")
def test_any_order_of_stops_cancels_and_resumes_builds_everything_once(
    shop, asset, leaving, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(engine, "CANCEL_CHECK_SECONDS", 0.05)
    monkeypatch.setattr(engine, "CLAIM_WAIT_SECONDS", 0.0)
    assert threading.current_thread() is threading.main_thread(), "signals only reach that one"
    folders = count(1)

    def machine() -> LaunchMachine:
        folder = tmp_path / f"example-{next(folders)}"
        folder.mkdir()
        return LaunchMachine(type(shop)(folder), asset, leaving)

    quick = settings.default.max_examples <= 100
    run_state_machine_as_test(
        machine,
        # Every launch starts DBOS, so Nightly's profile cannot have its thousand examples,
        # and a failing pull request does not wait for the shortest one.
        settings=settings(
            max_examples=6 if quick else 60,
            stateful_step_count=12 if quick else 20,
            phases=(Phase.generate,) if quick else (Phase.generate, Phase.shrink),
        ),
    )
