#!/usr/bin/env python3
"""Run selected native checks after make install, make setup-js, or make setup."""

from __future__ import annotations

import argparse
import re
import shlex
import shutil
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import select_ci

# Match tests that scan repository directories (ROOT/REPO_ROOT/project_root/DOCS/PACKAGES),
# not unit tests calling tmp_path.glob(...) on ephemeral fixtures.
_SCANS_THE_REPOSITORY = re.compile(
    r"(?:ROOT|REPO_ROOT|PROJECT_ROOT|project_root|DOCS|PACKAGES|Path\(__file__\))[^\n]*\.r?glob\("
)

OBSERVATORY = "packages/phlo-observatory/src/phlo_observatory"
EXAMPLE_LOCKS = ["make", "check-example-locks"]


def module_names(path: str) -> set[str]:
    """Return the ways a test names the module in a changed source file."""
    parts = Path(path).with_suffix("").parts
    if not path.endswith(".py") or "src" not in parts:
        return set()
    module = [part for part in parts[parts.index("src") + 1 :] if part != "__init__"]
    return {".".join(module)} if module else set()


def nearest_tests(paths: set[str], root: Path = select_ci.ROOT) -> list[str]:
    """Return the test files most likely to fail for these changes, for a quick first run.

    They are the changed test files with the other tests of their package, the tests that
    name a changed module or script, and the tests that scan the whole repository for
    forbidden patterns. This only decides
    what runs first: a change can break any other test, so CI always runs all of them.
    """
    exact = {name for path in paths for name in module_names(path)}
    patterns = []
    for name in exact:
        parent, _, last = name.rpartition(".")
        patterns.append(rf"\b{re.escape(name)}\b")
        if parent:
            imported = rf"from {re.escape(parent)} import (?:\([^)]*|[^\n]*)\b{re.escape(last)}\b"
            patterns.append(imported)
    for path in paths:
        if path.startswith("scripts/") and path.endswith(".py"):
            patterns.append(rf"\b{re.escape(Path(path).stem)}\b")
        elif not path.endswith((".py", ".md")):
            patterns.append(re.escape(Path(path).name))
    named = re.compile("|".join(patterns)) if patterns else None
    # A changed test can depend on what its package's other tests import.
    packages = {
        name.split("/")[1]
        for name in paths
        if re.fullmatch(r"packages/[^/]+/tests/(?:.+/)?(?:test_[^/]+|conftest)\.py", name)
    }
    selected = []
    for file in sorted(
        [*root.glob("tests/**/test_*.py"), *root.glob("packages/*/tests/**/test_*.py")]
    ):
        name = file.relative_to(root).as_posix()
        source = file.read_text(encoding="utf-8")
        if (
            name in paths
            or (name.startswith("packages/") and name.split("/")[1] in packages)
            or (named and named.search(source))
            or (name.startswith("tests/") and _SCANS_THE_REPOSITORY.search(source))
        ):
            selected.append(name)
    return selected


def commands(selection: dict[str, object], paths: set[str] | None = None) -> list[list[str]]:
    """Use the selector's lanes without provisioning services or security scanners."""
    checks: list[list[str]] = []
    if selection["python"]:
        checks.append(["make", "lint-python", "format-python", "typecheck-python"])
        checks.extend(
            ["python3", f"scripts/{script}.py"]
            for script in (
                "validate_support_manifest",
                "check_version_drift",
                "check_ci_package_groups",
            )
        )
        checks.append(EXAMPLE_LOCKS)
        if "all" in selection["reasons"]:
            checks.append(
                [
                    "uv",
                    "run",
                    "--locked",
                    "pytest",
                    "-m",
                    "not integration",
                    "-n",
                    "auto",
                    "--dist",
                    "worksteal",
                    "--timeout=300",
                ]
            )
        else:
            suites = [
                f"packages/{package}/tests"
                for package in selection["packages"]
                if (select_ci.ROOT / "packages" / package / "tests").is_dir()
            ]
            checks.append(
                ["uv", "run", "--locked", "pytest", "-m", "not integration", "-n", "auto"]
                + ["--dist", "worksteal", "--timeout=300", "--tb=short", *suites]
            )
    if selection["frontend"]:
        checks.append(["make", "lint-ts", "format-ts", "typecheck-ts"])
        checks.extend(
            ["npm", "--prefix", OBSERVATORY, "run", task] for task in ("knip", "test", "build")
        )
    if selection["docs"]:
        checks.append(["python3", "scripts/check_markdown_links.py"])
        checks.append(["python3", "-m", "scripts.docs_diagrams", "--check"])
        checks.append(["python3", "scripts/check_adr_index.py"])
        checks.append(["python3", "scripts/release_changes_transformer.py", "--check"])
        checks.append(["make", "docs-reference-check"])
    elif paths and any(path.startswith("changes/") for path in paths):
        checks.append(["python3", "scripts/check_markdown_links.py"])
        checks.append(["python3", "scripts/release_changes_transformer.py", "--check"])
    return checks


def quick_commands(selection: dict[str, object], paths: set[str]) -> list[list[str]]:
    """Return the checks that find most mistakes within a few minutes."""
    checks: list[list[str]] = []
    if selection["python"]:
        checks.append(["make", "lint-python", "format-python", "typecheck-python"])
        # The examples lock every package, so one new requirement or extra stales them all.
        if any(path.endswith(("pyproject.toml", "uv.lock")) for path in paths):
            checks.append(EXAMPLE_LOCKS)
    if selection["frontend"]:
        checks.append(["make", "lint-ts", "format-ts", "typecheck-ts"])
        checks.extend(["npm", "--prefix", OBSERVATORY, "run", task] for task in ("knip", "test"))
    if selection["docs"] or any(path.startswith("changes/") for path in paths):
        checks.append(["python3", "scripts/check_markdown_links.py"])
        checks.append(["python3", "scripts/release_changes_transformer.py", "--check"])
    if selection["python"] and (tests := nearest_tests(paths)):
        pytest = ["uv", "run", "--locked", "pytest", "-m", "not integration", "-n", "auto"]
        checks.append([*pytest, "--dist", "worksteal", "--timeout=300", "-q", *tests])
    return checks


def hook_commands(paths: set[str], root: Path = select_ci.ROOT) -> list[list[str]]:
    """Return the repository's commit hooks (spelling, file formats) for the changed files."""
    files = sorted(path for path in paths if (root / path).is_file())
    if not files:
        return []
    # make reads a dollar sign, as in `$table.keep.tsx`, as the start of a variable.
    command = ["make", "prek-files", f"FILES={shlex.join(files)}".replace("$", "$$")]
    # This hook runs in a container.
    if shutil.which("docker") is None and any("Dockerfile" in path for path in files):
        print("Docker is not here, so only CI lints the Dockerfiles.", flush=True)
        command.append("SKIP=hadolint-docker")
    return [command]


def _run_planned(planned: list[list[str]], *, dry_run: bool, jobs: int) -> None:
    if dry_run or jobs <= 1 or len(planned) <= 1:
        for command in planned:
            print("$ " + shlex.join(command), flush=True)
            if not dry_run:
                subprocess.run(command, cwd=select_ci.ROOT, check=True)
        return
    for command in planned:
        print("$ " + shlex.join(command), flush=True)
    with ThreadPoolExecutor(max_workers=min(jobs, len(planned))) as pool:
        futures = [
            pool.submit(subprocess.run, command, cwd=select_ci.ROOT, check=True)
            for command in planned
        ]
        for future in futures:
            future.result()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base", default="origin/main")
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument(
        "--jobs",
        type=int,
        default=1,
        help="run independent checks concurrently (default: 1)",
    )
    parser.add_argument(
        "--quick",
        action="store_true",
        help="run only linting, typing and the tests nearest to the change, and leave the rest to CI",
    )
    args = parser.parse_args()
    paths = select_ci.git_paths(args.base, working_tree=True)
    selection = select_ci.select(paths)
    print(
        "Selected: "
        + ", ".join(
            lane for lane in ("python", "frontend", "docs", "integration") if selection[lane]
        ),
        flush=True,
    )
    for lane, reason in selection["reasons"].items():
        print(f"  {lane}: {reason}", flush=True)
    print(
        "Remaining required CI contracts: container/security scans, dependency risk, "
        "workflow hardening, platform/merge-queue and release gates; "
        + ("selected integration services/tests. " if selection["integration"] else "")
        + "Local success is not CI acceptance. No Docker or scanners are provisioned.",
        flush=True,
    )
    planned = quick_commands(selection, paths) if args.quick else commands(selection, paths)
    if args.quick:
        planned = [
            ["python3", "scripts/check_new_suppressions.py", "--base", args.base],
            *hook_commands(paths),
            *planned,
        ]
    # npm's own error for a missing install is a page of module paths.
    if selection["frontend"] and not (select_ci.ROOT / OBSERVATORY / "node_modules").is_dir():
        setup_cmd = ["make", "setup-js"]
        print("$ " + shlex.join(setup_cmd), flush=True)
        if not args.dry_run:
            subprocess.run(setup_cmd, cwd=select_ci.ROOT, check=True)
    _run_planned(planned, dry_run=args.dry_run, jobs=args.jobs)


if __name__ == "__main__":
    try:
        main()
    except subprocess.CalledProcessError as error:
        sys.exit(error.returncode)
