"""Contracts for generated service image publication and remote CI scanning.

Every generated build pins a versioned ghcr image; vendor runtime defaults pin
immutable digests while upstream images such as Prometheus and Trino stay
unpublished, safe full-image overrides are limited, and publication runs only
after digest scans produce attestations.
"""

from __future__ import annotations

import importlib.util
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import tomllib
from pathlib import Path
from typing import Any

import pytest
import yaml

from phlo.config.env import parse_project_env_file
from phlo.plugins.compose.generator import ComposeGenerator
from phlo.plugins.discovery import ServiceDiscovery

REPO_ROOT = Path(__file__).resolve().parents[2]
MATRIX_SPEC = importlib.util.spec_from_file_location(
    "generated_image_matrix", REPO_ROOT / "scripts" / "generated_image_matrix.py"
)
assert MATRIX_SPEC and MATRIX_SPEC.loader
GENERATED_IMAGE_MATRIX = importlib.util.module_from_spec(MATRIX_SPEC)
sys.modules["generated_image_matrix"] = GENERATED_IMAGE_MATRIX
MATRIX_SPEC.loader.exec_module(GENERATED_IMAGE_MATRIX)


def _published_image(raw_image: str) -> str:
    match = re.fullmatch(r"\$\{[^:}]+:-(.+)}", raw_image)
    return match.group(1) if match else raw_image


def _is_remote_build_context(service: dict[str, Any]) -> bool:
    """Remote-context builds compile third-party source, not a phlo image."""
    build = service.get("build")
    if not isinstance(build, dict):
        return False
    return str(build.get("context", "")).startswith(("http://", "https://", "git@", "ssh://"))


def _package_version(package: str) -> str:
    pyproject = tomllib.loads(
        (REPO_ROOT / "packages" / package / "pyproject.toml").read_text(encoding="utf-8")
    )
    return str(pyproject["project"]["version"])


def test_every_generated_build_uses_a_versioned_ghcr_image() -> None:
    build_definitions: list[tuple[Path, str]] = []
    remote_builds: list[tuple[Path, dict[str, Any], str]] = []
    for service_file in sorted((REPO_ROOT / "packages").glob("*/src/*/*.yaml")):
        service = yaml.safe_load(service_file.read_text(encoding="utf-8"))
        if not isinstance(service, dict) or not service.get("build"):
            continue
        image = service.get("image")
        assert isinstance(image, str), f"{service_file} has a build but no image"
        if _is_remote_build_context(service):
            remote_builds.append((service_file, service, image))
            continue
        build_definitions.append((service_file, _published_image(image)))

    assert build_definitions
    support_manifest = json.loads(
        (REPO_ROOT / "registry/support/v1.json").read_text(encoding="utf-8")
    )
    release_images = {
        entry["image_reference"]
        for entry in support_manifest["release_set"]["services"]
        if entry["name"] in {"phlo-api", "dagster", "minio", "observatory"}
    }
    # The optional notebook kernel host ships with phlo-api, outside the
    # blessed-core release set.
    api_image = next(image for image in release_images if "/phlo-api:" in image)
    release_images.add(api_image.replace("/phlo-api:", "/phlo-notebook-kernels:"))
    # The preview Airflow orchestrator is versioned with phlo-airflow, outside the
    # release set; its three services share one image.
    airflow_images = {
        image for service_file, image in build_definitions if "phlo-airflow" in service_file.parts
    }
    assert airflow_images == {f"ghcr.io/phlohouse/phlo-airflow:{_package_version('phlo-airflow')}"}
    release_images |= airflow_images
    # The same goes for the DBOS worker.
    release_images.add(f"ghcr.io/phlohouse/phlo-dbos:{_package_version('phlo-dbos')}")
    assert {image for _, image in build_definitions} == release_images
    for service_file, image in build_definitions:
        assert image.startswith("ghcr.io/phlohouse/phlo-"), service_file
        assert ":" in image.rsplit("/", 1)[-1], service_file
        assert not image.endswith(":latest"), service_file

    # Remote-context builds (e.g. phlo-observer from the phlo-observe repo)
    # can never be phlo-published images. They must pin an immutable commit
    # ref in the context URL, name the local-only output so it never
    # collides with a published phlo image, and never attempt a pull.
    for service_file, service, image in remote_builds:
        context = str(service["build"].get("context", ""))
        ref = context.rpartition("#")[2]
        assert re.fullmatch(r"[0-9a-f]{40}", ref), service_file
        assert not image.startswith("ghcr.io/phlohouse/phlo-"), service_file
        compose = service.get("compose") or {}
        assert compose.get("pull_policy") == "build", service_file

    published_images = {image for _, image in build_definitions}
    waiver_register = yaml.safe_load(
        (REPO_ROOT / "security/container-waivers.yml").read_text(encoding="utf-8")
    )
    for waiver in waiver_register["waivers"]:
        waiver_image = str(waiver["image"])
        assert any(
            image == waiver_image or image.startswith((f"{waiver_image}:", f"{waiver_image}@"))
            for image in published_images
        ), f"{waiver['id']} targets an image that is no longer published"


def test_generated_prometheus_and_trino_use_upstream_images_and_are_not_published(
    tmp_path: Path, monkeypatch
) -> None:
    discovery = ServiceDiscovery()
    services = [
        service
        for name in (
            "prometheus",
            "trino",
            "postgres",
            "phlo-api",
            "dagster",
            "dagster-daemon",
            "observatory",
        )
        if (service := discovery.get_service(name)) is not None
    ]
    generated_root = tmp_path / ".phlo"
    generated_root.mkdir()
    compose = yaml.safe_load(
        ComposeGenerator(discovery).generate_compose(services, output_dir=generated_root)
    )

    assert compose["services"]["prometheus"]["image"] == (
        "${PROMETHEUS_IMAGE:-prom/prometheus:v3.17.0@"
        "sha256:a6f2ddb4d32d78318cb4b13444db5bc15121785be19b74599ae1067a9a20761c}"
    )
    assert compose["services"]["trino"]["image"] == (
        "trinodb/trino:484@sha256:0d22d9d4333a49dbb3194118d9a14e6726ed90f7eb76afdfe883df90a8b6ece1"
    )
    assert "build" not in compose["services"]["prometheus"]
    assert "build" not in compose["services"]["trino"]

    monkeypatch.chdir(generated_root)
    targets = GENERATED_IMAGE_MATRIX.publication_matrix(compose, generated_root, REPO_ROOT)[
        "include"
    ]
    published_services = {target["service"] for target in targets}

    assert published_services == {"phlo-api", "dagster", "observatory"}


_VENDOR_UPSTREAM_SERVICES = (
    "alloy",
    "loki",
    "oauth2-proxy",
    "grafana",
    "clickstack",
    "nessie",
    "openmetadata",
    "openmetadata-setup",
    "openmetadata-mysql",
    "openmetadata-elasticsearch",
    "pgweb",
    "postgres",
    "postgres-exporter",
    "postgrest",
    "superset",
)


def test_remaining_vendor_services_use_upstream_images_and_are_not_published(
    tmp_path: Path, monkeypatch
) -> None:
    discovery = ServiceDiscovery()
    vendor_services = []
    for name in _VENDOR_UPSTREAM_SERVICES:
        service = discovery.get_service(name)
        assert service is not None, name
        vendor_services.append(service)
    services = [*vendor_services]
    for name in ("phlo-api", "dagster", "dagster-daemon", "minio", "minio-setup", "observatory"):
        service = discovery.get_service(name)
        assert service is not None, name
        services.append(service)

    generated_root = tmp_path / ".phlo"
    generated_root.mkdir()
    compose = yaml.safe_load(
        ComposeGenerator(discovery).generate_compose(services, output_dir=generated_root)
    )

    for service in vendor_services:
        rendered = compose["services"][service.name]
        assert rendered["image"] == service.image
        assert "@sha256:" in _published_image(rendered["image"])
        assert "build" not in rendered

    monkeypatch.chdir(generated_root)
    targets = GENERATED_IMAGE_MATRIX.publication_matrix(compose, generated_root, REPO_ROOT)[
        "include"
    ]
    published_services = {target["service"] for target in targets}
    assert published_services == {"phlo-api", "dagster", "minio", "observatory"}
    minio_target = next(target for target in targets if target["service"] == "minio")
    assert minio_target["services"] == ["minio", "minio-setup"]
    assert minio_target["context"] == "minio"
    assert minio_target["dockerfile"] == "minio/Dockerfile"


def test_every_vendor_runtime_default_is_pinned_to_an_immutable_digest() -> None:
    tag_only: list[str] = []
    for service_file in sorted((REPO_ROOT / "packages").glob("*/src/*/*.yaml")):
        service = yaml.safe_load(service_file.read_text(encoding="utf-8"))
        if not isinstance(service, dict) or not isinstance(service.get("image"), str):
            continue
        image = _published_image(service["image"])
        if service.get("build") and (
            image.startswith("ghcr.io/phlohouse/phlo-") or _is_remote_build_context(service)
        ):
            # Locally-built images (phlo-published or remote-context outputs)
            # are never pulled, so no runtime digest to pin.
            continue
        if "@sha256:" not in image:
            tag_only.append(f"{service_file.relative_to(REPO_ROOT)}: {image}")

    assert tag_only == []


def test_hasura_and_clickhouse_accept_safe_full_image_overrides() -> None:
    hasura = yaml.safe_load(
        (REPO_ROOT / "packages/phlo-hasura/src/phlo_hasura/service.yaml").read_text()
    )
    clickhouse = yaml.safe_load(
        (REPO_ROOT / "packages/phlo-clickhouse/src/phlo_clickhouse/service.yaml").read_text()
    )
    clickhouse_setup = yaml.safe_load(
        (
            REPO_ROOT / "packages/phlo-clickhouse/src/phlo_clickhouse/clickhouse-setup.yaml"
        ).read_text()
    )

    assert hasura["image"] == (
        "${HASURA_IMAGE:-hasura/graphql-engine:v2.51.11@"
        "sha256:488f3c873b24080cd1c07fae4161bad2329462149f9309cdbdc9724a28b976ee}"
    )
    clickhouse_image = (
        "${CLICKHOUSE_IMAGE:-clickhouse/clickhouse-server:26.12.13.5-alpine@"
        "sha256:5e74454feeb88bf23ebd76963e929d8fbd062d8b86a859ebb0b7c9761a4eeca2}"
    )
    assert clickhouse["image"] == clickhouse_image
    assert clickhouse_setup["image"] == clickhouse_image
    assert "HASURA_VERSION" not in hasura["env_vars"]
    assert hasura["env_vars"]["HASURA_IMAGE"]["default"] == _published_image(hasura["image"])
    assert "CLICKHOUSE_VERSION" not in clickhouse["env_vars"]
    assert clickhouse["env_vars"]["CLICKHOUSE_IMAGE"]["default"] == _published_image(
        clickhouse["image"]
    )


def _workflow_triggers(workflow: dict[str, Any]) -> dict[str, Any]:
    """A bare ``on:`` mapping key parses as boolean True."""
    triggers = workflow.get("on") or workflow.get(True) or {}
    assert isinstance(triggers, dict)
    return triggers


def _job_steps(job: dict[str, Any]) -> list[dict[str, Any]]:
    return [step for step in job.get("steps") or [] if isinstance(step, dict)]


def _step_using(steps: list[dict[str, Any]], action: str) -> dict[str, Any]:
    for step in steps:
        if str(step.get("uses", "")).startswith(action):
            return step
    raise AssertionError(f"No step uses {action!r}")


def _step_named(steps: list[dict[str, Any]], name: str) -> dict[str, Any]:
    for step in steps:
        if step.get("name") == name:
            return step
    raise AssertionError(f"No step named {name!r}")


def _step_with_id(steps: list[dict[str, Any]], step_id: str) -> dict[str, Any]:
    for step in steps:
        if step.get("id") == step_id:
            return step
    raise AssertionError(f"No step with id {step_id!r}")


@pytest.mark.integration
@pytest.mark.parametrize("inherited_password", ["", "unrelated-nightly-password"])
def test_staging_renders_all_services_with_generated_credentials(
    tmp_path: Path, monkeypatch, inherited_password: str
) -> None:
    passwords = ("POSTGRES_PASSWORD", "MINIO_ROOT_PASSWORD", "SUPERSET_ADMIN_PASSWORD")
    for name in passwords:
        monkeypatch.setenv(name, inherited_password)
    workflow = yaml.safe_load(
        (REPO_ROOT / ".github/workflows/build-core-services.yml").read_text(encoding="utf-8")
    )
    step = _step_with_id(_job_steps(workflow["jobs"]["prepare"]), "matrix")
    distributions = tmp_path / "candidate-distributions"
    distributions.mkdir()
    # Rendering only copies wheels into the build context; it does not install them.
    (distributions / "fixture.whl").touch()
    scripts = tmp_path / "trusted-scripts"
    scripts.mkdir()
    shutil.copy(REPO_ROOT / "scripts/generated_image_matrix.py", scripts)
    output = tmp_path / "output"
    sha = "a" * 40
    subprocess.run(
        ["bash", "-c", step["run"]],
        check=True,
        capture_output=True,
        text=True,
        env={
            # Exercise generated credentials, never inherited CI passwords.
            **{name: value for name, value in os.environ.items() if name not in passwords},
            "GITHUB_WORKSPACE": str(REPO_ROOT),
            "RUNNER_TEMP": str(tmp_path),
            "GITHUB_OUTPUT": str(output),
            "CANDIDATE_SHA": sha,
        },
    )
    values = dict(line.split("=", 1) for line in output.read_text().splitlines())
    targets = json.loads(values["targets"])
    assert {target["service"] for target in targets} == {
        "airflow",
        "dagster",
        "dbos-worker",
        "observatory",
        "phlo-api",
        "phlo-notebook-kernels",
    }
    assert all(target["image"].endswith(f"-development:{sha}") for target in targets)
    assert values["has_targets"] == "true"
    credentials = parse_project_env_file(tmp_path / "generated-service-project/.phlo/secrets/.env")
    compose = json.loads((tmp_path / "generated-compose.json").read_text())
    for service, name in (
        ("postgres", "POSTGRES_PASSWORD"),
        ("minio", "MINIO_ROOT_PASSWORD"),
        ("superset", "SUPERSET_ADMIN_PASSWORD"),
    ):
        if not credentials[name] or not _receives_credential(
            compose, service, name, credentials[name]
        ):
            raise AssertionError(f"{service} must use its generated private credential")


def _receives_credential(compose: dict, service: str, name: str, value: str) -> bool:
    """A credential reaches a service as a file, never as a plain environment value.

    It arrives either as a Compose secret that `phlo secrets exec` fills from the
    generated value (`<NAME>_FILE`), or inside the rendered secret_env config.
    """
    definition = compose["services"][service]
    environment = definition.get("environment") or {}
    if name in environment:
        return False
    secrets = compose.get("secrets") or {}
    mounted = {item["source"]: item["target"] for item in definition.get("secrets") or []}
    if any(
        secrets.get(source, {}).get("environment") == name
        and environment.get(f"{name}_FILE") == target
        for source, target in mounted.items()
    ):
        return True
    configs = compose.get("configs") or {}
    return any(
        f"{name}={value}" in (configs.get(item["source"], {}).get("content") or "").splitlines()
        for item in definition.get("configs") or []
    )


def test_publication_workflow_publishes_attested_images_after_digest_scans() -> None:
    workflow = yaml.safe_load(
        (REPO_ROOT / ".github/workflows/build-core-services.yml").read_text(encoding="utf-8")
    )
    assert isinstance(workflow, dict)
    triggers = _workflow_triggers(workflow)
    jobs = workflow["jobs"]

    assert set(triggers) == {"workflow_call"}
    assert triggers["workflow_call"]["inputs"]["candidate_sha"]["required"] is True
    assert triggers["workflow_call"]["inputs"]["distributions_artifact"]["required"] is True

    prepare_steps = _job_steps(jobs["prepare"])
    checkout = _step_using(prepare_steps, "actions/checkout@")
    assert (checkout.get("with") or {}).get("fetch-depth") == 0
    matrix_step = _step_with_id(prepare_steps, "matrix")
    assert 'uv --project "$GITHUB_WORKSPACE" build' not in matrix_step["run"]
    download = _step_named(prepare_steps, "Download build-once candidate distributions")
    assert "if" not in download
    jq_lines = [
        line.strip()
        for line in matrix_step["run"].splitlines()
        if line.strip().startswith("jq -r ")
    ]
    assert len(jq_lines) == 1
    jq_command = shlex.split(jq_lines[0])
    parsed_services = subprocess.run(
        jq_command,
        input=json.dumps({"data": [{"name": "dagster"}, {"name": "phlo-api"}]}),
        capture_output=True,
        check=True,
        text=True,
    )
    assert parsed_services.stdout.splitlines() == ["dagster", "phlo-api"]
    workflow = yaml.safe_load(
        (REPO_ROOT / ".github/workflows/build-service-images.yml").read_text(encoding="utf-8")
    )
    assert jobs["images"]["uses"] == "./.github/workflows/build-service-images.yml"
    jobs = workflow["jobs"]
    for job_name in ("build", "merge"):
        assert jobs[job_name]["permissions"]["packages"] == "write"

    build_job = jobs["build"]
    build_steps = _job_steps(build_job)
    assert _step_using(build_steps, "actions/checkout@")["with"]["ref"] == (
        "${{ inputs.candidate_sha }}"
    )
    build_step = _step_using(build_steps, "docker/build-push-action@")
    all_steps = [step for job in jobs.values() for step in _job_steps(job)]
    assert not any("setup-qemu-action" in str(step.get("uses", "")) for step in all_steps)

    architectures = build_job["strategy"]["matrix"]["architecture"]
    assert {"linux/amd64", "linux/arm64"} <= {arch["platform"] for arch in architectures}
    assert "ubuntu-24.04-arm" in {arch["runner"] for arch in architectures}

    outputs_spec = build_step["with"]["outputs"]
    assert "type=image" in outputs_spec
    assert "name=${{ steps.image.outputs.repository }}" in outputs_spec
    assert "push-by-digest=true" in outputs_spec
    assert "matrix.target.image" not in outputs_spec

    # A lost upload is tried once more, with exactly the same build.
    first, second = (
        step for step in build_steps if "docker/build-push-action@" in step.get("uses", "")
    )
    assert first["continue-on-error"] is True
    assert second["if"] == "steps.first.outcome == 'failure'"
    assert "continue-on-error" not in second
    assert (first["uses"], first["with"]) == (second["uses"], second["with"])

    assert build_job["timeout-minutes"] == 45
    assert build_job["strategy"]["max-parallel"] == (
        """${{ inputs.rehearsal && contains(fromJSON('["pull_request","push"]'), """
        "github.event_name) && 3 || 8 }}"
    )
    assert (
        "org.opencontainers.image.source=https://github.com/${{ github.repository }}"
        in build_step["with"]["labels"]
    )

    merge_job = jobs["merge"]
    assert merge_job["if"] == "always() && needs.build.result == 'success'"
    digest_uploads = [
        step
        for step in build_steps
        if str(step.get("uses", "")).startswith("actions/upload-artifact@")
        and str((step.get("with") or {}).get("name", "")).startswith("digest-")
    ]
    assert len(digest_uploads) == 1
    assert digest_uploads[0]["with"]["name"] == (
        "digest-${{ matrix.target.service }}-${{ matrix.architecture.name }}"
    )
    merge_downloads = [
        step
        for step in _job_steps(merge_job)
        if str(step.get("uses", "")).startswith("actions/download-artifact@")
    ]
    # One job publishes every target; each digest artifact keeps its own
    # directory so a target only ever takes its own two architecture digests.
    assert "strategy" not in merge_job
    assert "manifest" not in jobs
    assert [(step.get("with") or {}).get("pattern") for step in merge_downloads] == ["digest-*"]
    assert not any((step.get("with") or {}).get("merge-multiple") for step in merge_downloads)
    manifest_step = _step_with_id(_job_steps(merge_job), "manifest")
    assert manifest_step["env"]["TARGETS"] == "${{ inputs.targets }}"
    manifest_script = manifest_step["run"]
    assert "docker buildx imagetools create" in manifest_script
    assert '"digests/digest-$service-$arch"/*' in manifest_script
    upload = _step_using(_job_steps(merge_job), "actions/upload-artifact@")
    assert upload["with"]["name"] == "generated-service-images"

    scan_step = _step_named(build_steps, "Scan immutable architecture digest")
    assert scan_step["env"]["PLATFORM"] == "${{ matrix.architecture.platform }}"
    scan_script = scan_step["run"]
    assert 'image --platform "$PLATFORM"' in scan_script
    assert '-v "$PWD:/work" -w /work' in scan_script
    report_arg = (
        '"/work/security-reports/${{ matrix.target.service }}-${{ matrix.architecture.name }}.json"'
    )
    assert report_arg in scan_script
    assert "apply-policy" in scan_script


def test_container_security_replaces_legacy_remote_image_scan() -> None:
    workflow = (REPO_ROOT / ".github/workflows/ci.yml").read_text(encoding="utf-8")
    container_workflow = (REPO_ROOT / ".github/workflows/container-security.yml").read_text(
        encoding="utf-8"
    )

    assert "generated-container-checks" not in workflow
    assert "--allow-vulnerable-image" not in workflow
    assert "--remote-images" not in workflow
    assert "Validate generated Dockerfiles and Compose configuration" in container_workflow
    assert "docker build" not in container_workflow
    assert "aquasec/trivy" not in container_workflow


def test_every_published_dockerfile_rebuilds_its_runtime_stage_uncached() -> None:
    """Publication skips the cache only for a stage named ``runtime``.

    A Dockerfile whose final stage has another name reuses a cached apt/apk
    upgrade layer forever, so fixed OS CVEs never reach the published image
    and the container vulnerability policy fails the release.
    """
    workflow = yaml.safe_load(
        (REPO_ROOT / ".github/workflows/build-service-images.yml").read_text(encoding="utf-8")
    )
    build_step = _step_using(_job_steps(workflow["jobs"]["build"]), "docker/build-push-action@")
    assert build_step["with"]["no-cache-filters"].split() == ["runtime"]

    dockerfiles = sorted((REPO_ROOT / "packages").glob("*/src/**/Dockerfile"))
    assert len(dockerfiles) >= 5
    for dockerfile in dockerfiles:
        stages = [
            line.split()
            for line in dockerfile.read_text(encoding="utf-8").splitlines()
            if line.upper().startswith("FROM ")
        ]
        final = stages[-1]
        assert len(final) == 4 and final[2].upper() == "AS" and final[3] == "runtime", (
            f"{dockerfile.relative_to(REPO_ROOT)}: final stage must be named 'runtime'"
        )
