"""Focused contracts for the container waiver and scan-policy helper.

Validates waiver rules (expiry, length, duplicates), the allow-only-waived-
unfixed-findings policy, affected-image selection from changed paths, upstream runtime inventory provenance, and that image
candidate upgrades require a Pareto improvement.
"""

from __future__ import annotations

import datetime as dt
import hashlib
import importlib.util
import json
import re
import sys
from pathlib import Path

import pytest
import yaml

REPO_ROOT = Path(__file__).resolve().parents[2]
_spec = importlib.util.spec_from_file_location(
    "container_security", REPO_ROOT / "scripts" / "container_security.py"
)
assert _spec and _spec.loader
container_security = importlib.util.module_from_spec(_spec)
sys.modules["container_security"] = container_security
_spec.loader.exec_module(container_security)


def _published_images_by_service() -> dict[str, str]:
    support_manifest = json.loads(
        (REPO_ROOT / "registry/support/v1.json").read_text(encoding="utf-8")
    )
    release_images = {
        entry["name"]: entry["image_reference"]
        for entry in support_manifest["release_set"]["services"]
    }
    images = {
        service: release_images[service]
        for service in ("phlo-api", "dagster", "dagster-daemon", "minio", "observatory")
    }
    # The optional notebook kernel host is versioned with phlo-api, outside the release set.
    images["phlo-notebook-kernels"] = images["phlo-api"].replace(
        "/phlo-api:", "/phlo-notebook-kernels:"
    )
    # The preview orchestrators are versioned with their packages, outside the release set.
    airflow = yaml.safe_load(
        (REPO_ROOT / "packages/phlo-airflow/src/phlo_airflow/service.yaml").read_text(
            encoding="utf-8"
        )
    )
    images["airflow"] = container_security._image_default(airflow["image"])
    dbos = yaml.safe_load(
        (REPO_ROOT / "packages/phlo-dbos/src/phlo_dbos/service.yaml").read_text(encoding="utf-8")
    )
    images["dbos-worker"] = container_security._image_default(dbos["image"])
    return images


def _waiver(**overrides: object) -> dict[str, object]:
    waiver: dict[str, object] = {
        "id": "CW-001",
        "image": "ghcr.io/phlohouse/phlo-api:1",
        "vulnerability_id": "CVE-2026-0001",
        "severity": "HIGH",
        "reachability": "not reachable",
        "rationale": "Upstream has no fix.",
        "compensating_control": "Network isolation.",
        "owner": "platform@example.test",
        "approval": "Security Team",
        "approval_date": "2026-08-01",
        "expiry_date": "2026-08-15",
        "remediation_issue": "https://example.test/issues/1",
    }
    waiver.update(overrides)
    return waiver


def test_pr_waiver_validation_is_structural_but_monitoring_still_rejects_expiry() -> None:
    today = dt.date(2026, 9, 6)
    assert container_security.validate_waivers([_waiver()], today, check_expiry=False) == []
    assert any(
        "expired" in error for error in container_security.validate_waivers([_waiver()], today)
    )
    assert container_security.validate_waivers([_waiver(owner="")], today, check_expiry=False)
    renewal = _waiver(id="CW-002", approval_date="2026-09-01", expiry_date="2026-09-15")
    assert (
        container_security.validate_waivers([_waiver(), renewal], today, check_expiry=False) == []
    )


def test_waiver_validation_rejects_expired_long_and_duplicate_entries() -> None:
    errors = container_security.validate_waivers(
        [
            _waiver(expiry_date="2026-07-31"),
            _waiver(id="CW-002", expiry_date="2026-09-01"),
            _waiver(id="CW-003"),
        ],
        dt.date(2026, 8, 1),
    )
    assert any("expired" in error for error in errors)
    assert any("exceeds 30 days" in error for error in errors)
    assert any("duplicate active image/finding" in error for error in errors)


def test_policy_blocks_fixable_and_warns_on_unfixed_findings() -> None:
    report = {
        "Results": [
            {
                "Vulnerabilities": [
                    {"VulnerabilityID": "CVE-2026-0001", "Severity": "HIGH", "FixedVersion": ""},
                    {
                        "VulnerabilityID": "CVE-2026-0002",
                        "Severity": "CRITICAL",
                        "FixedVersion": "2.0",
                    },
                    {"VulnerabilityID": "CVE-2026-0003", "Severity": "LOW", "FixedVersion": "2.0"},
                ]
            }
        ]
    }
    errors, warnings = container_security.apply_policy(report, "ghcr.io/phlohouse/phlo-api:1", [])
    assert errors == ["ghcr.io/phlohouse/phlo-api:1: fixable CRITICAL CVE-2026-0002 (fixed in 2.0)"]
    assert warnings == [
        "ghcr.io/phlohouse/phlo-api:1: unfixed HIGH CVE-2026-0001 inherited from upstream"
    ]


def test_affected_images_ignores_docs_and_selects_changed_service() -> None:
    assert container_security.affected_images(["docs/index.md"], REPO_ROOT) == {"include": []}
    images = _published_images_by_service()
    targets = container_security.affected_images(
        ["packages/phlo-api/src/phlo_api/Dockerfile"], REPO_ROOT
    )["include"]
    assert targets == [
        {
            "service": "phlo-api",
            "image": images["phlo-api"],
            "package": "packages/phlo-api",
            "context": "packages/phlo-api",
            "dockerfile": "src/phlo_api/Dockerfile",
        }
    ]


def test_affected_images_selects_exact_unique_fleet_for_all_and_broad_changes() -> None:
    images = _published_images_by_service()
    expected = {
        ("airflow", images["airflow"]),
        ("phlo-api", images["phlo-api"]),
        ("dagster", images["dagster"]),
        ("dbos-worker", images["dbos-worker"]),
        ("minio", images["minio"]),
        ("observatory", images["observatory"]),
    }
    all_targets = container_security.affected_images(["pyproject.toml"], REPO_ROOT)["include"]
    security_targets = container_security.affected_images(
        ["scripts/container_security.py"], REPO_ROOT
    )["include"]

    assert {(target["service"], target["image"]) for target in all_targets} == expected
    assert security_targets == all_targets


@pytest.mark.parametrize(
    "path,expected",
    [
        ("docs/index.md", set()),
        ("security/container-waivers.yml", set()),
        ("scripts/container_security.py", set()),
        ("packages/phlo-minio/tests/test_minio_plugin.py", set()),
        ("src/phlo/cli/main.py", {"phlo-api", "dagster", "airflow", "dbos-worker"}),
        ("uv.lock", {"phlo-api", "dagster", "airflow", "dbos-worker"}),
        ("pyproject.toml", {"phlo-api", "dagster", "airflow", "dbos-worker"}),
        (
            "packages/phlo-iceberg/src/phlo_iceberg/catalog.py",
            {"phlo-api", "dagster", "airflow", "dbos-worker"},
        ),
        (
            "packages/phlo-minio/src/phlo_minio/Dockerfile",
            {"minio", "phlo-api", "dagster", "airflow", "dbos-worker"},
        ),
        (
            "packages/phlo-minio/src/phlo_minio/minio-setup.yaml",
            {"minio", "phlo-api", "dagster", "airflow", "dbos-worker"},
        ),
        (
            "packages/phlo-observatory/src/phlo_observatory/package-lock.json",
            {"observatory", "phlo-api", "dagster", "airflow", "dbos-worker"},
        ),
    ],
)
def test_pr_scan_selection_tracks_build_inputs_without_unrelated_images(path, expected) -> None:
    targets = container_security.affected_images([path], REPO_ROOT, build_inputs_only=True)
    assert {target["service"] for target in targets["include"]} == expected


def test_upstream_runtime_inventory_is_complete_deduplicated_and_provenanced() -> None:
    inventory = container_security.upstream_runtime_inventory(REPO_ROOT)
    image_documents = []
    for path in sorted((REPO_ROOT / "packages").glob("*/src/**/*.yaml")):
        document = container_security._load_yaml(path.read_text(encoding="utf-8"))
        if isinstance(document, dict) and "image" in document:
            image_documents.append((path.relative_to(REPO_ROOT).as_posix(), document))
    build_arg_paths = {
        path for path, document in image_documents if isinstance(document.get("build"), dict)
    }
    expected_sources: dict[str, list[str]] = {}
    skipped_published_paths: list[str] = []
    for path, document in image_documents:
        if path in build_arg_paths:
            continue
        reference = document["image"]
        if reference.startswith("${") and ":-" in reference and reference.endswith("}"):
            reference = reference.split(":-", 1)[1][:-1]
        if reference.startswith("ghcr.io/phlohouse/phlo-"):
            skipped_published_paths.append(path)
            continue
        expected_sources.setdefault(reference, []).append(path)
    derived_source_count = sum(len(sources) for sources in expected_sources.values())

    assert inventory["version"] == 1
    assert len(image_documents) == (
        len(build_arg_paths) + len(skipped_published_paths) + derived_source_count
    )
    assert len(inventory["images"]) == len(expected_sources)
    assert {image["reference"] for image in inventory["images"]} == set(expected_sources)
    assert sum(len(image["sources"]) for image in inventory["images"]) == derived_source_count
    assert inventory["images"] == sorted(inventory["images"], key=lambda item: item["reference"])
    for image in inventory["images"]:
        assert re.fullmatch(r".+:[^@]+@sha256:[0-9a-f]{64}", image["reference"])
        assert not image["reference"].startswith("ghcr.io/phlohouse/phlo-")
        assert re.fullmatch(r"[0-9a-f]{64}\.json", image["report"])
        assert image["sources"] == sorted(
            image["sources"], key=lambda source: (source["path"], source["service"])
        )

    clickhouse = next(
        image for image in inventory["images"] if image["reference"].startswith("clickhouse/")
    )
    assert len(clickhouse["sources"]) == 2
    assert {source["env"] for source in clickhouse["sources"]} == {"CLICKHOUSE_IMAGE"}


@pytest.mark.parametrize(
    "image,build,error",
    [
        ("alpine:3.24", None, "immutable tag and digest"),
        ("alpine@sha256:" + "a" * 64, None, "immutable tag and digest"),
        ("alpine:3.24@sha256:ABC", None, "immutable tag and digest"),
        ("${IMAGE-alpine:3.24@sha256:" + "a" * 64 + "}", None, "environment default"),
        (123, None, "image must be a string"),
        ("alpine:3.24", {"context": "."}, ""),
    ],
)
def test_upstream_runtime_inventory_rejects_malformed_runtime_images(
    tmp_path: Path, image: object, build: object, error: str
) -> None:
    service_dir = tmp_path / "packages/example/src/example"
    service_dir.mkdir(parents=True)
    document: dict[str, object] = {"name": "example", "image": image}
    if build is not None:
        document["build"] = build
    (service_dir / "service.yaml").write_text(yaml.safe_dump(document), encoding="utf-8")

    if build is not None:
        assert container_security.upstream_runtime_inventory(tmp_path) == {
            "version": 1,
            "images": [],
        }
    else:
        with pytest.raises(ValueError, match=error):
            container_security.upstream_runtime_inventory(tmp_path)


def _trivy_report(*findings: dict[str, object]) -> dict[str, object]:
    return {"SchemaVersion": 2, "Results": [{"Target": "fixture", "Vulnerabilities": findings}]}


def test_upstream_candidate_comparison_requires_pareto_improvement_and_reports_id_deltas(
    tmp_path: Path,
) -> None:
    base = "alpine:3.23@sha256:" + "a" * 64
    candidate = "alpine:3.24@sha256:" + "b" * 64
    manifest = {
        "version": 1,
        "images": [
            {
                "base": base,
                "candidate": candidate,
                "base_report": hashlib.sha256(base.encode()).hexdigest() + ".json",
                "candidate_report": hashlib.sha256(candidate.encode()).hexdigest() + ".json",
                "sources": [
                    {"path": "packages/a/src/a/service.yaml", "service": "a"},
                    {"path": "packages/b/src/b/service.yaml", "service": "b"},
                ],
            }
        ],
    }
    base_reports = tmp_path / "base"
    candidate_reports = tmp_path / "candidate"
    base_reports.mkdir()
    candidate_reports.mkdir()
    (base_reports / manifest["images"][0]["base_report"]).write_text(
        json.dumps(
            _trivy_report(
                {"VulnerabilityID": "CVE-1", "Severity": "CRITICAL", "FixedVersion": ""},
                {"VulnerabilityID": "CVE-2", "Severity": "HIGH", "FixedVersion": "2"},
                {"VulnerabilityID": "CVE-3", "Severity": "HIGH", "FixedVersion": ""},
            )
        ),
        encoding="utf-8",
    )
    (candidate_reports / manifest["images"][0]["candidate_report"]).write_text(
        json.dumps(
            _trivy_report(
                {"VulnerabilityID": "CVE-2", "Severity": "HIGH", "FixedVersion": "2"},
                {"VulnerabilityID": "CVE-4", "Severity": "LOW", "FixedVersion": "3"},
            )
        ),
        encoding="utf-8",
    )

    summary, errors = container_security.compare_upstream_candidate_reports(
        manifest, base_reports, candidate_reports
    )

    assert errors == []
    assert "| CRITICAL | 1 | 0 | 1 | 0 |" in summary
    assert "| HIGH | 2 | 1 | 2 | 1 |" in summary
    assert "Added IDs: `CVE-4`" in summary
    assert "Removed IDs: `CVE-1`, `CVE-3`" in summary
    assert "Unchanged IDs: `CVE-2`" in summary


@pytest.mark.parametrize(
    ("base_findings", "candidate_findings"),
    [
        (
            [{"VulnerabilityID": "CVE-1", "Severity": "CRITICAL", "FixedVersion": ""}],
            [{"VulnerabilityID": "CVE-2", "Severity": "CRITICAL", "FixedVersion": ""}],
        ),
        (
            [{"VulnerabilityID": "CVE-1", "Severity": "HIGH", "FixedVersion": ""}],
            [
                {"VulnerabilityID": "CVE-1", "Severity": "HIGH", "FixedVersion": ""},
                {"VulnerabilityID": "CVE-2", "Severity": "HIGH", "FixedVersion": ""},
            ],
        ),
    ],
)
def test_upstream_candidate_comparison_rejects_equal_or_worse_critical_high(
    tmp_path: Path,
    base_findings: list[dict[str, object]],
    candidate_findings: list[dict[str, object]],
) -> None:
    base = "alpine:3.23@sha256:" + "a" * 64
    candidate = "alpine:3.24@sha256:" + "b" * 64
    manifest = {
        "version": 1,
        "images": [
            {
                "base": base,
                "candidate": candidate,
                "base_report": hashlib.sha256(base.encode()).hexdigest() + ".json",
                "candidate_report": hashlib.sha256(candidate.encode()).hexdigest() + ".json",
                "sources": [{"path": "packages/a/src/a/service.yaml", "service": "a"}],
            }
        ],
    }
    base_reports = tmp_path / "base"
    candidate_reports = tmp_path / "candidate"
    base_reports.mkdir()
    candidate_reports.mkdir()
    (base_reports / manifest["images"][0]["base_report"]).write_text(
        json.dumps(_trivy_report(*base_findings)), encoding="utf-8"
    )
    (candidate_reports / manifest["images"][0]["candidate_report"]).write_text(
        json.dumps(_trivy_report(*candidate_findings)), encoding="utf-8"
    )

    _, errors = container_security.compare_upstream_candidate_reports(
        manifest, base_reports, candidate_reports
    )

    assert errors == [f"{candidate}: candidate does not strictly improve CRITICAL/HIGH findings"]


def test_upstream_runtime_candidates_reject_cross_repository_replacements(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    path = "packages/example/src/example/service.yaml"
    base = "alpine:3.23@sha256:" + "a" * 64
    candidate = "busybox:1.37@sha256:" + "b" * 64

    def check_output(command: list[str], *, text: bool) -> str:
        if command[:3] == ["git", "diff", "--name-only"]:
            return path + "\n"
        if command == ["git", "show", f"base:{path}"]:
            return f"name: example\nimage: ${{IMAGE:-{base}}}\n"
        if command == ["git", "show", f"head:{path}"]:
            return f"name: example\nimage: ${{IMAGE:-{candidate}}}\n"
        raise AssertionError(f"unexpected command: {command!r}")

    monkeypatch.setattr(container_security.subprocess, "check_output", check_output)

    with pytest.raises(ValueError, match="must retain upstream repository alpine; got busybox"):
        container_security.upstream_runtime_candidates("base", "head")


def test_an_active_waiver_defers_a_fixable_finding_until_it_expires() -> None:
    import datetime as dt

    report = {
        "Results": [
            {
                "Vulnerabilities": [
                    {
                        "VulnerabilityID": "CVE-2026-0002",
                        "Severity": "CRITICAL",
                        "FixedVersion": "2.0",
                    }
                ]
            }
        ]
    }
    waiver = {
        "id": "api-cve-2026-0002",
        "image": "ghcr.io/phlohouse/phlo-api",
        "vulnerability_id": "CVE-2026-0002",
        "approval_date": "2026-11-20",
        "expiry_date": "2026-12-10",
    }
    image = "ghcr.io/phlohouse/phlo-api:1"
    errors, warnings = container_security.apply_policy(
        report, image, [waiver], dt.date(2026, 11, 25)
    )
    assert errors == []
    assert warnings == [f"{image}: fixable CRITICAL CVE-2026-0002 deferred by an active waiver"]
    errors, _ = container_security.apply_policy(report, image, [waiver], dt.date(2026, 12, 11))
    assert errors == [f"{image}: fixable CRITICAL CVE-2026-0002 (fixed in 2.0)"]


def test_a_waiver_on_a_published_image_covers_its_development_build() -> None:
    import datetime as dt

    report = {
        "Results": [
            {
                "Vulnerabilities": [
                    {
                        "VulnerabilityID": "CVE-2026-0003",
                        "Severity": "HIGH",
                        "FixedVersion": "1.1",
                    }
                ]
            }
        ]
    }
    waiver = {
        "id": "observatory-cve-2026-0003",
        "image": "ghcr.io/phlohouse/phlo-observatory",
        "vulnerability_id": "CVE-2026-0003",
        "approval_date": "2026-12-18",
        "expiry_date": "2026-12-25",
    }
    today = dt.date(2026, 12, 20)
    candidate = "ghcr.io/phlohouse/phlo-observatory-development:abc123@sha256:" + "0" * 64
    errors, _ = container_security.apply_policy(report, candidate, [waiver], today)
    assert errors == []
    other = "ghcr.io/phlohouse/phlo-api-development:abc123"
    errors, _ = container_security.apply_policy(report, other, [waiver], today)
    assert errors == [f"{other}: fixable HIGH CVE-2026-0003 (fixed in 1.1)"]


@pytest.mark.parametrize(
    ("text", "said"),
    [
        ("version: [", "cannot parse waiver register"),
        ("version: 2\nwaivers: []\n", "must be a mapping with version: 1"),
        ("version: 1\nwaivers: none\n", "must contain a waivers list"),
        ("version: 1\nwaivers: [CW-001]\n", "every waiver must be a mapping"),
    ],
)
def test_a_register_that_cannot_be_read_is_refused(tmp_path: Path, text: str, said: str) -> None:
    register = tmp_path / "waivers.yml"
    register.write_text(text, encoding="utf-8")
    with pytest.raises(ValueError, match=said):
        container_security.load_waivers(register)


@pytest.mark.parametrize(
    ("changes", "said"),
    [
        ({"owner": ""}, "CW-001: missing required fields: owner"),
        ({"severity": "MEDIUM"}, "CW-001: severity must be HIGH or CRITICAL"),
        ({"expiry_date": "soon"}, "CW-001.expiry_date must be an ISO date"),
        ({"expiry_date": 20260815}, "CW-001.expiry_date must be an ISO date"),
        (
            {"expiry_date": dt.datetime(2026, 7, 31, tzinfo=dt.UTC)},
            "CW-001: expiry_date precedes approval_date",
        ),
    ],
)
def test_waiver_validation_names_what_is_wrong(changes: dict[str, object], said: str) -> None:
    errors = container_security.validate_waivers([_waiver(**changes)], dt.date(2026, 7, 31))
    assert errors == [said]


def test_the_waiver_report_sorts_waivers_by_how_long_they_last() -> None:
    report = container_security.render_waivers(
        [
            _waiver(id="LONG", expiry_date="2026-08-30"),
            _waiver(id="WEEK", expiry_date="2026-08-17"),
            _waiver(id="OVER", expiry_date="2026-08-09"),
            _waiver(id="NO-DATE", expiry_date="soon"),
        ],
        dt.date(2026, 8, 10),
    )
    active, expiring, expired = (
        re.findall(r"^\| ([A-Z-]+) \| ghcr", part, re.MULTILINE)
        for part in report.split("\n## ")[1:]
    )
    assert (active, expiring, expired) == (["LONG"], ["WEEK"], ["OVER", "NO-DATE"])
    assert container_security.render_waivers([]).count("None.") == 3


def test_the_commands_fail_a_check_and_say_why(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    register = tmp_path / "waivers.yml"
    report = tmp_path / "report.json"

    def run(*arguments: str) -> int:
        monkeypatch.setattr(sys, "argv", ["container_security.py", *arguments])
        return container_security.main()

    def finding(**fields: str) -> None:
        found = {"VulnerabilityID": "CVE-2026-0001", "Severity": "HIGH", **fields}
        report.write_text(json.dumps({"Results": [{"Vulnerabilities": [found]}]}))

    register.write_text(yaml.safe_dump({"version": 1, "waivers": [_waiver()]}), encoding="utf-8")
    check = ("validate-waivers", "--register", str(register))
    assert run(*check, "--structural-only") == 0
    assert run(*check) == 1
    assert "- CW-001: waiver expired on 2026-08-15" in capsys.readouterr().err

    output = tmp_path / "waivers.md"
    assert run("render-waivers", "--register", str(register), "--output", str(output)) == 0
    assert "| CW-001 |" in output.read_text(encoding="utf-8")

    judge = ("apply-policy", "--register", str(register), "--report", str(report))
    judge += ("--image", "ghcr.io/phlohouse/phlo-api:1")
    finding()
    assert run(*judge) == 0
    assert "unfixed HIGH CVE-2026-0001" in capsys.readouterr().out
    finding(FixedVersion="2.0")
    assert run(*judge) == 1
    assert "fixable HIGH CVE-2026-0001 (fixed in 2.0)" in capsys.readouterr().err
