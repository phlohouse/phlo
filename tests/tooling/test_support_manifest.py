"""Tests for the machine-readable v1 support boundary.

The checked-in registry/support/v1.json manifest must validate against
the repository inventory, stay byte-identical to the packaged copy, and
enforce its rules: release-set metadata derived from package sources,
v1-only schema compatibility, maturity-gated promotions, and no
deletions of required capabilities still referenced elsewhere.
"""

from __future__ import annotations

import importlib.util
import json
import shutil
from pathlib import Path

import pytest

ROOT = Path(__file__).parents[2]
MANIFEST_PATH = ROOT / "registry/support/v1.json"
PACKAGED_MANIFEST_PATH = ROOT / "src/phlo/support_data/v1.json"
FIXTURE_DIR = ROOT / "tests/fixtures/support_manifest"
VALIDATOR_PATH = ROOT / "scripts/validate_support_manifest.py"
SPEC = importlib.util.spec_from_file_location("support_manifest_validator", VALIDATOR_PATH)
assert SPEC and SPEC.loader
VALIDATOR = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(VALIDATOR)
validate_manifest = VALIDATOR.validate_manifest
service_inventory_at = VALIDATOR._service_inventory_at


def _manifest() -> dict[str, object]:
    return json.loads(MANIFEST_PATH.read_text(encoding="utf-8"))


def _package(manifest: dict[str, object], name: str) -> dict[str, object]:
    packages = manifest["packages"]
    assert isinstance(packages, list)
    entry = next(package for package in packages if package["name"] == name)
    assert isinstance(entry, dict)
    return entry


# Build a disposable mirror of the repository layout so the validator can be
# run against mutated manifests: symlinks keep inventory and classifier reads
# pointed at the real workspace, while docs/ is copied so evidence checks
# never touch the live tree.
def _linked_repo(tmp_path: Path) -> Path:
    for name in (".github", "packages", "registry", "src"):
        (tmp_path / name).symlink_to(ROOT / name, target_is_directory=True)
    shutil.copytree(ROOT / "docs", tmp_path / "docs")
    shutil.copy2(ROOT / "README.md", tmp_path / "README.md")
    (tmp_path / "pyproject.toml").symlink_to(ROOT / "pyproject.toml")
    return tmp_path


def test_checked_in_manifest_matches_schema_and_repository_inventory() -> None:
    assert validate_manifest(_manifest()) == []


def test_packaged_manifest_exactly_matches_the_registry_manifest() -> None:
    assert PACKAGED_MANIFEST_PATH.read_bytes() == MANIFEST_PATH.read_bytes()


def test_release_set_package_versions_and_service_images_are_derived_from_metadata() -> None:
    manifest = _manifest()
    manifest["release_set"]["packages"][0]["version"] = "0.0.0"
    manifest["release_set"]["services"][0]["image_reference"] = "example:latest"

    errors = validate_manifest(manifest)

    assert any("release_set package 'phlo' version" in error for error in errors)
    assert any("release_set service 'dagster' image_reference" in error for error in errors)


def test_release_set_rejects_duplicate_package_and_service_names() -> None:
    manifest = _manifest()
    manifest["release_set"]["packages"].append(manifest["release_set"]["packages"][0])
    manifest["release_set"]["services"].append(manifest["release_set"]["services"][0])

    errors = validate_manifest(manifest)

    assert "release_set.packages contains duplicate package names" in errors
    assert "release_set.services contains duplicate service names" in errors


@pytest.mark.parametrize("left_out", ["phlo-trino", "phlo-kafka"])
def test_release_set_must_include_every_manifest_package(left_out: str) -> None:
    """Core or not, every workspace package publishes with each release."""
    manifest = _manifest()
    manifest["release_set"]["packages"] = [
        entry for entry in manifest["release_set"]["packages"] if entry["name"] != left_out
    ]

    errors = validate_manifest(manifest)

    assert f"release_set.packages must include every manifest package: ['{left_out}']" in errors


def test_release_set_may_publish_non_core_manifest_packages_without_promoting_them() -> None:
    manifest = _manifest()
    names = {entry["name"] for entry in manifest["release_set"]["packages"]}

    assert "phlo-transform" in names
    assert _package(manifest, "phlo-transform")["scope"] == "outside_v1"
    assert validate_manifest(manifest) == []


def test_release_set_rejects_packages_absent_from_the_package_manifest() -> None:
    manifest = _manifest()
    manifest["release_set"]["packages"].append({"name": "phlo-unknown", "version": "0.1.0"})

    errors = validate_manifest(manifest)

    assert (
        "release_set.packages names packages absent from the package manifest: ['phlo-unknown']"
        in errors
    )


def test_release_set_configuration_schema_version_matches_source() -> None:
    manifest = _manifest()
    manifest["release_set"]["schemas"]["configuration"]["version"] = "2"

    errors = validate_manifest(manifest)

    assert "release_set configuration version does not match CONFIG_SCHEMA_VERSION" in errors


def test_schema_version_is_compatible_only_at_v1() -> None:
    manifest = _manifest()
    manifest["schema_version"] = "2.0"

    errors = validate_manifest(manifest)

    assert any("schema_version" in error for error in errors)


def test_preview_package_cannot_be_promoted_without_matching_maturity() -> None:
    manifest = _manifest()
    override = json.loads((FIXTURE_DIR / "preview-as-supported.json").read_text(encoding="utf-8"))
    _package(manifest, override["name"]).update(override)

    errors = validate_manifest(manifest)

    assert any("current_maturity contradicts target_status" in error for error in errors)


def test_unknown_scope_classification_fails_schema_validation() -> None:
    manifest = _manifest()
    override = json.loads((FIXTURE_DIR / "unknown-scope.json").read_text(encoding="utf-8"))
    _package(manifest, override["name"]).update(override)

    errors = validate_manifest(manifest)

    assert any("unknown value 'not-a-real-scope'" in error for error in errors)


def test_unsupported_package_addition_fails_inventory_validation() -> None:
    manifest = _manifest()
    addition = json.loads((FIXTURE_DIR / "unsupported-addition.json").read_text(encoding="utf-8"))
    manifest["packages"] = [*manifest["packages"], addition]

    errors = validate_manifest(manifest)

    assert any("absent from the workspace" in error for error in errors)


@pytest.mark.parametrize(
    "capability",
    ["mandatory_authorization", "dlt_ingestion"],
    ids=["required", "implemented-blessed"],
)
def test_capability_cannot_be_deleted_with_references(capability: str) -> None:
    manifest = _manifest()
    manifest["capabilities"] = [
        item for item in manifest["capabilities"] if item["name"] != capability
    ]
    for profile in manifest["profiles"].values():
        profile["components"] = [
            component
            for component in profile["components"]
            if component != f"capability:{capability}"
        ]
    manifest["gates"]["components"] = [
        item
        for item in manifest["gates"]["components"]
        if item["name"] != f"capability:{capability}"
    ]

    errors = validate_manifest(manifest)

    assert any(capability in error and "absent" in error for error in errors)


def test_unapproved_capability_addition_is_rejected() -> None:
    manifest = _manifest()
    addition = dict(manifest["capabilities"][0])
    addition["name"] = "arbitrary_production_capability"
    manifest["capabilities"].append(addition)
    manifest["profiles"]["blessed_core"]["components"].append(
        "capability:arbitrary_production_capability"
    )

    errors = validate_manifest(manifest)

    assert any("not in the approved v1 capability set" in error for error in errors)


def test_required_blessed_core_profile_cannot_be_deleted() -> None:
    manifest = _manifest()
    del manifest["profiles"]["blessed_core"]

    errors = validate_manifest(manifest)

    assert any("approved profile 'blessed_core' is absent" in error for error in errors)


@pytest.mark.parametrize("profile_name", ["supported_optional", "preview", "development_only"])
def test_approved_profile_cannot_be_deleted(profile_name: str) -> None:
    manifest = _manifest()
    del manifest["profiles"][profile_name]

    errors = validate_manifest(manifest)

    assert any(f"approved profile {profile_name!r} is absent" in error for error in errors)


def test_unapproved_production_ready_profile_is_rejected() -> None:
    manifest = _manifest()
    manifest["profiles"]["production_ready"] = {
        "status": "supported",
        "components": ["package:phlo-kafka"],
        "reason": "An invented production profile must not expand the frozen scope.",
    }

    errors = validate_manifest(manifest)

    assert any(
        "profile 'production_ready' is not in the approved profile set" in error for error in errors
    )


def test_profile_status_must_match_its_classification() -> None:
    manifest = _manifest()
    manifest["profiles"]["preview"]["status"] = "supported"

    errors = validate_manifest(manifest)

    assert any(
        "profile 'preview' status must be 'available_without_v1_guarantee'" in error
        for error in errors
    )


def test_preview_component_cannot_join_supported_optional_profile() -> None:
    manifest = _manifest()
    manifest["profiles"]["supported_optional"]["components"].append("package:phlo-kafka")

    errors = validate_manifest(manifest)

    assert any(
        "profile 'supported_optional' membership does not match" in error for error in errors
    )


def _write_service_package(tmp_path: Path, entry_points: str = "") -> Path:
    package_root = tmp_path / "packages" / "phlo-example"
    package_root.mkdir(parents=True)
    (package_root / "pyproject.toml").write_text(
        f'[project]\nname = "phlo-example"\nversion = "0.1.0"\n{entry_points}',
        encoding="utf-8",
    )
    return package_root


def test_service_inventory_recursively_discovers_nested_companion(tmp_path: Path) -> None:
    package_root = _write_service_package(
        tmp_path,
        '[project.entry-points."phlo.plugins.services"]\nexample = "phlo_example.plugin:Plugin"\n',
    )
    primary_path = package_root / "src" / "phlo_example" / "service.yaml"
    primary_path.parent.mkdir(parents=True)
    primary_path.write_text("name: example\n", encoding="utf-8")
    service_path = package_root / "src" / "phlo_example" / "nested" / "worker-daemon.yaml"
    service_path.parent.mkdir(parents=True)
    service_path.write_text("name: nested-worker\n", encoding="utf-8")

    assert service_inventory_at(tmp_path) == {
        "example": primary_path,
        "nested-worker": service_path,
    }


def test_service_inventory_ignores_companion_without_plugin(tmp_path: Path) -> None:
    package_root = _write_service_package(tmp_path)
    service_path = package_root / "src" / "phlo_example" / "nested" / "worker-daemon.yaml"
    service_path.parent.mkdir(parents=True)
    service_path.write_text("name: nested-worker\n", encoding="utf-8")

    assert service_inventory_at(tmp_path) == {}


def test_service_inventory_ignores_nested_service_yaml(tmp_path: Path) -> None:
    package_root = _write_service_package(
        tmp_path,
        '[project.entry-points."phlo.plugins.services"]\nexample = "phlo_example.plugin:Plugin"\n',
    )
    primary_path = package_root / "src" / "phlo_example" / "service.yaml"
    primary_path.parent.mkdir(parents=True)
    primary_path.write_text("name: example\n", encoding="utf-8")
    nested_path = package_root / "src" / "phlo_example" / "nested" / "service.yaml"
    nested_path.parent.mkdir(parents=True)
    nested_path.write_text("name: nested-service\n", encoding="utf-8")

    assert service_inventory_at(tmp_path) == {"example": primary_path}


def test_service_inventory_ignores_unrelated_named_yaml(tmp_path: Path) -> None:
    package_root = _write_service_package(
        tmp_path,
        '[project.entry-points."phlo.plugins.services"]\nexample = "phlo_example.plugin:Plugin"\n',
    )
    primary_path = package_root / "src" / "phlo_example" / "service.yaml"
    primary_path.parent.mkdir(parents=True)
    primary_path.write_text("name: example\n", encoding="utf-8")
    yaml_path = package_root / "src" / "phlo_example" / "nested" / "values.yaml"
    yaml_path.parent.mkdir(parents=True)
    yaml_path.write_text("name: unrelated\n", encoding="utf-8")

    assert service_inventory_at(tmp_path) == {"example": primary_path}


def test_service_inventory_rejects_registered_custom_primary(tmp_path: Path) -> None:
    package_root = _write_service_package(
        tmp_path,
        '[project.entry-points."phlo.plugins.services"]\ncustom = "phlo_example.plugin:Plugin"\n',
    )
    service_path = package_root / "src" / "phlo_example" / "custom-definition.yaml"
    service_path.parent.mkdir(parents=True)
    service_path.write_text("name: custom\n", encoding="utf-8")

    with pytest.raises(VALIDATOR.ValidationError, match="no runtime-recognized YAML definition"):
        service_inventory_at(tmp_path)


@pytest.mark.parametrize(
    ("evidence", "expected_error"),
    [
        ("docs/does-not-exist.md", "evidence path does not exist"),
        ("README.md#not-a-heading", "evidence anchor does not exist"),
    ],
    ids=["missing-path", "missing-anchor"],
)
def test_temp_repo_rejects_invalid_evidence(
    tmp_path: Path, evidence: str, expected_error: str
) -> None:
    manifest = _manifest()
    _package(manifest, "phlo")["evidence"] = [evidence]

    errors = validate_manifest(manifest, repo_root=_linked_repo(tmp_path))

    assert any(expected_error in error for error in errors)


@pytest.mark.parametrize(
    ("evidence", "expected_error"),
    [
        ("README.md#not-an-existing-heading", "evidence anchor does not exist"),
        ("#made-up", "evidence path must not be empty"),
        ("pyproject.toml#made-up", "evidence fragments are unsupported"),
    ],
    ids=["bad-anchor", "empty-path", "non-markdown-fragment"],
)
def test_manifest_rejects_invalid_evidence_reference(evidence: str, expected_error: str) -> None:
    manifest = _manifest()
    _package(manifest, "phlo")["evidence"] = [evidence]

    errors = validate_manifest(manifest)

    assert any(expected_error in error for error in errors)


def test_temp_repo_rejects_evidence_traversal_to_existing_outside_file(tmp_path: Path) -> None:
    outside = tmp_path.parent / "support-manifest-outside.md"
    outside.write_text("# Outside\n", encoding="utf-8")
    manifest = _manifest()
    _package(manifest, "phlo")["evidence"] = ["../support-manifest-outside.md"]

    errors = validate_manifest(manifest, repo_root=_linked_repo(tmp_path))

    assert any("evidence path" in error and "must not contain '..'" in error for error in errors)


def test_temp_repo_rejects_absolute_evidence_path(tmp_path: Path) -> None:
    outside = tmp_path.parent / "support-manifest-absolute.md"
    outside.write_text("# Outside\n", encoding="utf-8")
    manifest = _manifest()
    _package(manifest, "phlo")["evidence"] = [str(outside)]

    errors = validate_manifest(manifest, repo_root=_linked_repo(tmp_path))

    assert any("evidence path" in error and "must be relative" in error for error in errors)


def test_temp_repo_rejects_evidence_symlink_escape(tmp_path: Path) -> None:
    outside = tmp_path.parent / "support-manifest-symlink.md"
    outside.write_text("# Outside\n", encoding="utf-8")
    (tmp_path / "escaped.md").symlink_to(outside)
    manifest = _manifest()
    _package(manifest, "phlo")["evidence"] = ["escaped.md"]

    errors = validate_manifest(manifest, repo_root=_linked_repo(tmp_path))

    assert any("evidence path" in error and "outside repo_root" in error for error in errors)


def test_temp_repo_rejects_service_source_traversal(tmp_path: Path) -> None:
    outside = tmp_path.parent / "support-manifest-service.yaml"
    outside.write_text("name: escaped-service\n", encoding="utf-8")
    manifest = _manifest()
    service = next(item for item in manifest["services"] if item["name"] == "dagster")
    service["source"] = "../support-manifest-service.yaml"

    errors = validate_manifest(manifest, repo_root=_linked_repo(tmp_path))

    assert any(
        "service 'dagster': source path" in error and "must not contain '..'" in error
        for error in errors
    )


def test_required_capability_cannot_be_marked_planned() -> None:
    manifest = _manifest()
    capability = next(item for item in manifest["capabilities"] if item["name"] == "golden_path_ci")
    capability["target_status"] = "planned"

    errors = validate_manifest(manifest)

    assert any(
        "required v1 capability must use target_status=required" in error for error in errors
    )


def test_gate_status_is_derived_from_applicability_and_checked_evidence() -> None:
    manifest = _manifest()
    component = manifest["gates"]["components"][0]
    component["applicable_gates"] = []
    component["blocked_by"] = []
    component["status"] = "passed"
    component.pop("evidence", None)

    errors = validate_manifest(manifest)

    assert any("has no applicable gates" in error for error in errors)
    assert any("passed without checked evidence" in error for error in errors)


def test_passed_gate_rejects_missing_evidence_path(tmp_path: Path) -> None:
    manifest = _manifest()
    component = manifest["gates"]["components"][0]
    component["applicable_gates"] = []
    component["blocked_by"] = []
    component["status"] = "passed"
    component["evidence"] = ["docs/does-not-exist.md"]

    errors = validate_manifest(manifest, repo_root=_linked_repo(tmp_path))

    assert any(
        "gate component" in error and "evidence path does not exist" in error for error in errors
    )


def test_passed_gate_rejects_stale_evidence_anchor(tmp_path: Path) -> None:
    manifest = _manifest()
    component = manifest["gates"]["components"][0]
    component["applicable_gates"] = []
    component["blocked_by"] = []
    component["status"] = "passed"
    component["evidence"] = ["README.md#not-a-heading"]

    errors = validate_manifest(manifest, repo_root=_linked_repo(tmp_path))

    assert any(
        "gate component" in error and "evidence anchor does not exist" in error for error in errors
    )


def test_passed_gate_rejects_arbitrary_evidence_string() -> None:
    manifest = _manifest()
    component = manifest["gates"]["components"][0]
    component["evidence"] = "evidence claimed by release tooling"

    errors = validate_manifest(manifest)

    assert any("gates.components[0].evidence: expected array" in error for error in errors)


def test_unknown_gate_returns_validation_error_instead_of_raising() -> None:
    manifest = _manifest()
    component = manifest["gates"]["components"][0]
    component["applicable_gates"] = ["not-a-gate"]
    component["blocked_by"] = []

    errors = validate_manifest(manifest)

    assert any("unknown applicable gates" in error for error in errors)


def test_service_package_must_own_discovered_source() -> None:
    manifest = _manifest()
    service = next(item for item in manifest["services"] if item["name"] == "dagster")
    service["package"] = "phlo-api"

    errors = validate_manifest(manifest)

    assert any("dagster" in error and "does not own discovered source" in error for error in errors)


def test_runtime_claim_sets_must_be_disjoint() -> None:
    manifest = _manifest()
    manifest["runtime"]["python"]["supported"].append("3.14+")

    errors = validate_manifest(manifest)

    assert any("must be disjoint" in error for error in errors)


def test_runtime_python_claims_must_match_advertised_classifiers() -> None:
    manifest = _manifest()
    manifest["runtime"]["python"]["advertised_unverified"] = ["3.14"]

    errors = validate_manifest(manifest)

    assert any("must exactly match pyproject classifiers" in error for error in errors)


def test_runtime_supported_python_requires_ci_evidence() -> None:
    manifest = _manifest()
    manifest["runtime"]["python"]["supported"] = ["3.14"]
    manifest["runtime"]["python"]["advertised_unverified"] = []

    errors = validate_manifest(manifest)

    assert any("3.14" in error and "no CI matrix evidence" in error for error in errors)


# ---------------------------------------------------------------------------
# Named-claim reconciliation (issue #628)
# ---------------------------------------------------------------------------

_STALE_PHRASES = [
    "does not expose an authoritative durable per-run report",
    "durable per-run reports remain a planned",
    "required CI does not invoke",
    "Upgrade and recovery are documentation procedures",
    "Automated upgrade and restore drills are deferred",
    "scripts/run_golden_path.py",
]


def _capability(manifest: dict[str, object], name: str) -> dict[str, object]:
    capabilities = manifest["capabilities"]
    assert isinstance(capabilities, list)
    entry = next(item for item in capabilities if item["name"] == name)
    assert isinstance(entry, dict)
    return entry


def test_observatory_run_report_evidence_binds_to_committed_implementation() -> None:
    """The run-report capability cites the retained API and its test, not deleted UI."""
    manifest = _manifest()
    capability = _capability(manifest, "observatory_run_report")
    evidence = set(capability["evidence"])

    assert "packages/phlo-api/src/phlo_api/observatory_api/run_report.py" in evidence
    assert "/reports" in capability["reason"]
    assert "packages/phlo-observatory/src/phlo_observatory/src/routes/_app/reports.tsx" in evidence
    assert "packages/phlo-api/tests/test_observatory_api.py" in evidence
    for path in evidence:
        assert (ROOT / path.split("#", 1)[0]).exists(), f"missing evidence: {path}"
    assert "does not expose" not in capability["reason"]


def test_observatory_package_reason_acknowledges_run_report() -> None:
    """The phlo-observatory package entry must not claim run reports are absent."""
    manifest = _manifest()
    entry = _package(manifest, "phlo-observatory")
    assert "does not expose" not in entry["reason"]


def test_upgrade_restore_evidence_binds_to_recovery_drill_and_ci() -> None:
    """The upgrade_restore capability must cite the drill script, its tests, and CI."""
    manifest = _manifest()
    capability = _capability(manifest, "upgrade_restore")
    evidence = set(capability["evidence"])

    assert "scripts/recovery_drill.py" in evidence
    assert "tests/scripts/test_recovery_drill.py" in evidence
    assert ".github/workflows/integration.yml" in evidence
    for path in evidence:
        assert (ROOT / path.split("#", 1)[0]).exists(), f"missing evidence: {path}"
    ci_text = (ROOT / ".github/workflows/integration.yml").read_text(encoding="utf-8")
    assert "scripts/recovery_drill.py" in ci_text
    assert "documentation procedures" not in capability["reason"]


def test_golden_path_ci_evidence_binds_to_release_golden_path_and_ci() -> None:
    """The golden_path_ci capability must cite release_golden_path.py and CI, not run_golden_path.py."""
    manifest = _manifest()
    capability = _capability(manifest, "golden_path_ci")
    evidence = set(capability["evidence"])

    assert "scripts/release_golden_path.py" in evidence
    assert "tests/scripts/test_release_golden_path.py" in evidence
    assert ".github/workflows/windows-compose-portability.yml" in evidence
    assert "scripts/run_golden_path.py" not in evidence
    for path in evidence:
        assert (ROOT / path.split("#", 1)[0]).exists(), f"missing evidence: {path}"
    ci_text = (ROOT / ".github/workflows/windows-compose-portability.yml").read_text(
        encoding="utf-8"
    )
    assert "test_release_golden_path" in ci_text
    assert "does not invoke" not in capability["reason"]


def test_named_claim_validator_catches_stale_run_report_reason() -> None:
    manifest = _manifest()
    _capability(manifest, "observatory_run_report")["reason"] = (
        "The Observatory surface does not expose an authoritative durable per-run report API."
    )

    errors = validate_manifest(manifest)

    assert any("stale phrase" in error and "observatory_run_report" in error for error in errors)


def test_named_claim_validator_catches_stale_upgrade_restore_reason() -> None:
    manifest = _manifest()
    _capability(manifest, "upgrade_restore")["reason"] = (
        "Upgrade and recovery are documentation procedures until tested."
    )

    errors = validate_manifest(manifest)

    assert any("stale phrase" in error and "upgrade_restore" in error for error in errors)


def test_named_claim_validator_catches_stale_golden_path_reason() -> None:
    manifest = _manifest()
    _capability(manifest, "golden_path_ci")["reason"] = (
        "The real golden-path script exists but required CI does not invoke it."
    )

    errors = validate_manifest(manifest)

    assert any("stale phrase" in error and "golden_path_ci" in error for error in errors)


def test_named_claim_validator_catches_missing_required_evidence() -> None:
    manifest = _manifest()
    _capability(manifest, "golden_path_ci")["evidence"] = [
        "scripts/run_golden_path.py",
        ".github/workflows/ci.yml",
    ]

    errors = validate_manifest(manifest)

    assert any(
        "evidence must include" in error and "release_golden_path.py" in error for error in errors
    )
    assert any(
        "evidence must not include" in error and "run_golden_path.py" in error for error in errors
    )


def test_named_claim_validator_catches_workflow_command_regression(tmp_path: Path) -> None:
    """If CI stops invoking the recovery drill, the validator must fail."""
    manifest = _manifest()
    capabilities = manifest["capabilities"]
    workflows_dir = tmp_path / ".github" / "workflows"
    workflows_dir.mkdir(parents=True)
    ci_text = (ROOT / ".github" / "workflows" / "integration.yml").read_text(encoding="utf-8")
    (workflows_dir / "integration.yml").write_text(
        ci_text.replace("scripts/recovery_drill.py", "scripts/removed.py"),
        encoding="utf-8",
    )

    errors = VALIDATOR._validate_named_claim_bindings(capabilities, repo_root=tmp_path)

    assert any("does not invoke" in error and "recovery_drill.py" in error for error in errors)


def test_no_stale_support_phrases_in_manifest_or_docs() -> None:
    """The stale phrases identified in issue #628 must not regress."""
    check_paths = [
        ROOT / "registry" / "support" / "v1.json",
        ROOT / "packages" / "phlo-observatory" / "README.md",
    ]
    # Dated point-in-time records (plans, handoffs, proposals, ADRs) preserve
    # history; old paths and superseded claims there are records, not current
    # support claims. Living operator docs stay scanned.
    for doc_file in (ROOT / "docs").rglob("*.md"):
        relative = doc_file.relative_to(ROOT)
        if relative.parts[:2] in (
            ("docs", "plans"),
            ("docs", "handoffs"),
            ("docs", "architecture"),
        ):
            continue
        head = doc_file.read_text(encoding="utf-8", errors="replace")[:512]
        if any(line.startswith("Date:") for line in head.splitlines()):
            continue
        check_paths.append(doc_file)
    for path in check_paths:
        text = path.read_text(encoding="utf-8")
        for phrase in _STALE_PHRASES:
            assert phrase not in text, f"stale phrase {phrase!r} found in {path.relative_to(ROOT)}"


# A gate passes only on production-scope release golden-path evidence
# (docs/reference/release-qualification.md).
PASSED_GATES = {"security", "run_evidence", "maintenance", "upgrade_restore", "golden_path"}


def test_production_ready_remains_false_until_a_release_is_cut() -> None:
    """Passed gates do not make the alpha release production ready."""
    manifest = _manifest()
    assert manifest["current_release"]["production_ready"] is False
    assert manifest["current_release"]["maturity"] == "alpha"
    passed = {gate for gate, value in manifest["gates"]["status"].items() if value == "passed"}
    assert passed == PASSED_GATES
    assert manifest["production"]["status"] == "required_before_release"


def _production_ready_manifest(version: str) -> dict[str, object]:
    """Return the checked-in manifest with every ADR 0053 release gate passed."""
    manifest = _manifest()
    for gate in manifest["gates"]["status"]:
        manifest["gates"]["status"][gate] = "passed"
    for component in manifest["gates"]["components"]:
        component["status"] = "passed"
        component["blocked_by"] = []
        component["evidence"] = ["docs/reference/support-matrix.md"]
    manifest["production"]["status"] = "passed"
    manifest["artifact_pinning"] = "published"
    manifest["current_release"] = {
        "version": version,
        "maturity": "supported",
        "production_ready": True,
    }
    return manifest


_READINESS_ERROR_FRAGMENTS = (
    "production.status must be derived",
    "production_ready requires every required gate",
    "current_release.maturity must be 'supported'",
    "at or above 1.0.0",
)


def _readiness_errors(manifest: dict[str, object]) -> list[str]:
    return [
        error
        for error in validate_manifest(manifest)
        if any(fragment in error for fragment in _READINESS_ERROR_FRAGMENTS)
    ]


def test_gate_backed_production_ready_manifest_validates() -> None:
    manifest = _production_ready_manifest(_manifest()["current_release"]["version"])
    assert validate_manifest(manifest) == []

    not_required = manifest["gates"]["components"][0]
    not_required["applicable_gates"] = []
    not_required["status"] = "not_required"
    assert validate_manifest(manifest) == []

    del not_required["evidence"]
    assert validate_manifest(manifest) == [
        f"gate component {not_required['name']!r} is not_required without checked evidence"
    ]


def test_version_1_0_requires_production_ready_manifest() -> None:
    assert _readiness_errors(_production_ready_manifest("1.0.0")) == []

    manifest = _production_ready_manifest("1.0.0")
    manifest["current_release"]["production_ready"] = False
    manifest["current_release"]["maturity"] = "alpha"
    manifest["production"]["status"] = "required_before_release"

    assert _readiness_errors(manifest) == [
        "current_release.version '1.0.0' is at or above 1.0.0 but production_ready is not true "
        "(ADR 0053)"
    ]


def test_blessed_core_shares_one_version_and_set_wide_bounds_from_1_0() -> None:
    projects = {
        "phlo": {"version": "1.1.0"},
        "phlo-api": {
            "version": "1.1.0",
            "dependencies": ["phlo-postgres>=1.1.0,<1.2", "phlo-transform>=0.4.0,<0.5"],
            "optional-dependencies": {
                "dagster": ["phlo-dagster>=0.3.2"],
                "dlt": ["phlo-dlt >= 1.0.0, < 1.1"],
            },
        },
        "phlo-dagster": {"version": "1.1.0"},
        "phlo-dlt": {"version": "1.0.1"},
        "phlo-postgres": {"version": "1.1.0"},
    }

    assert VALIDATOR.lockstep_errors("1.1.0", projects) == [
        "blessed_core package 'phlo-dlt' is versioned '1.0.1', not the lockstep release "
        "version '1.1.0' (ADR 0053 decision 4)",
        "blessed_core package 'phlo-api' requires 'phlo-dlt >= 1.0.0, < 1.1'; lockstep "
        "members must use the set-wide bound phlo-dlt>=1.1.0,<1.2",
    ]
    # Independent versions remain valid until the 1.0.0 release itself.
    assert VALIDATOR.lockstep_errors("0.19.0", projects) == []
    assert VALIDATOR.lockstep_errors("1.0.0rc1", projects) == []
    # The checked-in, independently versioned packages cannot be released as 1.0.0.
    assert any(
        "not the lockstep release version '1.0.0'" in error
        for error in validate_manifest(_production_ready_manifest("1.0.0"))
    )


@pytest.mark.parametrize(
    ("version", "rejected"),
    [
        ("0.99.0", False),
        ("1.0.0rc1", False),
        ("1.0.0.dev3", False),
        ("1.0.0-rc1", False),
        ("1.0.0alpha1", False),
        ("1.0.0c1", False),
        ("1.0.0-rc.1", False),
        ("1.0.0_rc1", False),
        ("1.0.0.0rc1", False),
        ("1.0.0.post1.dev1", True),
        ("1.0.0.1", True),
        ("1!0.1.0", True),
        ("not-a-version", True),
        ("1.0", True),
        ("1.0.0.post1", True),
        ("1.1.0rc1", True),
        ("2.0.0", True),
        ("v1.0.0", True),
    ],
)
def test_release_guard_orders_pre_releases_below_1_0(version: str, rejected: bool) -> None:
    manifest = _manifest()
    manifest["current_release"]["version"] = version

    errors = _readiness_errors(manifest) + [
        error for error in validate_manifest(manifest) if "not a PEP 440 version" in error
    ]

    assert bool(errors) is rejected


@pytest.mark.parametrize(
    "mutate",
    [
        lambda m: m["gates"]["status"].__setitem__("golden_path", "planned"),
        lambda m: m["gates"]["status"].__setitem__("security", "not_required"),
        lambda m: next(
            c for c in m["gates"]["components"] if c["name"] == "capability:upgrade_restore"
        ).__setitem__("status", "blocked"),
    ],
    ids=["gate-planned", "gate-not-required", "blessed-component-blocked"],
)
def test_production_ready_requires_every_gate_and_blessed_component(mutate) -> None:
    manifest = _production_ready_manifest("1.0.0")
    mutate(manifest)

    errors = _readiness_errors(manifest)

    assert any("production_ready requires every required gate" in error for error in errors)
    assert any("production.status must be derived" in error for error in errors)


def test_production_status_passed_requires_production_ready_and_passed_gates() -> None:
    blocked = _manifest()
    blocked["production"]["status"] = "passed"
    assert any("production.status must be derived" in e for e in _readiness_errors(blocked))

    not_claimed = _production_ready_manifest("0.18.0")
    not_claimed["current_release"]["production_ready"] = False
    not_claimed["current_release"]["maturity"] = "alpha"
    assert _readiness_errors(not_claimed) == [
        "production.status must be derived from the release-gate states and production_ready"
    ]


@pytest.mark.parametrize(("maturity", "production_ready"), [("alpha", True), ("supported", False)])
def test_supported_maturity_matches_production_ready(maturity: str, production_ready: bool) -> None:
    manifest = _production_ready_manifest("0.18.0")
    manifest["current_release"]["maturity"] = maturity
    manifest["current_release"]["production_ready"] = production_ready
    if not production_ready:
        manifest["production"]["status"] = "required_before_release"

    assert any(
        "current_release.maturity must be 'supported'" in error
        for error in _readiness_errors(manifest)
    )


@pytest.mark.parametrize(
    ("path", "value"),
    [
        (("artifact_pinning",), "pinned"),
        (("current_release", "maturity"), "beta"),
        (("production", "status"), "ready"),
    ],
)
def test_release_vocabularies_stay_closed(path: tuple[str, ...], value: str) -> None:
    manifest = _manifest()
    target = manifest
    for key in path[:-1]:
        target = target[key]
    target[path[-1]] = value

    assert any("unknown value" in error for error in validate_manifest(manifest))


def test_supported_component_maturity_requires_production_ready_blessed_core() -> None:
    manifest = _production_ready_manifest(_manifest()["current_release"]["version"])
    _package(manifest, "phlo")["current_maturity"] = "supported"
    assert validate_manifest(manifest) == []

    optional = next(
        entry
        for entry in manifest["services"]
        if entry["scope"] == "optional" and entry["target_status"] == "supported"
    )
    optional["current_maturity"] = "supported"
    alpha = _manifest()
    _package(alpha, "phlo")["current_maturity"] = "supported"

    assert validate_manifest(manifest) == [
        f"service {optional['name']!r}: current_maturity contradicts target_status"
    ]
    assert "package 'phlo': current_maturity contradicts target_status" in validate_manifest(alpha)


# Supported optional packages that have no live proof yet. Each entry is a
# debt with a reason; the list only shrinks.
LIVE_PROOF_PENDING = {
    # The ClickStack all-in-one image accepts no telemetry until a team is
    # registered, so there is nothing for an out-of-the-box run to assert yet.
    "phlo-otel",
}


def test_supported_optional_packages_carry_live_proof() -> None:
    """A supported optional package must be proved in a running lakehouse.

    The proof is either a `pytest.mark.live` module the live-packages lane
    runs, or a workflow of its own that the manifest names as evidence.
    """
    manifest = _manifest()
    packages = manifest["packages"]
    assert isinstance(packages, list)
    supported = [
        package
        for package in packages
        if package["scope"] == "optional" and package["target_status"] == "supported"
    ]
    assert supported

    missing: list[str] = []
    for package in supported:
        evidence = [ROOT / path for path in package["evidence"]]
        live_tests = [
            path
            for path in evidence
            if path.name.startswith("test_live_")
            and "pytest.mark.live" in path.read_text(encoding="utf-8")
        ]
        workflows = [path for path in evidence if path.parent == ROOT / ".github/workflows"]
        lane = ROOT / ".github/workflows/live-packages.yml"
        in_live_lane = bool(live_tests) and lane in workflows
        own_workflow = any(path != lane for path in workflows)
        if not (in_live_lane or own_workflow):
            missing.append(package["name"])

    assert set(missing) == LIVE_PROOF_PENDING


def test_nightly_runs_every_live_proof_workflow() -> None:
    """Evidence workflows only count while the nightly still calls them."""
    manifest = _manifest()
    packages = manifest["packages"]
    assert isinstance(packages, list)
    nightly = (ROOT / ".github/workflows/nightly.yml").read_text(encoding="utf-8")
    workflows = {
        path
        for package in packages
        if package["scope"] == "optional" and package["target_status"] == "supported"
        for path in package["evidence"]
        if path.startswith(".github/workflows/")
    }
    assert workflows
    for workflow in sorted(workflows):
        assert f"uses: ./{workflow}" in nightly, workflow
