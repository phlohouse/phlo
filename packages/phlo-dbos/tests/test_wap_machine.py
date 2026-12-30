"""Any order of staged launches, stops, approvals and lost answers, against a model.

The launches, their promotion and the cleanup are phlo's own. Only the catalogue is small: refs
that point at commits, moved with a compare-and-swap, as Nessie moves them. Whatever happened
before, main holds exactly what was built, checked and approved, each load once and whole.
"""

from __future__ import annotations

import signal
import sys
import time
from dataclasses import dataclass, field
from datetime import UTC, datetime
from itertools import count
from typing import TYPE_CHECKING, Any

import pytest
from hypothesis import Phase, settings
from hypothesis import strategies as st
from hypothesis.stateful import (
    RuleBasedStateMachine,
    initialize,
    invariant,
    precondition,
    rule,
    run_state_machine_as_test,
)
from phlo.capabilities.specs import AssetCheckSpec, CheckResult
from phlo.orchestrators.wap.launch import _evidence
from phlo.wap_approval import approval_tags, awaiting_candidate, decide

from phlo_dbos import engine, wap

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

# Each asset with what it needs, in the order that a launch builds them one at a time.
NEEDS = {"orders": (), "stock": ("orders",), "prices": ("stock",)}
SOME_ASSETS = st.lists(st.sampled_from(list(NEEDS)), min_size=1, max_size=2, unique=True)
APPROVED_BY_A_PERSON = "prices"
ENDINGS = ["fine", "fine", "warned", "broken", "bad data", "stop", "ctrl-c"]
TROUBLE = [None, None, "answer lost", "request lost"]


def _table(written: str) -> str:
    return written.partition(" ")[0]


@dataclass
class Staged:
    """One launch: what is on its staging ref, and what became of it."""

    name: str
    assets: list[str]
    base: int  # How much of main its staging ref starts from.
    done: list[str] = field(default_factory=list)
    writes: list[str] = field(default_factory=list)
    state: str = "running"
    decision: str | None = None
    # What promotion last made of it: None until it is judged, or while it must try again.
    verdict: str | None = None
    asked_at: int | None = None  # Main when a publication was asked for and no answer came.
    landed: bool = False
    has_ref: bool = True

    @property
    def settled(self) -> bool:
        return self.verdict is not None


class WapMachine(RuleBasedStateMachine):
    """Stages, publishes and cleans up launches of one small project."""

    def __init__(
        self,
        shop: Any,
        lake_of: Callable[[Any], Any],
        asset: Callable[..., Any],
        left: type[BaseException],
    ) -> None:
        super().__init__()
        self.shop, self.lake, self.left = shop, lake_of(shop), left
        self.main: list[str] = []
        self.launches: list[Staged] = []
        self.others = count(1)
        self.ending = "fine"
        self.at = ""
        self.meanwhile: list[Callable[[], None]] = []
        for key, needs in NEEDS.items():
            spec = asset(key, needs, body=self._body(key), checks=(self._check(key),))
            spec.tags.update(approval_tags(key == APPROVED_BY_A_PERSON))
            shop.add(spec)

    def teardown(self) -> None:
        self.shop.locks.close()
        self.shop.store.close()

    # What the assets do

    def _body(self, key: str) -> Callable[[Any], None]:
        def build(runtime: Any) -> None:
            ref = runtime.tags["phlo/ref"]
            while self.meanwhile:
                self.meanwhile.pop()()
            self.lake.write(ref, f"{key} by {ref}")
            if key != self.at:
                return
            if self.ending == "broken":
                raise ValueError("no good")
            if self.ending in ("stop", "ctrl-c"):
                signal.raise_signal(signal.SIGTERM if self.ending == "stop" else signal.SIGINT)
                # The launch interrupts this. Without that the asset would count as built.
                deadline = time.monotonic() + 20
                while time.monotonic() < deadline:
                    time.sleep(0.005)  # reason: the interrupt lands between two bytecodes

        return build

    def _check(self, key: str) -> AssetCheckSpec:
        def check(_runtime: Any) -> CheckResult:
            good = not (key == self.at and self.ending in ("bad data", "warned"))
            return CheckResult(
                check_name="positive",
                asset_key=key,
                passed=good,
                metadata={},
                severity="warn" if self.ending == "warned" else "error",
            )

        return AssetCheckSpec(name="positive", asset_key=key, blocking=True, fn=check)

    # What promotion should make of it

    def _publish(self, launch: Staged) -> None:
        trouble, self.lake.trouble_expected = self.lake.trouble_expected, None
        if trouble != "request lost":
            self.main += launch.writes
        if trouble is None:
            launch.verdict, launch.has_ref = "published", False
        else:
            launch.asked_at = len(self.main)
            launch.landed = trouble == "answer lost"

    def _judge(self, launch: Staged) -> None:
        if launch.asked_at is not None:
            asked_at, launch.asked_at = launch.asked_at, None
            if launch.landed:
                launch.verdict, launch.has_ref = "published", False
            elif asked_at == len(self.main):
                self._publish(launch)
            # Otherwise someone else was first: the next pass starts over.
        elif launch.state != "success":
            launch.verdict = launch.state
        elif APPROVED_BY_A_PERSON in launch.assets and launch.decision != "approved":
            launch.verdict = "rejected" if launch.decision else "awaiting"
        elif {_table(w) for w in self.main[launch.base :]} & {_table(w) for w in launch.writes}:
            launch.verdict = "drifted"
        else:
            launch.base = len(self.main)
            launch.verdict = None
            self._publish(launch)

    def _pass(self) -> None:
        """What one promotion pass does; a publication without an answer is settled first."""
        for launch in sorted(self.launches, key=lambda launch: launch.asked_at is None):
            waits = launch.verdict == "awaiting" and launch.decision is not None
            if launch.state != "running" and (waits or not launch.settled):
                self._judge(launch)

    # What people and processes do

    def _run(self, launch: Staged, data: st.DataObject) -> None:
        self.ending = data.draw(st.sampled_from(ENDINGS), label="ending")
        left = [key for key in launch.assets if key not in launch.done]
        self.at = data.draw(st.sampled_from(left), label="at")
        elsewhere = data.draw(st.sampled_from([None, None, *NEEDS]), label="meanwhile")
        trouble = data.draw(st.sampled_from(TROUBLE), label="trouble")
        if elsewhere is not None:
            self.meanwhile.append(lambda: self.someone_else_writes(elsewhere))
        self.meanwhile.append(lambda: self._trouble(trouble))

        if self.ending in ("stop", "ctrl-c"):
            with pytest.raises(self.left):
                self.shop.run(launch.name)
            launch.state = "running" if self.ending == "stop" else "cancelled"
        else:
            failed = self.ending in ("broken", "bad data")
            launch.state = "failed" if failed else "success"
            assert self.shop.run(launch.name) == launch.state
        ref = f"pipeline-run-dbos-{launch.name}"
        built = left if launch.state == "success" else left[: left.index(self.at) + 1]
        launch.writes += [f"{key} by {ref}" for key in built]
        launch.done += built if launch.state == "success" else built[:-1]
        # Promotion settles launches in the order they ended.
        self.launches.remove(launch)
        self.launches.append(launch)
        if self.ending not in ("stop", "ctrl-c"):
            self._pass()
        self._trouble(None)

    def _trouble(self, trouble: str | None) -> None:
        self.lake.trouble = self.lake.trouble_expected = trouble

    @initialize(assets=SOME_ASSETS, data=st.data())
    def the_first_launch(self, assets: list[str], data: st.DataObject) -> None:
        self._launch(assets, data)

    @rule(assets=SOME_ASSETS, data=st.data())
    def another_launch(self, assets: list[str], data: st.DataObject) -> None:
        self._launch(assets, data)

    def _launch(self, assets: list[str], data: st.DataObject) -> None:
        name = self.shop.plan(*assets)
        # Nothing publishes the tables of a launch that was stopped and may go on.
        if any(set(assets) & set(launch.assets) for launch in self._stopped()):
            assert wap.Line(self.shop.store.unfinished()).must_wait(self.shop.store.launch(name))
            assert self.shop.store.request_cancel(name, "not needed")
            assert self.shop.run(name) == "cancelled"
            assert wap.outcome(self.shop.store.launch(name)) is None
            return
        while any(set(assets) & set(launch.assets) for launch in self._unsettled()):
            self._pass()
        launch = Staged(name, sorted(assets, key=list(NEEDS).index), len(self.main))
        self.launches.append(launch)
        self._run(launch, data)

    def _stopped(self) -> list[Staged]:
        return [launch for launch in self.launches if launch.state == "running"]

    def _unsettled(self) -> list[Staged]:
        return [launch for launch in self.launches if not launch.settled]

    @precondition(lambda self: self._stopped())
    @rule(data=st.data())
    def go_on_with_a_stopped_one(self, data: st.DataObject) -> None:
        self._run(data.draw(st.sampled_from(self._stopped())), data)

    @rule(table=st.sampled_from(list(NEEDS)))
    def someone_else_writes(self, table: str) -> None:
        written = f"{table} by someone else, {next(self.others)}"
        self.lake.write("main", written)
        self.main.append(written)

    def _undecided(self) -> list[Staged]:
        return [
            launch
            for launch in self.launches
            if launch.verdict == "awaiting" and launch.decision is None
        ]

    @precondition(lambda self: self._undecided())
    @rule(data=st.data(), decision=st.sampled_from(["approved", "approved", "rejected"]))
    def decide(self, data: st.DataObject, decision: str) -> None:
        launch = data.draw(st.sampled_from(self._undecided()))
        run = f"dbos-{launch.name}"
        report = _evidence().read_report(run)
        assert report is not None
        decide(
            self.shop.folder,
            run,
            decision=decision,
            actor="ana",
            expected_candidate=awaiting_candidate(report),
            reason="looked at it",
        )
        launch.decision = decision

    @rule(trouble=st.sampled_from(TROUBLE))
    def make_a_pass(self, trouble: str | None) -> None:
        self._trouble(trouble)
        cursor = datetime.now(UTC).isoformat()
        wap.publish(self.shop.store, self.shop.locks, self.shop.project, cursor=cursor, wait=5)
        self._pass()
        self._trouble(None)

    @rule()
    def clean_up(self) -> None:
        """Every staging ref counts as old here."""
        wap.clean(self.shop.store, self.shop.locks)
        for launch in self.launches:
            over = launch.verdict in ("failed", "cancelled", "rejected", "drifted")
            if over or launch.state in ("failed", "cancelled"):
                launch.has_ref, launch.verdict = False, launch.verdict or launch.state

    # What must hold

    @invariant()
    def main_holds_what_was_published(self) -> None:
        assert self.lake.contents("main") == self.main

    @invariant()
    def a_staging_ref_is_kept_while_its_data_may_be_needed(self) -> None:
        staged = {
            f"pipeline-run-dbos-{launch.name}": launch for launch in self.launches if launch.has_ref
        }
        assert set(self.lake.heads) == {"main", *staged}
        for ref, launch in staged.items():
            if not (launch.asked_at is not None and launch.landed):
                assert self.lake.contents(ref) == self.main[: launch.base] + launch.writes

    @invariant()
    def people_are_told_what_happened(self) -> None:
        published = [launch for launch in self.launches if launch.verdict == "published"]
        for launch in self.launches:
            outcome = wap.outcome(self.shop.store.launch(launch.name))
            assert bool(outcome and outcome.published) is (launch in published)
        loaded = {load["asset"] for load in self.shop.store.loads()}
        assert loaded == {key for launch in published for key in launch.assets}


@pytest.mark.skipif(sys.platform == "win32", reason="Windows ends a process without asking it")
def test_main_holds_only_what_was_built_checked_and_approved(
    shop, asset, leaving, lake_of, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    folders = count(1)

    def machine() -> WapMachine:
        folder = tmp_path / f"example-{next(folders)}"
        folder.mkdir()
        made = WapMachine(type(shop)(folder), lake_of, asset, leaving)
        # A launch that waits looks again at once at what is in its way.
        monkeypatch.setattr(engine, "SETTLE_SECONDS", 0.0)
        return made

    quick = settings.default.max_examples <= 100
    run_state_machine_as_test(
        machine,
        # Every launch starts DBOS, so Nightly's profile cannot have its thousand examples,
        # and a failing pull request does not wait for the shortest one.
        settings=settings(
            max_examples=4 if quick else 60,
            stateful_step_count=12 if quick else 20,
            phases=(Phase.generate,) if quick else (Phase.generate, Phase.shrink),
        ),
    )
