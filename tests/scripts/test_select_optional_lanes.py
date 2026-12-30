"""Pull requests run only the optional jobs their changes can break."""

import importlib.util
import json
import re
import subprocess
import sys
import tomllib
from pathlib import Path
from types import SimpleNamespace

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "scripts/select_optional_lanes.py"
SPEC = importlib.util.spec_from_file_location("select_optional_lanes", SCRIPT)
assert SPEC and SPEC.loader
LANES = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(LANES)

DAGSTER = {"orchestrator": "dagster", "secure": False}
AIRFLOW = {"orchestrator": "airflow", "secure": False}
DBOS = {"orchestrator": "dbos", "secure": False}
DAGSTER_TLS = {"orchestrator": "dagster", "secure": True}


def test_without_a_base_every_job_runs() -> None:
    """Nightly and manual runs keep the whole proof."""

    def run(lane: str) -> list:
        return json.loads(subprocess.check_output([sys.executable, SCRIPT, lane], text=True))

    with_live_tests = {
        path.parts[-3]
        for path in ROOT.glob("packages/*/tests/*.py")
        if "pytest.mark.live" in path.read_text(encoding="utf-8")
    }
    assert with_live_tests
    assert set(run("live")) == with_live_tests
    assert run("wap") == [DAGSTER, AIRFLOW, DBOS, DAGSTER_TLS]


@pytest.mark.parametrize(
    "paths,expected",
    [
        (
            {
                "packages/phlo-hasura/tests/test_live_hasura.py",
                "packages/phlo-hasura/src/phlo_hasura/service.yaml",
            },
            ["phlo-hasura"],
        ),
        ({"packages/phlo-removed/tests/test_live_removed.py"}, []),
        ({"packages/phlo-files/src/phlo_files/source.py"}, ["phlo-files"]),
        ({"packages/phlo-files/README.md", "packages/phlo-duckdb/src/phlo_duckdb/x.py"}, []),
        # An agent reads the lakehouse through the API.
        ({"packages/phlo-api/src/phlo_api/api/v1_query.py"}, ["phlo-mcp"]),
        ({LANES.LIVE_WORKFLOW}, ["phlo-postgrest"]),
        ({"scripts/select_optional_lanes.py"}, ["phlo-postgrest"]),
        ({LANES.OPTIONAL_WORKFLOW}, ["phlo-postgrest"]),
        (
            {LANES.LIVE_WORKFLOW, "packages/phlo-gcs/tests/test_live_gcs.py"},
            ["phlo-gcs"],
        ),
    ],
)
def test_changed_code_or_a_changed_live_test_runs_the_package(paths, expected) -> None:
    assert LANES.live_packages(paths) == expected


def test_a_changed_live_harness_runs_every_package() -> None:
    harness = {"packages/phlo-testing/src/phlo_testing/live.py"}
    assert LANES.live_packages(harness) == LANES.live_packages(None)


@pytest.mark.parametrize(
    "paths,expected",
    [
        ({"src/phlo/orchestrators/wap/manifest.py"}, [DAGSTER]),
        ({"packages/phlo-dagster/src/phlo_dagster/adapter.py"}, [DAGSTER]),
        ({".github/workflows/wap-matrix.yml"}, [DAGSTER]),
        ({"packages/phlo-airflow/src/phlo_airflow/dags.py", "docs/index.md"}, [AIRFLOW]),
        ({"packages/phlo-dbos/src/phlo_dbos/wap.py"}, [DBOS]),
        (
            {"packages/phlo-airflow/src/phlo_airflow/wap.py", "src/phlo/wap_discard.py"},
            [DAGSTER, AIRFLOW],
        ),
    ],
)
def test_wap_runs_the_orchestrator_that_changed(paths, expected) -> None:
    assert LANES.wap_matrix(paths) == expected


def test_scheduled_runs_still_run_both_lanes_in_full() -> None:
    workflows = ROOT / ".github/workflows"
    for schedule, status, name in (
        ("nightly", "nightly-status", "live-packages"),
        ("weekly", "report", "wap-matrix"),
    ):
        jobs = yaml.safe_load((workflows / f"{schedule}.yml").read_text())["jobs"]
        assert jobs[name]["uses"] == f"./.github/workflows/{name}.yml"
        assert name in jobs[status]["needs"]
        steps = yaml.safe_load((workflows / f"{name}.yml").read_text())["jobs"]["select"]["steps"]
        assert steps[-1]["env"]["BASE"] == "${{ inputs.base }}"
        assert "with" not in jobs[name]


def test_the_weekly_lanes_run_before_a_release_and_not_after_a_merge() -> None:
    paths = {"docs/learn/meta.json", "src/phlo/orchestrators/wap/manifest.py"}
    assert set(LANES.WEEKLY_LANES) <= set(LANES.optional_lanes(paths))
    assert not set(LANES.WEEKLY_LANES) & set(LANES.optional_lanes(paths, LANES.MERGE_PATHS))
    release = yaml.safe_load((WORKFLOWS / "release-promotion.yml").read_text())["jobs"]
    weekly = yaml.safe_load((WORKFLOWS / "weekly.yml").read_text())
    assert weekly[True]["schedule"]
    for lane in LANES.WEEKLY_LANES:
        for jobs in (release, weekly["jobs"]):
            assert jobs[lane]["uses"] == f"./.github/workflows/{lane}.yml"
        # Nothing is published until they pass, on the commit that the release was made from.
        assert lane in release["tag"]["needs"]
        assert release[lane]["with"] == {"ref": "${{ needs.select.outputs.parent }}"}
        called = yaml.safe_load((WORKFLOWS / f"{lane}.yml").read_text())["jobs"]
        checkouts = [
            step["with"]["ref"]
            for job in called.values()
            for step in job["steps"]
            if step.get("uses", "").startswith("actions/checkout@")
        ]
        assert checkouts and set(checkouts) == {"${{ inputs.ref }}"}


@pytest.mark.parametrize(
    "path,builds",
    [
        ("packages/phlo-superset/src/phlo_superset/Dockerfile", True),
        ("packages/phlo-trino/src/phlo_trino/service.yaml", True),
        (".github/workflows/build-service-images.yml", True),
        ("scripts/release_observatory_acceptance.py", False),
        ("src/phlo/upgrade/plan.py", False),
        ("registry/support/v1.json", False),
    ],
)
def test_a_merge_builds_images_only_when_an_image_changed(path, builds) -> None:
    assert ("release-build" in LANES.optional_lanes({path}, LANES.MERGE_PATHS)) is builds
    # The label on a pull request still runs the whole release build.
    assert "release-build" in LANES.optional_lanes({path})


WORKFLOWS = ROOT / ".github/workflows"


@pytest.mark.parametrize(
    "paths,expected",
    [
        ({"docs/index.md"}, []),
        ({"src/phlo/cli/main.py"}, ["coverage", "provider-artifacts"]),
        (
            {"src/phlo/orchestrators/wap/deep/er/manifest.py"},
            ["coverage", "provider-artifacts", "wap-matrix"],
        ),
        (
            {"packages/phlo-dagster/src/phlo_dagster/wap_runs.py"},
            ["coverage", "wap-matrix"],
        ),
        ({"packages/phlo-dagster/src/phlo_dagster/deeper/wap_runs.py"}, ["coverage"]),
        (
            {"packages/phlo-hasura/tests/test_live_hasura.py"},
            ["coverage", "live-packages"],
        ),
        ({"packages/phlo-api/src/phlo_api/errors.py"}, ["coverage", "live-packages"]),
        (
            {"scripts/run_golden_path.py"},
            ["coverage", "ducklake-stack", "release-build"],
        ),
        ({"docs/learn/load-the-shop.md", "docs/index.md"}, ["course"]),
        ({"docs/learn/meta.json"}, ["course"]),
        ({"packages/phlo-observatory/setup.py"}, ["provider-artifacts", "course"]),
        (
            {"packages/phlo-observatory/src/phlo_observatory/src/lib/marks.ts"},
            ["coverage", "course"],
        ),
        (
            {"packages/phlo-observatory/src/phlo_observatory/src/components/query/answer.tsx"},
            ["coverage", "course", "ducklake-stack"],
        ),
        (
            {"src/phlo/backup/plan.py", "packages/phlo-duckdb/README.md"},
            ["coverage", "provider-artifacts", "ducklake-stack", "transform-stack"],
        ),
    ],
)
def test_a_change_starts_only_the_lanes_it_can_break(paths, expected) -> None:
    assert LANES.optional_lanes(paths) == expected


def test_optional_lanes_wait_for_the_required_checks() -> None:
    """Every lane is wired to its selection, and none takes a runner early."""
    jobs = yaml.safe_load((WORKFLOWS / "optional-checks.yml").read_text())["jobs"]
    assert set(jobs) == {"select", "wait", *LANES.LANE_PATHS, "report", "merge-repair"}
    assert "wait_for_required_check.py" in jobs["wait"]["steps"][-1]["run"]
    scheduled_uses = {
        job.get("uses")
        for name in ("nightly.yml", "weekly.yml")
        for job in yaml.safe_load((WORKFLOWS / name).read_text())["jobs"].values()
    }
    for lane in LANES.LANE_PATHS:
        assert jobs[lane]["needs"][:2] == ["select", "wait"]
        assert " ".join(jobs[lane]["if"].split()) == (
            "${{ !cancelled() && needs.wait.result == 'success' && "
            f"contains(fromJSON(needs.select.outputs.lanes), '{lane}') }}}}"
        )
        assert jobs[lane]["uses"] == f"./.github/workflows/{lane}.yml"
        # The release build runs every night in Release Rehearsal.
        assert jobs[lane]["uses"] in scheduled_uses or lane == "release-build"
        triggers = yaml.safe_load((WORKFLOWS / f"{lane}.yml").read_text())[True]
        assert "pull_request" not in triggers
        assert lane in LANES.optional_lanes({f".github/workflows/{lane}.yml"})


def test_optional_lanes_leave_runners_for_the_next_pull_request() -> None:
    """The lanes run in rounds: each waits for all of the round before it."""
    jobs = yaml.safe_load((WORKFLOWS / "optional-checks.yml").read_text())["jobs"]
    rounds: dict[tuple[str, ...], set[str]] = {}
    for lane in LANES.LANE_PATHS:
        rounds.setdefault(tuple(jobs[lane]["needs"][2:]), set()).add(lane)
    before: tuple[str, ...] = ()
    for _ in range(5):
        before = tuple(sorted(rounds.pop(before)))
        assert len(before) <= 3
    assert not rounds


def test_rehearsal_starts_for_every_local_action_a_release_uses() -> None:
    used = {
        action
        for name in WORKFLOWS.glob("*.yml")
        if name.name.startswith(("release-", "build-"))
        for action in re.findall(r"uses: \./(\.github/actions/[^\s/]+)", name.read_text())
    }
    assert used
    for action in used:
        assert "release-build" in LANES.optional_lanes({f"{action}/action.yml"}), action
    assert not LANES.optional_lanes({".github/actions/python-workspace/action.yml"})


@pytest.mark.parametrize(
    "path,rehearses",
    [
        ("packages/phlo-nessie/src/phlo_nessie/service.yaml", True),
        ("packages/phlo-trino/src/phlo_trino/audit-service.yaml", True),
        ("packages/phlo-hasura/src/phlo_hasura/service.yaml", False),
        ("packages/phlo-superset/src/phlo_superset/Dockerfile", True),
        ("scripts/release_stage.py", True),
        ("registry/support/v1.json", True),
        (".github/workflows/build-core-services.yml", True),
        ("docs/notes.md", False),
    ],
)
def test_release_machinery_starts_the_release_build(path, rehearses) -> None:
    assert ("release-build" in LANES.optional_lanes({path})) is rehearses


def test_the_release_build_covers_every_default_service() -> None:
    """A package that joins the default install must also start rehearsing its service."""
    extras = tomllib.loads((ROOT / "pyproject.toml").read_text())["project"][
        "optional-dependencies"
    ]
    defaults = {re.split(r"[<>=\[ ]", requirement)[0] for requirement in extras["defaults"]}
    with_services = {path.parts[-4] for path in ROOT.glob("packages/*/src/*/*service.yaml")}
    # Airflow and DBOS are not default services, but the release builds their images.
    assert {f"phlo-{name}" for name in LANES.REHEARSED_SERVICES} == (defaults & with_services) | {
        "phlo-airflow",
        "phlo-dbos",
    }


PASSED = '[{"id": 1, "status": "completed", "conclusion": "success"}]'
RUNNING = '[{"id": 1, "status": "in_progress", "conclusion": null}]'
FAILED_THEN_RERUN = (
    '[{"id": 1, "status": "completed", "conclusion": "success"},'
    ' {"id": 2, "status": "completed", "conclusion": "failure"}]'
)
UNFINISHED_RERUN = (
    '[{"id": 1, "status": "completed", "conclusion": "failure"},'
    ' {"id": 2, "status": "queued", "conclusion": null}]'
)


IDLE = [0]


@pytest.mark.parametrize(
    "checks,running,seconds,code,message",
    [
        (["[]", RUNNING, PASSED], IDLE, 90, 0, "No required checks are running"),
        # The merge queue's run, or another pull request's, appears and then finishes.
        ([PASSED], [0, 1, 1, 0], 105, 0, "No required checks are running"),
        ([PASSED], [1], 120, 0, "::warning::"),
        ([PASSED], [None], 120, 0, "::warning::"),
        ([RUNNING, FAILED_THEN_RERUN], IDLE, 15, 1, "::error::"),
        ([UNFINISHED_RERUN, None], IDLE, 120, 0, "::warning::"),
    ],
    ids=[
        "passed",
        "merge-queue-first",
        "always-busy",
        "runs-unreachable",
        "newest-failed",
        "unfinished-then-unreachable",
    ],
)
def test_optional_lanes_start_once_no_required_check_needs_a_runner(
    monkeypatch, capsys, checks, running, seconds, code, message
) -> None:
    spec = importlib.util.spec_from_file_location(
        "wait_for_required_check", ROOT / "scripts/wait_for_required_check.py"
    )
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    clock = [0.0]
    left = {"check-runs": list(checks), "in_progress": list(running)}

    def run(command, **_kwargs):
        if "status=queued" in command:
            return subprocess.CompletedProcess(command, 0, '{"total_count": 0}', "")
        kind = "check-runs" if command[4].endswith("check-runs") else "in_progress"
        answer = left[kind].pop(0) if len(left[kind]) > 1 else left[kind][0]
        if answer is None:
            return subprocess.CompletedProcess(command, 1, "", "502")
        name = "check_runs" if kind == "check-runs" else "total_count"
        return subprocess.CompletedProcess(command, 0, f'{{"{name}": {answer}}}', "")

    def sleep(seconds: float) -> None:
        clock[0] += seconds

    monkeypatch.setenv("GITHUB_REPOSITORY", "phlohouse/phlo")
    monkeypatch.setattr(module, "subprocess", SimpleNamespace(run=run))
    monkeypatch.setattr(module, "time", SimpleNamespace(monotonic=lambda: clock[0], sleep=sleep))
    monkeypatch.setattr(sys, "argv", ["wait", "a" * 40, "--timeout", "2", "--interval", "15"])
    assert module.main() == code
    assert clock[0] == seconds
    assert message in capsys.readouterr().out


def test_a_release_is_waited_for_however_long_it_takes(monkeypatch, capsys) -> None:
    spec = importlib.util.spec_from_file_location(
        "wait_for_required_check", ROOT / "scripts/wait_for_required_check.py"
    )
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    slept: list[float] = []
    # Two hours of publishing, one look that GitHub doesn't answer, then the end.
    answers = ['{"total_count": 1}'] * 360 + [None, '{"total_count": 0}', '{"total_count": 0}']

    def run(command, **_kwargs):
        assert "actions/workflows/release-promotion.yml/runs" in command[4]
        answer = answers.pop(0)
        return subprocess.CompletedProcess(command, int(answer is None), answer or "", "502")

    monkeypatch.setenv("GITHUB_REPOSITORY", "phlohouse/phlo")
    monkeypatch.setattr(module, "subprocess", SimpleNamespace(run=run))
    monkeypatch.setattr(
        module, "time", SimpleNamespace(monotonic=lambda: sum(slept), sleep=slept.append)
    )
    monkeypatch.setattr(sys, "argv", ["wait", "--release"])
    assert module.main() == 0
    assert (len(slept), answers) == (361, [])
    assert "No release is running" in capsys.readouterr().out
    steps = yaml.safe_load((WORKFLOWS / "optional-checks.yml").read_text())["jobs"]["wait"]["steps"]
    assert steps[1]["if"] == "github.event_name == 'push'"
    assert steps[1]["run"].endswith("wait_for_required_check.py --release")


def test_waiting_jobs_may_read_checks_and_runs() -> None:
    """Without either permission GitHub refuses, and every wait would last its full hour."""
    for name, job in (("optional-checks.yml", "wait"), ("release-rehearsal.yml", "select")):
        permissions = yaml.safe_load((WORKFLOWS / name).read_text())["jobs"][job]["permissions"]
        assert permissions["checks"] == permissions["actions"] == "read"
    assert (WORKFLOWS / "pr.yml").exists()


def test_each_lane_compares_with_the_commit_where_it_last_passed(monkeypatch) -> None:
    changed = {
        "old": {"scripts/lived_in_project.py", "docs/learn/meta.json"},
        "new": {"docs/index.md"},
    }
    monkeypatch.setattr(LANES, "changed_paths", changed.__getitem__)
    bases = dict.fromkeys(LANES.LANE_PATHS, "old")
    assert LANES.lanes_since(bases) == ["coverage", "lived-in-project"]
    assert LANES.lanes_since(bases | {"lived-in-project": "new"}) == ["coverage"]
    assert LANES.lanes_since(dict.fromkeys(LANES.LANE_PATHS, "new")) == []
