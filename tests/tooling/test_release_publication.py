"""phlo releases publish the bytes their smoke tested; MinIO has an independent publisher."""

import json
import os
import shlex
import shutil
import subprocess
import tomllib
from itertools import pairwise
from pathlib import Path

import pytest
import yaml

# The workflow steps run on Linux runners with bash 4+ (``mapfile``); macOS
# ships bash 3.2, so prefer a newer bash when one is installed.
BASH = shutil.which("bash", path="/opt/homebrew/bin:/usr/local/bin") or "bash"

WORKFLOWS = Path(__file__).resolve().parents[2] / ".github/workflows"


def workflow(name: str) -> dict:
    return yaml.safe_load((WORKFLOWS / name).read_text(encoding="utf-8"))


def test_release_pr_creation_is_preserved_without_tagging_or_rebuild_publication() -> None:
    release = workflow("release.yml")
    assert set(release["jobs"]) == {"release-pr", "report"}
    assert "release pr" in str(release)
    assert "release tag" not in str(release)
    # A push trigger would rerun the release PR's whole validation after every merge.
    assert set(release.get("on") or release[True]) == {"schedule", "workflow_dispatch"}
    assert not (WORKFLOWS / "publish.yml").exists()
    assert not (WORKFLOWS / "release-recovery.yml").exists()


def test_release_publishes_from_main_only_after_its_own_smoke() -> None:
    release = workflow("release-promotion.yml")
    triggers = release.get("on") or release[True]
    assert set(triggers) == {"push", "workflow_dispatch"}
    assert triggers["push"] == {"branches": ["main"]}
    assert set(triggers["workflow_dispatch"]["inputs"]) == {"sha", "new-projects"}
    assert release["permissions"] == {"contents": "read"}
    jobs = release["jobs"]
    assert set(jobs) == {
        "new-projects",
        "create-project",
        "select",
        "security",
        "build",
        "course",
        "wap-matrix",
        "tag",
        "publish-project",
        "publish",
        "arm64",
    }
    on_main = "github.repository == 'phlohouse/phlo' && github.ref == 'refs/heads/main'"
    # Creating projects on PyPI and releasing never happen in one run.
    assert jobs["select"]["if"] == f"{on_main} && inputs.new-projects == ''"
    assert jobs["new-projects"]["if"] == f"{on_main} && inputs.new-projects != ''"
    assert jobs["create-project"]["needs"] == "new-projects"
    assert jobs["create-project"]["environment"] == jobs["publish-project"]["environment"]
    select = next(step for step in jobs["select"]["steps"] if step.get("id") == "select")["run"]
    assert "release_publish.py select" in select and "--require" in select
    assert jobs["build"]["uses"] == "./.github/workflows/release-build.yml"
    assert jobs["build"]["with"]["rehearsal"] is False
    assert jobs["build"]["if"] == "needs.select.outputs.release == 'true'"
    publish = jobs["publish"]
    assert publish["needs"] == ["select", "security", "build", "tag", "publish-project"]
    assert publish["environment"] == "pypi"
    assert publish["permissions"]["id-token"] == "write"
    assert publish["permissions"]["attestations"] == "write"
    assert publish["concurrency"]["cancel-in-progress"] is False
    uses = [step.get("uses", "") for step in publish["steps"]]
    assert any(use.startswith("actions/attest-build-provenance@") for use in uses)
    assert any(
        step.get("with", {}).get("name") == "release-set-${{ needs.build.outputs.sha }}"
        for step in publish["steps"]
    )
    assert "release_publish.py publish --candidate candidate" in publish["steps"][-1]["run"]
    # Building happens once, in release-build.yml; publishing never rebuilds.
    assert "uv build" not in str(release)
    assert "id-token" not in str(workflow("release-build.yml"))
    assert jobs["arm64"]["if"] == "always() && needs.select.outputs.release == 'true'"
    assert "actions/attest-build-provenance" not in str(workflow("release-rehearsal.yml"))
    for retired in (
        "release-stage.yml",
        "release-merge.yml",
        "release-artifact-acceptance.yml",
    ):
        assert not (WORKFLOWS / retired).exists(), retired


def test_projects_with_their_own_environment_upload_the_tested_bytes_first() -> None:
    job = workflow("release-promotion.yml")["jobs"]["publish-project"]
    jobs = workflow("release-promotion.yml")["jobs"]
    # A tag that names another commit has to stop the release before the first upload.
    assert job["needs"] == ["select", "security", "build", "tag"]
    assert "release_publish.py tag --candidate candidate" in jobs["tag"]["steps"][-1]["run"]
    assert jobs["tag"]["permissions"] == {"contents": "write"}
    assert job["environment"] == "pypi-${{ matrix.project }}"
    assert job["permissions"] == {"contents": "read", "id-token": "write"}
    assert any(
        step.get("with", {}).get("name") == "release-set-${{ needs.build.outputs.sha }}"
        for step in job["steps"]
    )
    root = WORKFLOWS.parent.parent
    listed = json.loads((root / ".github/pypi-own-environments.json").read_text())
    manifest = json.loads((root / "registry/support/v1.json").read_text())
    assert listed == sorted(set(listed))
    assert set(listed) <= {item["name"] for item in manifest["release_set"]["packages"]}


def test_development_images_cannot_rebuild_release_images() -> None:
    images = workflow("build-core-services.yml")
    triggers = images.get("on") or images[True]
    assert set(triggers) == {"workflow_call"}
    callers = {
        path.name
        for path in WORKFLOWS.glob("*.yml")
        if any(
            job.get("uses") == "./.github/workflows/build-core-services.yml"
            for job in workflow(path.name)["jobs"].values()
        )
    }
    assert callers == {"release-build.yml"}
    assert workflow("release-build.yml")["jobs"]["images"]["with"]["rehearsal"] == (
        "${{ inputs.rehearsal }}"
    )
    assert "-development:" in str(images["jobs"]["prepare"])
    shared = workflow("build-service-images.yml")
    assert "needs.build.result == 'success'" in shared["jobs"]["merge"]["if"]
    assert len(shared["jobs"]["build"]["strategy"]["matrix"]["architecture"]) == 2
    assert any(
        step.get("name") == "Scan immutable architecture digest"
        for step in shared["jobs"]["build"]["steps"]
    )


def test_rehearsal_builds_and_smokes_without_any_publication_authority() -> None:
    rehearsal = workflow("release-rehearsal.yml")
    jobs = rehearsal["jobs"]
    for name, job in jobs.items():
        permissions = job.get("permissions", {})
        # Only the signing rehearsal holds an OIDC token, and no PyPI environment.
        assert ("id-token" in permissions) is (name == "signing")
        assert permissions.get("contents", "read") == "read"
        assert "environment" not in job
    signing = jobs["signing"]
    assert signing["permissions"] == {
        "contents": "read",
        "id-token": "write",
        "packages": "write",
    }
    assert signing["steps"][-1]["run"] == (
        "python3 scripts/release_publish.py rehearse-signing --candidate candidate"
    )
    release_tools = {
        step["uses"]: step.get("with")
        for step in workflow("release-promotion.yml")["jobs"]["publish"]["steps"]
        if "uses" in step
    }
    for step in signing["steps"]:
        if step.get("uses", "").startswith(("sigstore/", "astral-sh/")):
            assert release_tools[step["uses"]] == step["with"], step["uses"]
    assert rehearsal["permissions"] == {"contents": "read"}
    assert jobs["build"]["uses"] == "./.github/workflows/release-build.yml"
    assert jobs["build"]["with"] == {
        "rehearsal": True,
        "hosts": "${{ github.event_name == 'pull_request' && '[\"amd64\"]' || '[\"amd64\",\"arm64\"]' }}",
        "upgrade_scope": "${{ github.event_name == 'pull_request' && 'upgrade' || 'full' }}",
        "qualification": "${{ github.event_name == 'pull_request' && 'auto' || 'production' }}",
    }
    report = jobs["report"]["if"]
    # Red opens the issue on schedule only; green (schedule or main dispatch) closes it.
    assert "contains(needs.*.result, 'failure') && github.event_name == 'schedule'" in report
    assert "needs.signing.result == 'success'" in report
    assert "github.ref == 'refs/heads/main'" in report
    build = workflow("release-build.yml")["jobs"]
    pin = next(step for step in build["pin"]["steps"] if "release_stage.py" in step.get("run", ""))
    assert "mode=(--rehearsal)" in pin["run"]
    smoke = build["smoke"]
    assert smoke["continue-on-error"] == "${{ matrix.host == 'arm64' }}"
    assert any("--candidate-bom" in step.get("run", "") for step in smoke["steps"])
    for job in (smoke, build["golden-path"]):
        assert job["strategy"]["matrix"]["host"] == "${{ fromJSON(inputs.hosts) }}"


@pytest.mark.parametrize(
    ("hosts", "rehearsal", "accepted"),
    [
        ('["amd64","arm64"]', "false", True),
        ('["arm64","amd64"]', "false", True),
        ('["amd64"]', "false", False),
        ('["amd64"]', "true", True),
        ('["arm64"]', "true", False),
        ('["amd64","amd64"]', "true", False),
        ('["amd64","riscv64"]', "true", False),
        ("[]", "true", False),
        ('"amd64"', "true", False),
    ],
)
def test_release_build_hosts_require_amd64_and_both_hosts_for_release(
    tmp_path: Path, hosts: str, rehearsal: str, accepted: bool
) -> None:
    build = workflow("release-build.yml")
    assert build[True]["workflow_call"]["inputs"]["hosts"]["default"] == '["amd64","arm64"]'
    step = next(step for step in build["jobs"]["distributions"]["steps"] if step.get("id") == "sha")
    guard = step["run"].split('sha="${REQUESTED_SHA', 1)[0]
    result = subprocess.run(
        [BASH, "-c", guard],
        env=dict(
            os.environ, HOSTS=hosts, REHEARSAL=rehearsal, UPGRADE_SCOPE="full", QUALIFICATION="auto"
        ),
        capture_output=True,
    )
    assert (result.returncode == 0) == accepted


@pytest.mark.parametrize(
    ("scope", "rehearsal", "accepted"),
    [
        ("full", "false", True),
        ("full", "true", True),
        ("upgrade", "true", True),
        ("upgrade", "false", False),
        ("", "true", False),
        ("partial", "true", False),
    ],
)
def test_release_build_runs_the_full_upgrade_journey_for_release(
    scope: str, rehearsal: str, accepted: bool
) -> None:
    build = workflow("release-build.yml")
    assert build[True]["workflow_call"]["inputs"]["upgrade_scope"]["default"] == "full"
    step = next(step for step in build["jobs"]["distributions"]["steps"] if step.get("id") == "sha")
    guard = step["run"].split('sha="${REQUESTED_SHA', 1)[0]
    result = subprocess.run(
        [BASH, "-c", guard],
        env=dict(
            os.environ,
            HOSTS='["amd64","arm64"]',
            REHEARSAL=rehearsal,
            UPGRADE_SCOPE=scope,
            QUALIFICATION="auto",
        ),
        capture_output=True,
    )
    assert (result.returncode == 0) == accepted
    assert "upgrade_scope" not in str(workflow("release-promotion.yml"))


def test_minio_publication_needs_no_phlo_release_or_distributions(tmp_path: Path) -> None:
    publisher = workflow("publish-minio.yml")
    triggers = publisher.get("on") or publisher[True]
    assert set(triggers) == {"workflow_dispatch"}
    assert "refs/heads/main" in publisher["jobs"]["prepare"]["if"]
    assert publisher["jobs"]["images"]["with"]["immutable_tags"] is True
    assert set(publisher["jobs"]) == {"prepare", "images", "sign"}
    assert publisher["jobs"]["sign"]["needs"] == "images"
    assert publisher["jobs"]["sign"]["permissions"]["id-token"] == "write"
    assert publisher["jobs"]["images"]["needs"] == "prepare"
    assert publisher["jobs"]["images"]["uses"] == "./.github/workflows/build-service-images.yml"
    assert set(publisher["jobs"]["images"]["with"]) == {
        "candidate_sha",
        "targets",
        "immutable_tags",
    }
    assert all("environment" not in job for job in publisher["jobs"].values())
    step = next(
        step for step in publisher["jobs"]["prepare"]["steps"] if step.get("id") == "matrix"
    )
    source = tmp_path / "source"
    manifest = source / "registry/support/v1.json"
    manifest.parent.mkdir(parents=True)
    manifest.write_text(
        json.dumps(
            {
                "current_release": {"version": "99.1.0"},
                "release_set": {
                    "services": [
                        {"name": "minio", "image_reference": "ghcr.io/phlohouse/phlo-minio:0.29.1"}
                    ]
                },
            }
        )
    )
    dockerfile = source / "packages/phlo-minio/src/phlo_minio/Dockerfile"
    dockerfile.parent.mkdir(parents=True)
    dockerfile.write_bytes(
        (WORKFLOWS.parent.parent / "packages/phlo-minio/src/phlo_minio/Dockerfile").read_bytes()
    )
    output = tmp_path / "output"
    subprocess.run(
        [BASH, "-c", step["run"]],
        cwd=source,
        env={**os.environ, "RUNNER_TEMP": str(tmp_path), "GITHUB_OUTPUT": str(output)},
        check=True,
        capture_output=True,
        text=True,
    )
    targets = json.loads(output.read_text().removeprefix("targets="))
    assert len(targets) == 1
    assert targets[0]["image"] == "ghcr.io/phlohouse/phlo-minio:0.29.1"
    assert targets[0]["services"] == ["minio", "minio-setup"]
    context = tmp_path / "generated-service-project" / targets[0]["context"]
    assert (context / "Dockerfile").read_bytes() == dockerfile.read_bytes()


@pytest.mark.parametrize("registry_state", ["missing", "existing", "unauthorized", "unreachable"])
def test_independent_image_tags_are_never_overwritten(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, registry_state: str
) -> None:
    shared = workflow("build-service-images.yml")
    script = next(
        step["run"] for step in shared["jobs"]["merge"]["steps"] if step.get("id") == "manifest"
    )
    docker = tmp_path / "docker"
    docker.write_text(
        "#!/bin/bash\n"
        'if [[ "$3" = create ]]; then touch published; exit 0; fi\n'
        'if [[ "$4" = --format ]]; then printf \'"sha256:%064d"\\n\' 3; exit 0; fi\n'
        'case "$REGISTRY_STATE" in\n'
        "  existing) exit 0;;\n"
        "  missing) echo 'ERROR: image: not found' >&2;;\n"
        "  unauthorized) echo 'ERROR: denied: unauthorized' >&2;;\n"
        "  unreachable) echo 'ERROR: connection refused' >&2;;\n"
        "esac\nexit 1\n"
    )
    docker.chmod(0o755)
    for arch, digest in (("amd64", "a" * 64), ("arm64", "b" * 64)):
        digests = tmp_path / "digests" / f"digest-minio-{arch}"
        digests.mkdir(parents=True)
        (digests / digest).touch()
    monkeypatch.setenv("PATH", f"{tmp_path}:{os.environ['PATH']}")
    monkeypatch.setenv("REGISTRY_STATE", registry_state)
    monkeypatch.setenv("RUNNER_TEMP", str(tmp_path))
    monkeypatch.setenv("GITHUB_OUTPUT", str(tmp_path / "output"))
    monkeypatch.setenv(
        "TARGETS",
        json.dumps(
            [
                {
                    "image": "ghcr.io/phlohouse/phlo-minio:0.29.1",
                    "service": "minio",
                    "services": ["minio"],
                }
            ]
        ),
    )
    monkeypatch.setenv("IMMUTABLE_TAGS", "true")
    result = subprocess.run([BASH, "-c", script], cwd=tmp_path, capture_output=True, text=True)
    assert (result.returncode == 0) is (registry_state == "missing"), result.stderr
    published = tmp_path / "generated-service-images.json"
    assert published.exists() is (registry_state == "missing")
    if registry_state == "missing":
        assert json.loads(published.read_text()) == [
            {
                "image": "ghcr.io/phlohouse/phlo-minio:0.29.1",
                "digest": "sha256:" + "0" * 63 + "3",
                "services": ["minio"],
            }
        ]


def test_build_uses_built_distributions_for_images_and_one_bom() -> None:
    build = workflow("release-build.yml")["jobs"]
    assert build["images"]["with"]["distributions_artifact"].startswith("distributions-")
    assert "--distributions distributions" in str(build["pin"])
    assert build["pin"]["steps"][-1]["with"]["if-no-files-found"] == "error"
    assert build["pin"]["steps"][-1]["with"]["name"] == (
        "release-set-${{ needs.distributions.outputs.sha }}"
    )


def test_only_qualified_promotion_owns_python_publication() -> None:
    config = tomllib.loads((WORKFLOWS.parent.parent / "relx.toml").read_text())
    assert config["publish"]["trusted_publishing"] is True
    assert config["publish"]["oidc"] is True
    assert config["publish"]["enabled"] is False
    assert "token_env" not in config["publish"]
    assert not any(channel["publish"] for channel in config["channels"])
    for path in WORKFLOWS.glob("*.yml"):
        parsed = workflow(path.name)
        for job in parsed["jobs"].values():
            for scope in [parsed, job, *job.get("steps", [])]:
                env = scope.get("env", {})
                assert "UV_PUBLISH_TOKEN" not in env, path.name
                assert "${{ secrets.PYPI_API_TOKEN }}" not in env.values(), path.name
                assert "${{ secrets.PYPI_API_TOKEN }}" not in scope.get("with", {}).values(), (
                    path.name
                )
            for step in job.get("steps", []):
                words = shlex.split(step.get("run", ""), comments=True)
                assert ("uv", "publish") not in pairwise(words), path.name


def test_of_the_pull_requests_only_the_release_one_rehearses() -> None:
    select = workflow("release-rehearsal.yml")["jobs"]["select"]
    assert " ".join(select["if"].split()) == (
        "github.event_name == 'pull_request' "
        "&& github.head_ref == 'relx/release/monorepo/main-release-set' "
        "&& github.event.pull_request.head.repo.full_name == github.repository "
        "|| github.event_name != 'pull_request' && github.ref == 'refs/heads/main'"
    )


@pytest.mark.parametrize(
    ("sha", "requested", "projects"),
    [
        ("", "phlo-dbos phlo-s3", ["phlo-dbos", "phlo-s3"]),
        ("", "phlo-dbos\nphlo-s3\n", ["phlo-dbos", "phlo-s3"]),
        ("", "  ", None),
        ("", "phlo-dbos phlo-typo", None),
        ("a" * 40, "phlo-dbos", None),
    ],
)
def test_creating_projects_takes_exactly_the_names_given(
    tmp_path: Path, sha: str, requested: str, projects: list[str] | None
) -> None:
    [step] = [
        step
        for step in workflow("release-promotion.yml")["jobs"]["new-projects"]["steps"]
        if step.get("id") == "projects"
    ]
    output = tmp_path / "output"
    output.touch()
    result = subprocess.run(
        [BASH, "-c", step["run"]],
        cwd=WORKFLOWS.parents[1],
        env={**os.environ, "SHA": sha, "REQUESTED": requested, "GITHUB_OUTPUT": str(output)},
        capture_output=True,
        text=True,
        check=False,
    )
    assert (result.returncode == 0) is (projects is not None), result.stderr
    expected = f"projects={json.dumps(projects)}\n" if projects else ""
    assert output.read_text() == expected
