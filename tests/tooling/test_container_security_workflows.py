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


def test_container_security_and_rescan_lanes_reference_real_inputs_and_registry() -> None:
    security = _load_workflow("container-security.yml")
    rescan = _load_workflow("container-rescan.yml")

    security_triggers = _triggers(security)
    assert {"workflow_call", "workflow_dispatch", "schedule"} <= set(security_triggers)
    assert "pull_request" not in security_triggers
    assert (REPO_ROOT / "packages").is_dir()
    assert (REPO_ROOT / "security").is_dir()
    for name in (
        "scripts/container_security.py",
        "scripts/generated_image_matrix.py",
        "pyproject.toml",
        "uv.lock",
    ):
        assert (REPO_ROOT / name).is_file()

    rescan_triggers = _triggers(rescan)
    assert {"schedule", "workflow_dispatch"} <= set(rescan_triggers)

    subcommands = _script_subcommands()
    security_commands = _referenced_subcommands(_run_scripts(security))
    rescan_commands = _referenced_subcommands(_run_scripts(rescan))
    assert security_commands <= subcommands
    assert {"validate-waivers", "render-waivers", "affected-images"} <= security_commands
    assert rescan_commands <= subcommands
    assert {
        "validate-waivers",
        "published-fleet",
        "assemble-rescan-manifest",
        "apply-policy",
    } <= rescan_commands

    registries = {
        step["with"]["registry"]
        for step in _steps(rescan)
        if str(step.get("uses", "")).startswith("docker/login-action")
        and "registry" in (step.get("with") or {})
    }
    assert registries == {"ghcr.io"}
    rescan_scripts = "\n".join(_run_scripts(rescan))
    assert "imagetools inspect" in rescan_scripts
    assert '"$image@$digest"' in rescan_scripts


def test_rescan_uses_released_inventory_but_current_scan_policy() -> None:
    workflow = _load_workflow("container-rescan.yml")
    steps = list(_steps(workflow))
    release = next(step for step in steps if step.get("id") == "release")
    assert 'gh api --paginate --slurp "repos/$GH_REPO/releases?per_page=100"' in release["run"]
    assert release["env"]["GH_REPO"] == "${{ github.repository }}"
    checkouts = [step for step in steps if str(step.get("uses", "")).startswith("actions/checkout")]
    assert len(checkouts) == 2
    assert checkouts[0]["with"] == {"persist-credentials": False}
    assert checkouts[1]["with"] == {
        "ref": "${{ steps.release.outputs.tag }}",
        "path": "released",
        "persist-credentials": False,
    }
    scripts = "\n".join(_run_scripts(workflow)).replace("\\\n", " ")
    for command in ("published-fleet", "assemble-rescan-manifest"):
        assert re.search(
            rf"python released/scripts/container_security\.py\s+{command} --root released",
            scripts,
        )
    for command in ("validate-waivers", "apply-policy"):
        assert re.search(rf"python scripts/container_security\.py\s+{command}", scripts)


def test_rescan_selects_latest_stable_release_across_pages(tmp_path, monkeypatch) -> None:
    workflow = _load_workflow("container-rescan.yml")
    release = next(step for step in _steps(workflow) if step.get("id") == "release")
    pages = [
        [
            {"tag_name": "gh-attach-assets", "published_at": "2026-10-24T00:00:00Z"},
            {"tag_name": "v2.0.0", "published_at": "2026-10-23T00:00:00Z", "draft": True},
            {"tag_name": "v1.9.0", "published_at": "2026-10-22T00:00:00Z", "prerelease": True},
        ],
        [
            {"tag_name": "v1.7.0", "published_at": "2026-10-19T00:00:00Z"},
            {"tag_name": "v1.8.2", "published_at": "2026-10-21T00:00:00Z"},
            {"tag_name": "v1.8.1", "published_at": "2026-10-20T00:00:00Z"},
        ],
    ]
    for page in pages:
        for item in page:
            item.setdefault("draft", False)
            item.setdefault("prerelease", False)
    monkeypatch.setenv("TEST_RELEASES", json.dumps(pages))
    monkeypatch.setenv("GH_REPO", "phlohouse/phlo")
    output = tmp_path / "output"
    monkeypatch.setenv("GITHUB_OUTPUT", str(output))
    result = subprocess.run(
        ["bash", "-c", 'gh() { printf "%s\\n" "$TEST_RELEASES"; }\n' + release["run"]],
        cwd=tmp_path,
        capture_output=True,
        text=True,
    )
    assert result.returncode == 0, result.stderr
    assert output.read_text() == "tag=v1.8.2\n"


@pytest.mark.parametrize(
    ("tag", "api_status", "accepted"),
    [
        ("v8.3.7", 0, True),
        ("gh-attach-assets", 0, False),
        ("v8.3.7-rc.1", 0, False),
        ("../../main", 0, False),
        ("v8.3.7\ntag=main", 0, False),
        ("v8.3.7", 1, False),
    ],
)
def test_rescan_release_selection_rejects_invalid_tags_and_api_failure(
    tag: str,
    api_status: int,
    accepted: bool,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    workflow = _load_workflow("container-rescan.yml")
    release = next(step for step in _steps(workflow) if step.get("id") == "release")
    output = tmp_path / "output"
    monkeypatch.setenv("GITHUB_OUTPUT", str(output))
    monkeypatch.setenv("GH_REPO", "phlohouse/phlo")
    monkeypatch.setenv(
        "TEST_RELEASES",
        json.dumps([[{"tag_name": tag, "draft": False, "prerelease": False}]]),
    )
    monkeypatch.setenv("TEST_API_STATUS", str(api_status))
    result = subprocess.run(
        [
            "bash",
            "-c",
            'gh() { printf "%s\\n" "$TEST_RELEASES"; return "$TEST_API_STATUS"; }\n'
            + release["run"],
        ],
        cwd=tmp_path,
        capture_output=True,
        text=True,
        check=False,
    )
    assert (result.returncode == 0) == accepted, result.stderr
    if accepted:
        assert output.read_text(encoding="utf-8") == f"tag={tag}\n"
    else:
        assert not output.exists()


def test_upstream_visibility_is_report_only_with_resolvable_references() -> None:
    workflow = _load_workflow("upstream-image-visibility.yml")
    triggers = _triggers(workflow)

    assert {"pull_request", "workflow_dispatch", "schedule"} <= set(triggers)
    assert {"opened", "reopened", "synchronize", "labeled"} <= set(
        triggers["pull_request"]["types"]
    )

    assert workflow["permissions"] == {"contents": "read"}
    publisher = workflow["jobs"]["publish-candidate-comparison"]
    assert publisher["permissions"] == {"actions": "read", "pull-requests": "write"}

    used = _referenced_subcommands(_run_scripts(workflow))
    assert used <= _script_subcommands()
    assert {
        "write-upstream-candidates",
        "write-upstream-inventory",
        "compare-upstream-candidates",
        "summarize-upstream-reports",
    } <= used
    assert not used & {"apply-policy", "validate-waivers"}

    uploads = [
        (step.get("with") or {}).get("if-no-files-found")
        for step in _steps(workflow)
        if str(step.get("uses", "")).startswith("actions/upload-artifact")
    ]
    assert uploads
    assert set(uploads) == {"error"}
    assert any("GITHUB_STEP_SUMMARY" in script for script in _run_scripts(workflow))
    assert all("continue-on-error" not in step for step in _steps(workflow))


def test_renovate_config_workflow_validates_the_repository_config() -> None:
    workflow = _load_workflow("renovate-config.yml")
    triggers = _triggers(workflow)

    assert {"pull_request", "workflow_dispatch"} <= set(triggers)
    assert "renovate.json" in triggers["pull_request"]["paths"]
    assert workflow["permissions"] == {"contents": "read"}

    config_path = REPO_ROOT / "renovate.json"
    assert config_path.is_file()

    validator_runs = [s for s in _run_scripts(workflow) if "renovate-config-validator" in s]
    assert len(validator_runs) == 1
    assert config_path.name in validator_runs[0]


def test_zizmor_audit_runs_in_scheduled_security_and_required_quality() -> None:
    security = _load_workflow("security.yml")
    ci = _load_workflow("ci.yml")

    assert "schedule" in _triggers(security)
    hardening_steps = [step for step in _steps(security) if "zizmor" in (step.get("name") or "")]
    assert len(hardening_steps) == 1
    assert hardening_steps[0]["run"] == "make zizmor"

    makefile = (REPO_ROOT / "Makefile").read_text(encoding="utf-8")
    assert re.search(r"(?m)^zizmor\s*:", makefile)

    quality = ci["jobs"]["python-quality"]
    assert sum(step.get("run") == "make zizmor" for step in quality["steps"]) == 1
    pr = _load_workflow("pr.yml")
    assert all(step.get("run") != "make zizmor" for step in pr["jobs"]["security"]["steps"])


@pytest.mark.parametrize("state", ["published", "not-published", "registry-failure", "bad-digest"])
def test_rescan_includes_independent_minio_before_a_phlo_release(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, state: str
) -> None:
    workflow = _load_workflow("container-rescan.yml")
    script = next(
        step["run"]
        for step in _steps(workflow)
        if step.get("name") == "Include the latest independently published MinIO image"
    )
    published = tmp_path / "published/generated-service-images.json"
    published.parent.mkdir()
    old_fleet = [{"image": "ghcr.io/phlohouse/phlo-api:0.17.0", "digest": "sha256:" + "a" * 64}]
    published.write_text(json.dumps(old_fleet))
    versions = [
        {
            "name": "sha256:" + "b" * 64 if state != "bad-digest" else "invalid-digest",
            "created_at": "2026-10-08T10:00:00Z",
            "metadata": {"container": {"tags": ["0.29.1"]}},
        },
        {
            "name": "sha256:" + "c" * 64,
            "created_at": "2026-10-09T10:00:00Z",
            "metadata": {"container": {"tags": []}},
        },
        {
            "name": "sha256:" + "d" * 64,
            "created_at": "2026-10-07T10:00:00Z",
            "metadata": {"container": {"tags": ["0.29.0"]}},
        },
    ]
    (tmp_path / "versions.json").write_text(json.dumps([versions]))
    gh = tmp_path / "gh"
    gh.write_text(
        "#!/bin/bash\n"
        'if [[ "$*" = *"/runs?"* ]]; then\n'
        '  if [[ "$STATE" != not-published ]]; then echo 123; fi\n'
        "  exit 0\nfi\n"
        'if [[ "$STATE" = registry-failure ]]; then exit 1; fi\n'
        'cat "$RUNNER_TEMP/versions.json"\n'
    )
    gh.chmod(0o755)
    monkeypatch.setenv("PATH", f"{tmp_path}:{os.environ['PATH']}")
    monkeypatch.setenv("STATE", state)
    monkeypatch.setenv("RUNNER_TEMP", str(tmp_path))
    monkeypatch.setenv("GH_REPO", "phlohouse/phlo")
    result = subprocess.run(["bash", "-c", script], cwd=tmp_path, capture_output=True, text=True)
    if state in {"registry-failure", "bad-digest"}:
        assert result.returncode != 0
        assert json.loads(published.read_text()) == old_fleet
    elif state == "not-published":
        assert result.returncode == 0, result.stderr
        assert json.loads(published.read_text()) == old_fleet
    else:
        assert result.returncode == 0, result.stderr
        assert json.loads(published.read_text()) == old_fleet + [
            {
                "image": "ghcr.io/phlohouse/phlo-minio:0.29.1",
                "digest": "sha256:" + "b" * 64,
                "services": ["minio", "minio-setup"],
            }
        ]


@pytest.mark.parametrize("unsigned", [["phlo-minio", "phlo-observatory"], []])
def test_rescan_verifies_every_signature_before_failing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, unsigned: list[str]
) -> None:
    workflow = _load_workflow("container-rescan.yml")
    script = next(
        step["run"]
        for step in _steps(workflow)
        if step.get("name") == "Verify signatures for every first-party rescan subject"
    )
    targets = {
        "phlo-api": ("0.18.0", "sha256:" + "a" * 64),
        "phlo-minio": ("0.17.1", "sha256:" + "b" * 64),
        "phlo-observatory": ("0.18.0", "sha256:" + "c" * 64),
    }
    published = tmp_path / "published/generated-service-images.json"
    published.parent.mkdir()
    published.write_text(
        json.dumps(
            [
                {"image": f"ghcr.io/phlohouse/{name}:{tag}", "digest": digest}
                for name, (tag, digest) in targets.items()
            ]
        )
    )
    cosign = tmp_path / "cosign"
    cosign.write_text(
        "#!/bin/bash\n"
        'subject="${*: -1}"\n'
        'echo "$subject" >> "$RUNNER_TEMP/cosign-calls"\n'
        'for name in $UNSIGNED; do [[ "$subject" = "ghcr.io/phlohouse/$name@"* ]] && exit 10; done\n'
        "echo '[]'\n"
    )
    cosign.chmod(0o755)
    monkeypatch.setenv("PATH", f"{tmp_path}:{os.environ['PATH']}")
    monkeypatch.setenv("RUNNER_TEMP", str(tmp_path))
    monkeypatch.setenv("UNSIGNED", " ".join(unsigned))
    result = subprocess.run(["bash", "-c", script], cwd=tmp_path, capture_output=True, text=True)

    assert (tmp_path / "cosign-calls").read_text().splitlines() == [
        f"ghcr.io/phlohouse/{name}@{digest}" for name, (_, digest) in targets.items()
    ]
    assert result.returncode == (1 if unsigned else 0), result.stderr
    failures = re.findall(r"::error::Signature verification failed for (\S+)", result.stdout)
    assert failures == [
        f"ghcr.io/phlohouse/{name}:{targets[name][0]}@{targets[name][1]}" for name in unsigned
    ]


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
    ["build-service-images.yml", "container-rescan.yml", "upstream-image-visibility.yml"],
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
