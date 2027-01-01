"""Parsed structural contracts for the container-security workflow lanes.

Each workflow is loaded with ``yaml.safe_load`` and checked semantically:
trigger events, referenced scripts/subcommands resolving on disk, and each
lane's registry/reporting posture. Action SHA pinning is enforced globally by
tests/tooling/test_toolchain_pins.py.
"""

from __future__ import annotations

import ast
import json
import os
import re
import subprocess
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
import yaml

REPO_ROOT = Path(__file__).resolve().parents[2]
WORKFLOW_ROOT = REPO_ROOT / ".github" / "workflows"
SECURITY_SCRIPT = REPO_ROOT / "scripts" / "container_security.py"

_CONTAINER_SECURITY_INVOCATION = re.compile(
    r"container_security\.py\s*(?:\\\n\s*)?([a-z][a-z0-9-]*)"
)


def _load_workflow(name: str) -> dict[str, Any]:
    return yaml.safe_load((WORKFLOW_ROOT / name).read_text(encoding="utf-8"))


def _triggers(workflow: dict[str, Any]) -> dict[str, Any]:
    return workflow.get("on") or workflow.get(True) or {}


def _steps(workflow: dict[str, Any]) -> Iterator[dict[str, Any]]:
    for job in (workflow.get("jobs") or {}).values():
        if not isinstance(job, dict):
            continue
        for step in job.get("steps") or []:
            if isinstance(step, dict):
                yield step


def _run_scripts(workflow: dict[str, Any]) -> list[str]:
    return [step["run"] for step in _steps(workflow) if isinstance(step.get("run"), str)]


def _script_subcommands() -> set[str]:
    """Collect every argparse subcommand registered by scripts/container_security.py."""
    tree = ast.parse(SECURITY_SCRIPT.read_text(encoding="utf-8"))
    names: set[str] = set()
    for node in ast.walk(tree):
        if (
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Attribute)
            and node.func.attr == "add_parser"
            and node.args
            and isinstance(node.args[0], ast.Constant)
            and isinstance(node.args[0].value, str)
        ):
            names.add(node.args[0].value)
    return names


def _referenced_subcommands(scripts: list[str]) -> set[str]:
    referenced: set[str] = set()
    for script in scripts:
        referenced.update(_CONTAINER_SECURITY_INVOCATION.findall(script))
    return referenced


def test_container_security_lanes_reference_real_subcommands_and_registry() -> None:
    security = _load_workflow("container-security.yml")
    rescan = _load_workflow("container-rescan.yml")
    assert set(_triggers(security)) == {"workflow_call", "workflow_dispatch"}
    assert set(_triggers(rescan)) == {"schedule", "workflow_dispatch"}

    subcommands = _script_subcommands()
    security_commands = _referenced_subcommands(_run_scripts(security))
    assert security_commands <= subcommands
    assert {"validate-waivers", "render-waivers", "affected-images"} <= security_commands
    assert _referenced_subcommands(_run_scripts(rescan)) == {"apply-policy", "validate-waivers"}

    registries = {
        step["with"]["registry"]
        for step in _steps(rescan)
        if str(step.get("uses", "")).startswith("docker/login-action")
    }
    assert registries == {"ghcr.io"}


@pytest.mark.parametrize("state", ["published", "untagged", "registry-failure", "bad-digest"])
def test_rescan_selects_the_newest_versioned_minio_image(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, state: str
) -> None:
    script = next(
        step["run"]
        for step in _steps(_load_workflow("container-rescan.yml"))
        if step.get("id") == "image"
    )
    newest = "invalid-digest" if state == "bad-digest" else "sha256:" + "b" * 64
    pages = [
        [_minio_version("sha256:" + "d" * 64, "2026-10-07", "0.29.0")],
        [
            _minio_version(newest, "2026-10-08", "0.29.1"),
            _minio_version("sha256:" + "c" * 64, "2026-10-09", "sha-abc"),
        ],
    ]
    if state == "untagged":
        pages = [[_minio_version("sha256:" + "c" * 64, "2026-10-09")]]
    output = tmp_path / "output"
    monkeypatch.setenv("GITHUB_OUTPUT", str(output))
    monkeypatch.setenv("VERSIONS", json.dumps(pages))
    monkeypatch.setenv("API_STATUS", "1" if state == "registry-failure" else "0")
    result = subprocess.run(
        ["bash", "-c", 'gh() { printf "%s\\n" "$VERSIONS"; return "$API_STATUS"; }\n' + script],
        cwd=tmp_path,
        capture_output=True,
        text=True,
        check=False,
    )
    if state == "published":
        assert result.returncode == 0, result.stderr
        assert output.read_text() == f"reference=ghcr.io/phlohouse/phlo-minio:0.29.1@{newest}\n"
    else:
        assert result.returncode != 0
        assert not output.exists()


def _minio_version(digest: str, day: str, *tags: str) -> dict[str, object]:
    return {
        "name": digest,
        "created_at": f"{day}T10:00:00Z",
        "metadata": {"container": {"tags": list(tags)}},
    }


def test_rescan_scans_and_judges_the_selected_image_even_when_its_signature_fails() -> None:
    steps = {
        step["name"]: step
        for step in _steps(_load_workflow("container-rescan.yml"))
        if "name" in step
    }
    signature = steps["Verify the image signature"]
    scan = steps["Rescan the image with fresh Trivy data"]
    assert "workflows/publish-minio.yml@refs/heads/main" in signature["run"]
    assert scan["if"] == "${{ !cancelled() && steps.image.outcome == 'success' }}"
    for step in (signature, scan):
        assert step["env"]["IMAGE"] == "${{ steps.image.outputs.reference }}"
        assert '"$IMAGE"' in step["run"]


def test_rescan_fails_on_an_expired_waiver_whatever_the_scan_says() -> None:
    step = next(
        step
        for step in _steps(_load_workflow("container-rescan.yml"))
        if step.get("name") == "Fail on expired waivers"
    )
    assert step["if"] == "${{ !cancelled() }}"
    assert "validate-waivers" in step["run"]
    assert "--structural-only" not in step["run"]


def test_upstream_updates_compare_only_renovate_candidates() -> None:
    workflow = _load_workflow("upstream-image-updates.yml")
    assert set(_triggers(workflow)) == {"pull_request"}
    assert workflow["permissions"] == {"contents": "read"}
    publisher = workflow["jobs"]["publish-candidate-comparison"]
    assert publisher["permissions"] == {"actions": "read", "pull-requests": "write"}
    used = _referenced_subcommands(_run_scripts(workflow))
    assert used == {"write-upstream-candidates", "compare-upstream-candidates"}
    assert used <= _script_subcommands()
    assert all("continue-on-error" not in step for step in _steps(workflow))


def test_renovate_reports_vulnerabilities_without_github_alerts() -> None:
    config = json.loads((REPO_ROOT / ".github/renovate.json").read_text(encoding="utf-8"))
    assert config["osvVulnerabilityAlerts"] is True
    assert config["vulnerabilityAlerts"]["enabled"] is True
    assert config["lockFileMaintenance"]["enabled"] is True


def test_zizmor_audits_workflows_on_pull_requests_and_before_a_release() -> None:
    assert set(_triggers(_load_workflow("security.yml"))) == {"workflow_dispatch", "workflow_call"}
    for steps in (
        _steps(_load_workflow("security.yml")),
        _load_workflow("ci.yml")["jobs"]["python-quality"]["steps"],
    ):
        assert sum(step.get("run") == "make zizmor" for step in steps) == 1
    makefile = (REPO_ROOT / "Makefile").read_text(encoding="utf-8")
    assert re.search(r"(?m)^zizmor\s*:", makefile)


def test_renovate_config_workflow_validates_the_repository_config() -> None:
    workflow = _load_workflow("renovate-config.yml")
    triggers = _triggers(workflow)

    assert {"pull_request", "workflow_dispatch"} <= set(triggers)
    assert ".github/renovate.json" in triggers["pull_request"]["paths"]
    assert workflow["permissions"] == {"contents": "read"}

    config_path = REPO_ROOT / ".github/renovate.json"
    assert config_path.is_file()

    validator_runs = [s for s in _run_scripts(workflow) if "renovate-config-validator" in s]
    assert len(validator_runs) == 1
    assert config_path.relative_to(REPO_ROOT).as_posix() in validator_runs[0]


def test_minio_plugin_validation_cannot_bypass_qualified_publication() -> None:
    workflow = _load_workflow("publish-minio-plugin.yml")
    assert set(_triggers(workflow)) == {"workflow_dispatch"}
    assert _triggers(workflow)["workflow_dispatch"] is None
    assert "phlo-retail-files" not in str(workflow)
    assert workflow["permissions"] == {}
    build = workflow["jobs"]["build"]
    assert "github.ref == 'refs/heads/main'" in build["if"]
    assert "github.repository == 'phlohouse/phlo'" in build["if"]
    build_scripts = "\n".join(step.get("run", "") for step in build["steps"])
    assert "-p scripts.ci_required" in build_scripts
    assert "test_minio_migration.py -m integration" in build_scripts
    assert "uv build packages/phlo-minio --out-dir dist" in build_scripts
    assert "uv pip install" in build_scripts
    assert "secrets.PYPI_API_TOKEN" not in str(build)
    upload = next(
        step for step in build["steps"] if "actions/upload-artifact@" in step.get("uses", "")
    )
    assert upload["with"]["name"] == "minio-plugin-distributions"
    assert set(workflow["jobs"]) == {"build"}
    assert "uv publish" not in str(workflow)
    assert "id-token" not in str(workflow)


@pytest.mark.parametrize(
    "workflow",
    ["build-service-images.yml", "container-rescan.yml", "upstream-image-updates.yml"],
)
def test_image_scans_survive_a_dropped_connection(workflow: str) -> None:
    scans = [
        command
        for script in _run_scripts(_load_workflow(workflow))
        for command in script.replace("\\\n", " ").splitlines()
        if "docker run" in command and "aquasecurity/trivy@" in command
    ]
    assert scans
    assert all("scripts/retry.sh docker run" in scan for scan in scans)


@pytest.mark.parametrize(("failures", "status", "attempts"), [(0, 0, 1), (2, 0, 3), (3, 7, 3)])
def test_retry_script_gives_up_with_the_commands_own_status(
    tmp_path: Path, failures: int, status: int, attempts: int
) -> None:
    calls = tmp_path / "calls"
    command = f'echo x >> "{calls}"; [ "$(wc -l < "{calls}")" -gt {failures} ] || exit 7'
    result = subprocess.run(
        [str(REPO_ROOT / "scripts/retry.sh"), "bash", "-c", command],
        env={**os.environ, "RETRY_DELAY_SECONDS": "0"},
        check=False,
    )
    assert result.returncode == status
    assert calls.read_text().count("x") == attempts
