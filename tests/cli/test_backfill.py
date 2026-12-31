"""``phlo backfill`` over an orchestrator that builds several days in one launch."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from click.testing import CliRunner

from phlo.cli.backfill import STATE_FILE, Backfill, backfill_command, still_to_build
from phlo.orchestrators import partition_keys

DAYS = ["2025-03-03", "2025-03-04", "2025-03-05"]


class _Orchestrator:
    def __init__(self) -> None:
        self.asked: list[Backfill] = []
        self.failing: set[str | None] = set()
        self.stops: BaseException | None = None

    def build(self, request: Backfill, runs: list[tuple[str | None, bool]]) -> int:
        self.asked.append(request)
        if request.dry_run:
            return 0
        if self.stops is not None:
            runs.append((request.partitions[0], True))
            raise self.stops
        outcomes = [(day, day not in self.failing) for day in [*request.partitions, None]]
        runs += outcomes
        return 0 if all(ok for _, ok in outcomes) else 1


@pytest.fixture
def orchestrator() -> _Orchestrator:
    return _Orchestrator()


@pytest.fixture
def run(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, orchestrator: _Orchestrator):
    (tmp_path / "phlo.yaml").write_text("name: shop\n", encoding="utf-8")
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("PHLO_PROJECT_PATH", str(tmp_path))
    command = backfill_command(orchestrator.build)
    return lambda *arguments: CliRunner().invoke(command, list(arguments))


def test_a_range_builds_its_days_in_one_launch(run, orchestrator, tmp_path: Path) -> None:
    result = run("dlt_orders", "--start-date", DAYS[0], "--end-date", DAYS[-1])

    assert result.exit_code == 0, result.output
    assert [request.partitions for request in orchestrator.asked] == [DAYS]
    assert not (tmp_path / STATE_FILE).exists()


def test_a_range_without_an_end_runs_to_the_latest_complete_day(
    run, orchestrator, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(partition_keys, "last_daily_partition_key", lambda: DAYS[-1])

    assert run("--select", "dlt_orders+", "--start-date", DAYS[1]).exit_code == 0
    assert (orchestrator.asked[0].selection, orchestrator.asked[0].partitions) == (
        "dlt_orders+",
        DAYS[1:],
    )


def test_resume_builds_only_the_days_that_failed(run, orchestrator, tmp_path: Path) -> None:
    orchestrator.failing = {DAYS[1]}
    result = run("dlt_orders", "--partitions", ", ".join(DAYS))

    assert result.exit_code == 1
    assert "1 of 3 day(s) are still to build" in result.output
    assert json.loads((tmp_path / STATE_FILE).read_text())["remaining_partitions"] == [DAYS[1]]

    orchestrator.failing = set()
    assert run("--resume").exit_code == 0
    assert orchestrator.asked[-1].partitions == [DAYS[1]]
    first, again = orchestrator.asked
    assert again.tags == first.tags  # Observatory shows both as one load.
    assert first.tags["phlo/backfill_size"] == "3"
    assert run("--resume").exit_code == 1  # nothing is left


def test_a_backfill_that_was_stopped_keeps_what_it_built(run, orchestrator, tmp_path: Path) -> None:
    orchestrator.stops = KeyboardInterrupt()

    assert run("dlt_orders", "--partitions", ",".join(DAYS)).exit_code == 130
    assert json.loads((tmp_path / STATE_FILE).read_text())["remaining_partitions"] == DAYS[1:]


def test_a_dry_run_leaves_the_last_backfill_alone(run, orchestrator, tmp_path: Path) -> None:
    orchestrator.failing = {DAYS[1]}
    run("dlt_orders", "--partitions", ",".join(DAYS))
    before = (tmp_path / STATE_FILE).read_text()

    assert run("dlt_customers", "--partitions", DAYS[0], "--dry-run").exit_code == 0
    assert run("--resume", "--dry-run").exit_code == 0
    assert (tmp_path / STATE_FILE).read_text() == before


@pytest.mark.parametrize(
    "arguments",
    [
        ("dlt_orders",),
        ("--start-date", DAYS[0]),
        ("dlt_orders", "--partitions", DAYS[0], "--start-date", DAYS[0]),
        ("dlt_orders", "--start-date", DAYS[1], "--end-date", DAYS[0]),
        ("dlt_orders", "--resume"),
    ],
)
def test_unclear_requests_are_refused(run, orchestrator, arguments: tuple[str, ...]) -> None:
    assert run(*arguments).exit_code == 2
    assert orchestrator.asked == []


def test_models_that_failed_after_every_day_loaded_are_built_again() -> None:
    assert still_to_build(DAYS, [*((day, True) for day in DAYS), (None, False)]) == [DAYS[-1]]
    assert still_to_build(DAYS, [(DAYS[0], True), (DAYS[0], False)]) == DAYS


def test_days_are_read_at_once_where_the_orchestrator_can(
    run, orchestrator, tmp_path: Path
) -> None:
    refused = run("dlt_orders", "--partitions", DAYS[0], "--parallel", "4")
    assert refused.exit_code == 2 and not orchestrator.asked

    able = backfill_command(orchestrator.build, fetches_ahead=True)
    orchestrator.failing = {DAYS[1]}
    CliRunner().invoke(able, ["dlt_orders", "--partitions", ",".join(DAYS), "--parallel", "4"])
    CliRunner().invoke(able, ["--resume"])
    CliRunner().invoke(able, ["--resume", "--parallel", "2"])
    CliRunner().invoke(able, ["dlt_orders", "--partitions", DAYS[0]])
    assert [request.parallel for request in orchestrator.asked] == [4, 4, 2, 1]


def test_a_backfill_saved_without_a_number_of_days_goes_on_one_by_one(
    run, orchestrator, tmp_path: Path
) -> None:
    state = {"asset_name": "dlt_orders", "remaining_partitions": [DAYS[0]], "tags": {}}
    path = tmp_path / STATE_FILE
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(state), encoding="utf-8")
    assert run("--resume").exit_code == 0
    assert [request.parallel for request in orchestrator.asked] == [1]
