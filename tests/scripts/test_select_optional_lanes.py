"""Pull requests run only the optional jobs their changes can break."""

import importlib.util
import json
import subprocess
import sys
from pathlib import Path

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
        ({LANES.LIVE_WORKFLOW}, ["phlo-postgrest"]),
        ({"scripts/select_optional_lanes.py"}, ["phlo-postgrest"]),
        (
            {LANES.LIVE_WORKFLOW, "packages/phlo-gcs/tests/test_live_gcs.py"},
            ["phlo-gcs"],
        ),
    ],
)
def test_a_changed_live_test_runs_its_own_package(paths, expected) -> None:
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


def test_nightly_still_runs_both_lanes_in_full() -> None:
    workflows = ROOT / ".github/workflows"
    nightly = yaml.safe_load((workflows / "nightly.yml").read_text())["jobs"]
    for name in ("live-packages", "wap-matrix"):
        assert nightly[name]["uses"] == f"./.github/workflows/{name}.yml"
        assert name in nightly["nightly-status"]["needs"]
        steps = yaml.safe_load((workflows / f"{name}.yml").read_text())["jobs"]["select"]["steps"]
        assert (
            steps[-1]["env"]["BASE"]
            == "${{ github.event_name == 'pull_request' && 'HEAD^1' || '' }}"
        )
