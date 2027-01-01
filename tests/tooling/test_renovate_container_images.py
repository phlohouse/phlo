"""Digest policy for Dockerfile bases and Renovate-managed runtime images.

Replays the configured regex manager's match and mustache replacement against
real source strings to prove image references in package service.yaml files
update in place, including digest-pinned forms.
"""

from __future__ import annotations

import json
import re
import subprocess
from fnmatch import fnmatchcase
from pathlib import Path
from typing import Any, cast

import pytest
import yaml

REPO_ROOT = Path(__file__).resolve().parents[2]
CONFIG_PATH = REPO_ROOT / ".github/renovate.json"


def _manager() -> dict[str, Any]:
    config = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
    managers = [
        manager
        for manager in config["customManagers"]
        if manager.get("customType") == "regex" and manager.get("datasourceTemplate") == "docker"
    ]
    assert len(managers) == 1
    return cast(dict[str, Any], managers[0])


def _python_regex(pattern: str) -> re.Pattern[str]:
    # Renovate uses RE2's JavaScript named-group spelling; Python uses ?P<name>.
    return re.compile(pattern.replace("(?<", "(?P<"))


def _image_patterns(manager: dict[str, Any]) -> list[re.Pattern[str]]:
    return [_python_regex(pattern) for pattern in manager["matchStrings"]]


def _image_match(manager: dict[str, Any], source: str) -> re.Match[str] | None:
    matches = [match for pattern in _image_patterns(manager) if (match := pattern.search(source))]
    assert len(matches) <= 1
    return matches[0] if matches else None


def _render_update(manager: dict[str, Any], source: str, *, new_value: str, new_digest: str) -> str:
    """Faithfully simulate Renovate's configured mustache replacement template."""
    match = _image_match(manager, source)
    assert match
    values = {"wrapperPrefix": "", "wrapperSuffix": ""}
    values.update({key: value or "" for key, value in match.groupdict().items()})
    values.update(newValue=new_value, newDigest=new_digest)
    rendered = manager["autoReplaceStringTemplate"]
    for key, value in values.items():
        rendered = rendered.replace("{{{" + key + "}}}", value)
    assert "{{{" not in rendered
    return source[: match.start()] + rendered + source[match.end() :]


def test_runtime_image_manager_covers_only_recursive_package_source_yaml() -> None:
    manager = _manager()
    file_patterns = [_python_regex(pattern) for pattern in manager["managerFilePatterns"]]

    assert any(
        pattern.fullmatch("packages/phlo-postgres/src/phlo_postgres/service.yaml")
        for pattern in file_patterns
    )
    assert any(
        pattern.fullmatch("packages/phlo-openmetadata/src/phlo_openmetadata/setup/service.yml")
        for pattern in file_patterns
    )
    delta_path = REPO_ROOT / "packages/phlo-delta/tests/compose/docker-compose.yml"
    delta_relative = delta_path.relative_to(REPO_ROOT).as_posix()
    delta_source = delta_path.read_text(encoding="utf-8")
    assert "    image: trinodb/trino:484" in delta_source
    assert not any(pattern.fullmatch(delta_relative) for pattern in file_patterns)
    assert _image_match(manager, delta_source) is None
    nested_immutable = delta_source.replace(
        "    image: trinodb/trino:484",
        "    image: trinodb/trino:483@sha256:" + "a" * 64,
        1,
    )
    assert _image_match(manager, nested_immutable) is None


def test_runtime_image_manager_extracts_every_real_immutable_root_image() -> None:
    manager = _manager()
    matched: set[Path] = set()
    eligible: set[Path] = set()

    for path in sorted((REPO_ROOT / "packages").glob("*/src/**/*.yaml")):
        document = yaml.safe_load(path.read_text(encoding="utf-8"))
        if not isinstance(document, dict) or not isinstance(document.get("image"), str):
            continue
        relative = path.relative_to(REPO_ROOT)
        if "@sha256:" in document["image"]:
            eligible.add(relative)
        match = _image_match(manager, path.read_text(encoding="utf-8"))
        if match:
            matched.add(relative)
            assert match.group("depName")
            assert match.group("currentValue")
            assert re.fullmatch(r"sha256:[0-9a-f]{64}", match.group("currentDigest"))

    assert matched == eligible


def test_runtime_image_replacement_updates_real_plain_and_env_defaults_exactly() -> None:
    manager = _manager()
    new_digest = "sha256:" + "f" * 64
    examples = (
        (
            REPO_ROOT / "packages/phlo-alloy/src/phlo_alloy/service.yaml",
            "grafana/alloy:v1.23.0@sha256:b209f37fad4426ba7ce4bc9911a5b4db3d369502543558845c7d3699fd48fb74",
            "grafana/alloy:v9.9.9@" + new_digest,
            "image: grafana/alloy:v9.9.9@" + new_digest,
        ),
        (
            REPO_ROOT / "packages/phlo-hasura/src/phlo_hasura/service.yaml",
            "hasura/graphql-engine:v2.51.11@sha256:488f3c873b24080cd1c07fae4161bad2329462149f9309cdbdc9724a28b976ee",
            "hasura/graphql-engine:v9.9.9@" + new_digest,
            "image: ${HASURA_IMAGE:-hasura/graphql-engine:v9.9.9@" + new_digest + "}",
        ),
    )

    for path, old_reference, new_reference, expected_line in examples:
        source = path.read_text(encoding="utf-8")
        updated = _render_update(
            manager,
            source,
            new_value="v9.9.9",
            new_digest=new_digest,
        )
        assert updated == source.replace(old_reference, new_reference, 1)
        assert expected_line in updated.splitlines()
        assert updated.endswith("\n") == source.endswith("\n")
        assert updated.count("\n") == source.count("\n")


def test_runtime_image_manager_rejects_malformed_env_defaults() -> None:
    manager = _manager()
    assert (
        _image_match(
            manager,
            "image: ${ALLOY_IMAGE-grafana/alloy:v1.0.0@sha256:" + "a" * 64 + "}",
        )
        is None
    )


def test_phlo_owned_images_are_explicitly_disabled_and_never_automerged() -> None:
    config = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
    manager = _manager()
    rules = config["packageRules"]
    phlo_owned_names = [
        "ghcr.io/phlohouse/phlo-*",
        "!ghcr.io/phlohouse/phlo-observe/**",
        "!ghcr.io/phlohouse/phlo-catalog",
    ]
    disabled = [
        rule
        for rule in rules
        if rule.get("matchManagers") == ["custom.regex"]
        and rule.get("matchPackageNames") == phlo_owned_names
    ]
    review_required = [
        rule
        for rule in rules
        if rule.get("matchManagers") == ["custom.regex"] and rule.get("enabled") is not False
    ]
    assert disabled == [
        {
            "description": "Do not update phlo-owned published images as upstream dependencies.",
            "matchManagers": ["custom.regex"],
            "matchPackageNames": phlo_owned_names,
            "enabled": False,
        }
    ]
    assert review_required and all(rule.get("automerge") is False for rule in review_required)
    assert fnmatchcase("ghcr.io/phlohouse/phlo-api", disabled[0]["matchPackageNames"][0])
    internal_files = sorted((REPO_ROOT / "packages").glob("*/src/**/*.yaml"))
    internal_files = [
        path
        for path in internal_files
        if "ghcr.io/phlohouse/phlo-" in path.read_text(encoding="utf-8")
    ]
    # ghcr.io/phlohouse/phlo-observe/* images are released by the sibling
    # phlo-observe repository, so they are upstream artifacts here: excluded
    # from the phlo-owned disable rule and digest-managed by Renovate like any
    # other vendor image when one is pinned. The observer service currently
    # builds from a pinned git context (no published image accepts the V2
    # envelope), so no file references a phlo-observe image today; when the
    # v0.2.x pin lands the manager must match it. Everything else under
    # phlohouse/phlo-* must stay invisible to the custom manager.
    observer_files = [
        path
        for path in internal_files
        if "phlo-observe/" in path.read_text(encoding="utf-8")
        or "ghcr.io/phlohouse/phlo-catalog:" in path.read_text(encoding="utf-8")
    ]
    phlo_owned_files = [path for path in internal_files if path not in observer_files]
    assert len(phlo_owned_files) == 12
    assert all(
        _image_match(manager, path.read_text(encoding="utf-8")) is None for path in phlo_owned_files
    )
    # The phlo-observe pin has landed, so the manager must match every file that
    # references it; the non-empty guard keeps this from passing vacuously.
    assert observer_files
    assert all(
        _image_match(manager, path.read_text(encoding="utf-8")) is not None
        for path in observer_files
    )


def _assert_pinned_bases(source: str) -> None:
    stages: set[str] = set()
    bases = 0
    for line in source.replace("\\\n", " ").splitlines():
        tokens = line.split()
        if not tokens or tokens[0].lower() != "from":
            continue
        bases += 1
        if len(tokens) > 1 and tokens[1].startswith("--platform="):
            tokens.pop(1)
        assert len(tokens) in (2, 4), f"malformed FROM: {line}"
        reference = tokens[1]
        assert reference.lower() in stages | {"scratch"} or re.fullmatch(
            r"[^\s@]+:[^\s/@:]+@sha256:[0-9a-f]{64}", reference
        ), f"unpinned Dockerfile base: {reference}"
        if len(tokens) == 4:
            assert tokens[2].lower() == "as", f"malformed FROM: {line}"
            stages.add(tokens[3].lower())
    assert bases, "no Dockerfile FROM instructions found"


def test_all_tracked_dockerfile_bases_are_digest_pinned() -> None:
    tracked = subprocess.check_output(["git", "ls-files", "-z"], cwd=REPO_ROOT, text=True).split(
        "\0"
    )
    dockerfiles = [
        REPO_ROOT / path
        for path in tracked
        if (
            Path(path).name.lower().startswith(("dockerfile", "containerfile"))
            or Path(path).suffix.lower() in {".dockerfile", ".containerfile"}
        )
        # What a build leaves out of its context, not a build.
        and Path(path).suffix != ".dockerignore"
    ]
    assert dockerfiles, "no tracked Dockerfiles discovered"
    for path in dockerfiles:
        try:
            _assert_pinned_bases(path.read_text(encoding="utf-8"))
        except AssertionError as error:
            raise AssertionError(f"{path.relative_to(REPO_ROOT)}: {error}") from error


@pytest.mark.parametrize(
    "reference",
    [
        "python:3.12-alpine",
        "node:24-alpine",
        "alpine@sha256:" + "a" * 64,
        "python:3.12-slim@sha256:bad",
        "${BASE_IMAGE}",
    ],
)
def test_dockerfile_digest_guard_rejects_mutable_or_malformed_bases(reference: str) -> None:
    with pytest.raises(AssertionError, match="unpinned Dockerfile base"):
        _assert_pinned_bases(f"FROM --platform=$BUILDPLATFORM {reference} AS builder\n")


def test_dockerfile_digest_guard_accepts_indexes_stage_reuse_and_scratch() -> None:
    _assert_pinned_bases(
        "# FROM ignored:tag\n"
        "from --platform=$TARGETPLATFORM python:3.12-slim@sha256:"
        + "a" * 64
        + " \\\n AS builder\nFROM builder AS runtime\nFROM scratch\n"
    )


def test_dockerfile_digest_updates_allow_python_and_require_review() -> None:
    config = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
    assert config["dockerfile"]["pinDigests"] is True
    python_disable = next(
        rule
        for rule in config["packageRules"]
        if rule.get("matchPackageNames") == ["python"] and rule.get("enabled") is False
    )
    # A blanket disable stops registry lookup before digest rules can apply.
    assert python_disable["matchUpdateTypes"] == ["major", "minor", "patch"]
    # Digest updates (Python included) ride in the one reviewed weekly PR.
    digest_rule = next(
        rule for rule in config["packageRules"] if "digest" in rule.get("matchUpdateTypes", [])
    )
    assert {"digest", "pinDigest"} <= set(digest_rule["matchUpdateTypes"])
    assert digest_rule["automerge"] is False
    assert digest_rule["groupName"] == "weekly dependency updates"
    assert all(rule.get("automerge") is not True for rule in config["packageRules"])
