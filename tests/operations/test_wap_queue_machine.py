"""The steps of docs/architecture/formal/WapLaunchQueue.tla, in random order on the real queue."""

from __future__ import annotations

import json
import os
import shutil
import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path

from hypothesis import settings
from hypothesis import strategies as st
from hypothesis.stateful import (
    RuleBasedStateMachine,
    initialize,
    invariant,
    rule,
    run_state_machine_as_test,
)

from phlo.orchestrators.wap import launch as wap_launch
from phlo.orchestrators.wap.serial import (
    CLAIM_STALE_AFTER,
    QueuedLaunch,
    StartOvertaken,
    WapLaunchQueue,
)
from phlo.wap_evidence import WapEvidence

NAMES = ("a", "b", "c")
launches = st.sampled_from(NAMES)


class WapQueueMachine(RuleBasedStateMachine):
    """Every launch has a process of its own, which may stop answering and come back."""

    def __init__(self, folder: Path) -> None:
        super().__init__()
        self.root = folder / uuid.uuid4().hex
        self.evidence = WapEvidence(self.root)
        self.real_evidence = wap_launch._evidence
        wap_launch._evidence = lambda: self.evidence
        self.queues = {name: WapLaunchQueue(self.root) for name in NAMES}
        self.places: dict[str, QueuedLaunch] = {}
        self.step = dict.fromkeys(NAMES, "new")
        self.asleep: set[str] = set()

    def teardown(self) -> None:
        wap_launch._evidence = self.real_evidence
        shutil.rmtree(self.root, ignore_errors=True)

    @initialize(
        builds=st.tuples(*[st.sampled_from((("x",), ("y",), ("x", "y")))] * len(NAMES)),
        held=st.tuples(*[st.booleans()] * len(NAMES)),
        clocks=st.tuples(*[st.integers(-60, 60)] * len(NAMES)),
    )
    def queue_up(self, builds, held, clocks) -> None:
        self.assets = dict(zip(NAMES, builds, strict=True))
        self.held = dict(zip(NAMES, held, strict=True))
        self.clock = dict(zip(NAMES, clocks, strict=True))

    @rule(name=launches, what=st.sampled_from(["go on"] * 6 + ["come back"] * 2 + ["end", "stop"]))
    def step_of(self, name: str, what: str) -> None:
        """A launch's process takes its next step, stops answering or comes back."""
        if what == "come back" and name in self.asleep:
            self._come_back(name)
        elif name in self.asleep:
            return
        elif what == "stop" and self.step[name] in {"waiting", "starting", "reported"}:
            self._stop_answering(name)
        elif what == "end" and self.step[name] == "running":
            self._settle(name)
        elif what == "go on" and self.step[name] in {"new", "waiting", "starting", "reported"}:
            {
                "new": self._enqueue,
                "waiting": self._start,
                "starting": self._prepare,
                "reported": self._confirm,
            }[self.step[name]](name)

    def _enqueue(self, name: str) -> None:
        self.places[name] = self.queues[name].enqueue(
            name,
            self.assets[name],
            joinable=False,
            held=self.held[name],
            now=datetime.now(UTC) + timedelta(seconds=self.clock[name]),
        )
        self.step[name] = "waiting"

    def _start(self, name: str) -> None:
        queue = self.queues[name]
        self.places[name] = queue.keep_place(self.places[name])
        if not queue.start(self.places[name]):
            self.step[name] = "starting"

    def _prepare(self, name: str) -> None:
        assert wap_launch.write_wap_report(
            name, status="branch_created", asset_selection=list(self.assets[name])
        )
        self.step[name] = "reported"

    def _confirm(self, name: str) -> None:
        try:
            self.queues[name].confirm_start(name)
        except StartOvertaken:
            self.step[name] = "done"
        else:
            self.step[name] = "running"
        self.queues[name].dequeue(name)

    def _settle(self, name: str) -> None:
        assert wap_launch.write_wap_report(name, status="failed")
        self.step[name] = "done"

    def _stop_answering(self, name: str) -> None:
        """Long enough for its heartbeat, or its start mark, to lapse."""
        self.asleep.add(name)
        path = self.queues[name]._path(name)
        if not path.exists():
            return
        if self.held[name]:
            os.utime(path, (0, 0))
        else:
            record = json.loads(path.read_text())
            if record["starting"]:
                record["starting_at"] = (datetime.now(UTC) - CLAIM_STALE_AFTER).isoformat()
                path.write_text(json.dumps(record))

    def _come_back(self, name: str) -> None:
        self.asleep.discard(name)
        if self.held[name]:
            self.queues[name].heartbeat(name)

    @invariant()
    def no_two_runs_share_an_asset(self) -> None:
        running = [name for name in NAMES if self.step[name] == "running"]
        built = [asset for name in running for asset in self.assets[name]]
        assert len(built) == len(set(built)), f"{running} run at the same time"

    @invariant()
    def somebody_can_go_on(self) -> None:
        """Waiting launches never all wait for each other."""
        waiting = [
            name for name in NAMES if self.step[name] == "waiting" and name not in self.asleep
        ]
        if waiting and all(step in {"new", "waiting", "done"} for step in self.step.values()):
            assert self.asleep or any(not self.queues[name].blockers(name) for name in waiting), (
                f"{waiting} all wait"
            )


def test_launches_that_share_an_asset_never_run_together(tmp_path) -> None:
    examples = 200 if settings.default.max_examples <= 100 else settings.default.max_examples
    run_state_machine_as_test(
        lambda: WapQueueMachine(tmp_path),
        settings=settings(max_examples=examples, stateful_step_count=40),
    )
