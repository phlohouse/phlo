"""Stateful Hypothesis machine for the DBOS launch, run, cancellation, and load store."""

from __future__ import annotations

import shutil
from typing import TYPE_CHECKING, Any

import sqlalchemy as sa
from hypothesis import settings
from hypothesis import strategies as st
from hypothesis.stateful import (
    RuleBasedStateMachine,
    invariant,
    precondition,
    rule,
    run_state_machine_as_test,
)
from phlo_dbos.store import Store

if TYPE_CHECKING:
    from pathlib import Path

_SOURCES = ("schedule:daily", "watch:inbox", None)
_ASSETS = ("raw.orders", "raw.customers", "gold.summary")
_PARTITIONS = ("", "2026-01-01", "2026-01-02")


class DbosStoreLifecycleMachine(RuleBasedStateMachine):
    """Drive real SQLite phlo_dbos.store.Store transitions against an in-memory model."""

    def __init__(self, db_path: Path) -> None:
        super().__init__()
        self.store = Store(f"sqlite:///{db_path}")
        self.store.create()
        with self.store._db.begin() as db:
            db.execute(
                sa.text("CREATE TABLE IF NOT EXISTS application_versions (version_name TEXT)")
            )
        self.seq = 0
        self.launches: dict[str, dict[str, Any]] = {}
        self.runs: dict[str, dict[str, Any]] = {}
        self.loads_seen: set[tuple[str, str]] = set()

    def teardown(self) -> None:
        self.store.close()

    @rule(
        source=st.sampled_from(_SOURCES),
        asset=st.sampled_from(_ASSETS),
        partition=st.sampled_from(_PARTITIONS),
    )
    def add_launch(self, source: str | None, asset: str, partition: str) -> None:
        self.seq += 1
        launch_id = f"launch-{self.seq}"
        run_id = f"run-{self.seq}"
        plan = {
            "job": "shop",
            "tags": {},
            "runs": [
                {
                    "run_id": run_id,
                    "partition": partition or None,
                    "units": [{"assets": [asset], "partition": partition or None}],
                }
            ],
        }
        assert self.store.add_launch(launch_id, plan, origin="cli", source=source) is True
        # Duplicate add_launch with the same id must be idempotent and return False.
        assert self.store.add_launch(launch_id, plan, origin="cli", source=source) is False
        self.launches[launch_id] = {
            "state": "waiting",
            "source": source,
            "starts": 0,
            "cancel_requested": None,
            "run_id": run_id,
        }
        self.runs[run_id] = {
            "launch_id": launch_id,
            "asset": asset,
            "partition": partition,
            "state": "waiting",
            "tries": 0,
        }

    @precondition(
        lambda self: any(m["state"] in {"waiting", "running"} for m in self.launches.values())
    )
    @rule(data=st.data())
    def start_or_resume_launch(self, data: st.DataObject) -> None:
        live = sorted(
            lid for lid, meta in self.launches.items() if meta["state"] in {"waiting", "running"}
        )
        lid = data.draw(st.sampled_from(live))
        starts = self.store.start_launch(lid, host="worker-1", pid=1000 + self.seq)
        self.launches[lid]["state"] = "running"
        self.launches[lid]["starts"] += 1
        assert starts == self.launches[lid]["starts"]

    @precondition(lambda self: bool(self.launches))
    @rule(data=st.data())
    def request_cancel(self, data: st.DataObject) -> None:
        lid = data.draw(st.sampled_from(sorted(self.launches)))
        meta = self.launches[lid]
        expected = meta["state"] in {"waiting", "running"}
        actual = self.store.request_cancel(lid, "operator requested")
        assert actual is expected
        if expected:
            meta["cancel_requested"] = "operator requested"
            assert self.store.cancel_requested(lid) == "operator requested"

    @precondition(lambda self: any(m["state"] == "running" for m in self.launches.values()))
    @rule(data=st.data(), outcome=st.sampled_from(["success", "failed"]))
    def execute_and_finish_launch(self, data: st.DataObject, outcome: str) -> None:
        running = sorted(lid for lid, meta in self.launches.items() if meta["state"] == "running")
        lid = data.draw(st.sampled_from(running))
        run_id = self.launches[lid]["run_id"]
        run_meta = self.runs[run_id]

        if run_meta["state"] == "waiting":
            assert self.store.start_run(run_id) is True
            run_meta["state"] = "running"
        tries = self.store.start_try(run_id, [run_meta["asset"]])
        run_meta["tries"] += 1
        assert tries == run_meta["tries"]

        if outcome == "success":
            self.store.update_assets(
                run_id,
                [run_meta["asset"]],
                state="success",
                materialized_at=1700000000.0 + self.seq,
            )
            self.store.note_loads(run_id, [run_meta["asset"]])
            self.loads_seen.add((run_meta["asset"], run_meta["partition"]))
            self.store.finish_run(run_id, "success")
            self.store.finish_launch(lid, "success")
            run_meta["state"] = "success"
            self.launches[lid]["state"] = "success"
        else:
            self.store.fail_launch(lid, "boom")
            run_meta["state"] = "failed"
            self.launches[lid]["state"] = "failed"

    @precondition(
        lambda self: any(m["state"] not in {"waiting", "running"} for m in self.launches.values())
    )
    @rule(data=st.data())
    def delete_finished_launch(self, data: st.DataObject) -> None:
        finished = sorted(
            lid
            for lid, meta in self.launches.items()
            if meta["state"] not in {"waiting", "running"}
        )
        lid = data.draw(st.sampled_from(finished))
        self.store.delete_launches([lid])
        run_id = self.launches[lid]["run_id"]
        del self.launches[lid]
        del self.runs[run_id]
        assert self.store.launch(lid) is None

    @invariant()
    def store_matches_model(self) -> None:
        expected_unfinished = {
            lid for lid, meta in self.launches.items() if meta["state"] in {"waiting", "running"}
        }
        actual_unfinished = {row["launch_id"] for row in self.store.unfinished()}
        assert actual_unfinished == expected_unfinished

        # Recorded loads must outlive deleted launches/runs.
        actual_loads = {(row["asset"], row["partition_key"]) for row in self.store.loads()}
        assert self.loads_seen <= actual_loads

        for lid, meta in self.launches.items():
            row = self.store.launch(lid)
            assert row is not None
            assert row["state"] == meta["state"]
            assert row["starts"] == meta["starts"]


def test_dbos_store_lifecycle_stateful_machine(tmp_path: Path) -> None:
    """Exercise arbitrary DBOS launch/run/cancel/load/delete sequences on real SQLite."""
    run_number = 0

    def factory() -> DbosStoreLifecycleMachine:
        nonlocal run_number
        run_number += 1
        db_dir = tmp_path / f"db-{run_number}"
        if db_dir.exists():
            shutil.rmtree(db_dir)
        db_dir.mkdir(parents=True)
        return DbosStoreLifecycleMachine(db_dir / "dbos.sqlite")

    examples = 30 if settings.default.max_examples <= 100 else settings.default.max_examples
    run_state_machine_as_test(
        factory,
        settings=settings(max_examples=examples, stateful_step_count=15),
    )
