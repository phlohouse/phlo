"""Keep ReleaseX replacements aligned with release consistency checks."""

from __future__ import annotations

import fnmatch
import json
import os
import shutil
import subprocess
import sys
import tomllib
from pathlib import Path
from typing import Any

import yaml
from packaging.requirements import Requirement

ROOT = Path(__file__).resolve().parents[2]


def test_release_refreshes_example_locks_for_unpublished_versions(tmp_path: Path) -> None:
    scripts = tmp_path / "scripts"
    scripts.mkdir()
    script = scripts / "release_example_locks_transformer.py"
    shutil.copyfile(ROOT / script.relative_to(tmp_path), script)
    provider = tmp_path / "provider"
    provider.mkdir()
    metadata = provider / "pyproject.toml"
    metadata.write_text('[project]\nname = "local-release-provider"\nversion = "0.1.0"\n')
    example = tmp_path / "examples" / "sample"
    example.mkdir(parents=True)
    manifest = example / "pyproject.toml"
    manifest.write_text(
        '[project]\nname = "release-example"\nversion = "0.1.0"\n'
        'requires-python = ">=3.12"\ndependencies = ["local-release-provider==0.1.0"]\n'
        '[tool.uv.sources]\nlocal-release-provider = {path = "../../provider", editable = true}\n'
    )
    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True)
    subprocess.run(["uv", "lock", "--directory", str(example)], check=True)
    subprocess.run(["git", "add", "."], cwd=tmp_path, check=True)
    metadata.write_text(metadata.read_text().replace("0.1.0", "99.1.0"))
    manifest.write_text(manifest.read_text().replace("provider==0.1.0", "provider==99.1.0"))
    assert subprocess.run(["uv", "lock", "--check", "--directory", str(example)]).returncode != 0

    # Match ReleaseX's cleared environment, with only executable discovery supplied.
    env = {"PATH": os.environ["PATH"]}
    command = [sys.executable, "-B", str(script)]
    first = subprocess.run(
        command, input='{"schema_version":1}', text=True, capture_output=True, env=env, check=True
    )
    assert json.loads(first.stdout) == {
        "schema_version": 1,
        "changed_files": ["examples/sample/uv.lock"],
    }
    lock = tomllib.loads((example / "uv.lock").read_text())
    assert next(p for p in lock["package"] if p["name"] == "local-release-provider")["version"] == (
        "99.1.0"
    )
    second = subprocess.run(
        command, input='{"schema_version":1}', text=True, capture_output=True, env=env, check=True
    )
    assert json.loads(second.stdout) == {"schema_version": 1, "changed_files": []}
    subprocess.run(["uv", "lock", "--check", "--directory", str(example)], check=True)
    manifest.write_text(manifest.read_text().replace("../../provider", "../../missing-provider"))
    failed = subprocess.run(
        command, input='{"schema_version":1}', text=True, capture_output=True, env=env
    )
    assert failed.returncode != 0
    assert not failed.stdout


def test_release_scripts_run_without_phlo_installed(tmp_path: Path) -> None:
    """ReleaseX runs them with the runner's own Python, before anything is installed."""
    transformers = tomllib.loads((ROOT / "relx.toml").read_text())["release"]["transformers"]
    # Locking the examples needs a package index, and has a test of its own above.
    offline = [item for item in transformers if item["name"] != "refresh-example-locks"]
    assert len(offline) == len(transformers) - 1
    tracked = subprocess.run(
        ["git", "ls-files", "-z"], cwd=ROOT, capture_output=True, text=True, check=True
    ).stdout.split("\0")
    for item in offline:
        # Only what relx.toml says the script reads is there, so that list stays complete.
        clone = tmp_path / item["name"]
        for name in filter(None, tracked):
            read = any(fnmatch.fnmatchcase(name, pattern) for pattern in item["inputs"])
            if read and (ROOT / name).is_file():
                (clone / name).parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(ROOT / name, clone / name)
        interpreter, *arguments = item["command"]
        assert interpreter == "python3"
        # Without site-packages there is nothing but Python itself.
        result = subprocess.run(
            [sys.executable, "-S", *arguments],
            cwd=clone,
            input='{"schema_version":1}',
            text=True,
            capture_output=True,
            env={"PATH": os.environ["PATH"]},
        )
        assert result.returncode == 0, f"{item['name']}: {result.stderr}"
        assert json.loads(result.stdout)["schema_version"] == 1


def test_example_locks_take_phlo_from_this_checkout() -> None:
    """A release locks the examples again before its own versions are published."""
    workspace = _workspace_versions()
    locks = sorted((ROOT / "examples").glob("**/uv.lock"))
    assert locks
    for lock in locks:
        packages = tomllib.loads(lock.read_text(encoding="utf-8"))["package"]
        from_pypi = sorted(
            package["name"]
            for package in packages
            if package["name"] in workspace and "registry" in package["source"]
        )
        assert not from_pypi, f"{lock.relative_to(ROOT)}: {from_pypi} need a path source"


def _workspace_versions() -> dict[str, str]:
    versions = {"phlo": tomllib.loads((ROOT / "pyproject.toml").read_text())["project"]["version"]}
    for path in (ROOT / "packages").glob("*/pyproject.toml"):
        project = tomllib.loads(path.read_text(encoding="utf-8"))["project"]
        versions[project["name"]] = project["version"]
    return versions


def _replacements() -> list[dict[str, Any]]:
    config = tomllib.loads((ROOT / "relx.toml").read_text(encoding="utf-8"))
    return config["release"]["replacements"]


def test_release_rewrites_every_bounded_workspace_requirement() -> None:
    versions = _workspace_versions()
    config = tomllib.loads((ROOT / "relx.toml").read_text(encoding="utf-8"))
    rules = config["workspace"]["dependencies"]["rules"]

    for path in sorted((ROOT / "packages").glob("*/pyproject.toml")):
        project = tomllib.loads(path.read_text(encoding="utf-8"))["project"]
        groups = {
            "dependencies": project.get("dependencies", []),
            **project.get("optional-dependencies", {}),
        }
        dependent = path.parent.relative_to(ROOT).as_posix()
        for group, specs in groups.items():
            for spec in specs:
                requirement = Requirement(spec)
                if requirement.name not in versions or not any(
                    item.operator in {"<", "<=", "==", "~=", "==="}
                    for item in requirement.specifier
                ):
                    continue
                matching = [
                    rule
                    for rule in rules
                    if rule["dependency"] == requirement.name
                    and any(fnmatch.fnmatchcase(dependent, glob) for glob in rule["dependents"])
                ]
                assert len(matching) == 1, f"{dependent} [{group}]: no unique rule for {spec}"
                assert matching[0]["when"] == "dependency_selected"
                assert matching[0]["range"] == ">={version},<{next_minor}"


def test_dependency_groups_never_cap_workspace_packages() -> None:
    """The release rewrites only [project] ranges, so a capped group pin goes stale.

    A `phlo-dlt>=0.18.0,<0.19` dev pin in phlo-files kept its range in the
    0.20.0 release PR and failed the version drift check there.
    """
    versions = _workspace_versions()
    manifests = [ROOT / "pyproject.toml", *sorted((ROOT / "packages").glob("*/pyproject.toml"))]
    capped = []
    for path in manifests:
        groups = tomllib.loads(path.read_text(encoding="utf-8")).get("dependency-groups", {})
        for group, specs in groups.items():
            for spec in specs:
                if not isinstance(spec, str):
                    continue
                requirement = Requirement(spec)
                if requirement.name in versions and any(
                    item.operator in {"<", "<=", "==", "~=", "==="}
                    for item in requirement.specifier
                ):
                    capped.append(f"{path.relative_to(ROOT)} [{group}]: {spec}")
    assert not capped, "dependency groups must not cap workspace packages:\n" + "\n".join(capped)


def test_release_replaces_every_lakehouse_workspace_pin() -> None:
    versions = _workspace_versions()
    replacements = _replacements()

    for path in sorted((ROOT / "examples/lakehouses").glob("*/pyproject.toml")):
        relative_path = path.relative_to(ROOT).as_posix()
        project = tomllib.loads(path.read_text(encoding="utf-8"))
        requirements = project["project"].get("dependencies", [])
        requirements += project.get("dependency-groups", {}).get("dev", [])

        for value in requirements:
            requirement = Requirement(value)
            if requirement.name not in versions:
                continue
            matching = [
                replacement
                for replacement in replacements
                if relative_path in replacement["files"]
                and requirement.name in replacement["packages"]
            ]
            assert len(matching) == 1, (
                f"{relative_path}: expected one ReleaseX replacement for {requirement.name}"
            )
            replacement = matching[0]
            search = replacement["search"].format(
                name=requirement.name,
                current_version=versions[requirement.name],
            )
            assert path.read_text(encoding="utf-8").count(search) == replacement["expected_matches"]


def test_release_replaces_every_support_manifest_package_version() -> None:
    versions = _workspace_versions()
    replacements = _replacements()
    manifest = json.loads((ROOT / "registry/support/v1.json").read_text(encoding="utf-8"))
    package_names = {package["name"] for package in manifest["release_set"]["packages"]}
    replacement = next(
        item
        for item in replacements
        if item["search"] == '"name": "{name}", "version": "{current_version}"'
    )

    assert package_names <= set(replacement["packages"])
    for file_name in replacement["files"]:
        content = (ROOT / file_name).read_text(encoding="utf-8")
        for name in package_names:
            search = replacement["search"].format(name=name, current_version=versions[name])
            assert content.count(search) == replacement["expected_matches"]


def test_phlo_releases_preserve_independent_minio_image_pins() -> None:
    versions = _workspace_versions()
    files = [
        "registry/support/v1.json",
        "src/phlo/support_data/v1.json",
        "packages/phlo-minio/src/phlo_minio/service.yaml",
        "packages/phlo-minio/src/phlo_minio/minio-setup.yaml",
    ]
    for file_name in files:
        source = (ROOT / file_name).read_text(encoding="utf-8")
        result = source
        for replacement in _replacements():
            if file_name not in replacement["files"]:
                continue
            for name in replacement["packages"]:
                search = replacement["search"].format(name=name, current_version=versions[name])
                replace = replacement["replace"].format(name=name, next_version="99.1.0")
                result = result.replace(search, replace)
        if file_name.endswith(".json"):
            original = json.loads(source)
            rewritten = json.loads(result)
            pins = {
                service["name"]: service["image_reference"]
                for service in original["release_set"]["services"]
                if service["name"] in {"minio", "minio-setup"}
            }
            assert set(pins) == {"minio", "minio-setup"}
            assert {
                service["name"]: service["image_reference"]
                for service in rewritten["release_set"]["services"]
                if service["name"] in pins
            } == pins, file_name
        else:
            original = yaml.safe_load(source)
            rewritten = yaml.safe_load(result)
            assert rewritten["image"] == original["image"], file_name


def test_release_rewrites_current_release_version_at_any_maturity() -> None:
    version = _workspace_versions()["phlo"]
    replacement = next(
        item
        for item in _replacements()
        if item["packages"] == ["phlo"] and "registry/support/v1.json" in item["files"]
    )
    source = (ROOT / "registry/support/v1.json").read_text(encoding="utf-8")
    search = replacement["search"].format(current_version=version)
    replace = replacement["replace"].format(next_version="1.0.0")
    supported = source.replace('"maturity": "alpha"', '"maturity": "supported"', 1)

    for manifest_text, maturity in ((source, "alpha"), (supported, "supported")):
        assert manifest_text.count(search) == replacement["expected_matches"]
        release = json.loads(manifest_text.replace(search, replace))["current_release"]
        assert (release["version"], release["maturity"]) == ("1.0.0", maturity)


def test_release_pr_applies_one_lockstep_version_from_1_0(monkeypatch) -> None:
    monkeypatch.syspath_prepend(str(ROOT / "scripts"))
    import release_lockstep_version as resolver

    def plan(phlo_next: str | None) -> Any:
        return lambda: [
            {"name": "phlo-dlt", "selected": True, "next_version": "1.0.1"},
            {"name": "phlo", "selected": phlo_next is not None, "next_version": phlo_next},
        ]

    def relx_not_consulted() -> Any:
        raise AssertionError("independent versions must not depend on the relx plan")

    assert resolver.lockstep_version("0.19.0", False, relx_not_consulted) == ""
    assert resolver.lockstep_version("0.19.0", True, plan("0.20.0")) == "1.0.0"
    assert resolver.lockstep_version("0.19.0", True, plan(None)) == ""
    assert resolver.lockstep_version("1.0.0", True, plan("1.1.0")) == "1.1.0"
    assert resolver.lockstep_version("1.0.0", False, plan("1.0.1")) == "1.0.1"
    assert resolver.lockstep_version("1.0.0", True, plan(None)) == ""

    steps = yaml.safe_load((ROOT / ".github/workflows/release.yml").read_text(encoding="utf-8"))[
        "jobs"
    ]["release-pr"]["steps"]
    resolve = next(step for step in steps if step.get("id") == "lockstep")
    release_pr = next(step for step in steps if step.get("with", {}).get("command") == "release pr")
    assert "scripts/release_lockstep_version.py" in resolve["run"]
    assert release_pr["with"]["next-version"] == "${{ steps.lockstep.outputs.version }}"


def test_release_pull_request_counts_from_phlo_tags_only(tmp_path: Path) -> None:
    steps = yaml.safe_load((ROOT / ".github/workflows/release.yml").read_text(encoding="utf-8"))[
        "jobs"
    ]["release-pr"]["steps"]
    names = [step.get("name") for step in steps]
    position = names.index("Leave out tags that are not a version of phlo")
    releasex = [i for i, step in enumerate(steps) if "ReleaseX@" in step.get("uses", "")]
    assert position < min(releasex)

    def git(*arguments: str) -> str:
        identity = ["-c", "user.name=test", "-c", "user.email=test@example.com"]
        command = ["git", *identity, *arguments]
        return subprocess.run(
            command, cwd=tmp_path, check=True, capture_output=True, text=True
        ).stdout

    git("init", "--quiet")
    git("commit", "--quiet", "--allow-empty", "--no-gpg-sign", "--message", "start")
    command = ["bash", "-eo", "pipefail", "-c", steps[position]["run"]]
    subprocess.run(command, cwd=tmp_path, check=True)
    for tag in ("v0.20.0", "v0.1.0-alpha.1", "ui-v0.1.0", "candidate-1", "v10pkgs-phlo"):
        git("tag", "--no-sign", tag)
    subprocess.run(command, cwd=tmp_path, check=True)
    assert git("tag").split() == ["v0.1.0-alpha.1", "v0.20.0"]
