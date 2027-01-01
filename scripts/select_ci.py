#!/usr/bin/env python3
"""Select PR lanes from changed paths and workspace dependencies."""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DEPENDENCY_PATTERN = re.compile(r"^(phlo(?:-[a-z0-9-]+)?)\b")
INTEGRATION_PACKAGES = frozenset(
    {
        "phlo-api",
        "phlo-dagster",
        "phlo-dbos",
        "phlo-dbt",
        "phlo-dlt",
        "phlo-duckdb",
        "phlo-ducklake",
        "phlo-iceberg",
        "phlo-minio",
        "phlo-nessie",
        "phlo-pandera",
        "phlo-postgres",
        "phlo-testing",
        "phlo-trino",
    }
)


def docs_site_path(path: str) -> bool:
    """Documentation files, most of them pages of phlohouse.com/docs (excludes release notes)."""
    return Path(path).suffix.lower() in {".md", ".mdx", ".rst"} and (
        path.startswith("docs/")
        or "/" not in path
        or path in {".github/CONTRIBUTING.md", ".github/SECURITY.md"}
    )


def inert_doc(path: str) -> bool:
    """Only known documentation formats can omit executable lanes.

    Release notes under ``changes/`` are inert for code lanes and validated in
    ``quality / source and file contracts`` without selecting the documentation checks.
    """
    return docs_site_path(path) or (
        Path(path).suffix.lower() in {".md", ".mdx", ".rst"} and path.startswith("changes/")
    )


def select(paths: set[str], root: Path = ROOT) -> dict[str, object]:
    """Fail open for unrecognised paths; expand package changes to their dependents.

    ``packages`` names the changed packages and everything that depends on them.
    Workspace coverage runs every package's tests on each pull request, and
    ``tests/plugins/test_package_dependency_declarations.py`` checks that each
    package declares what it imports. Nightly also runs each package alone.
    """
    groups = {
        group: packages.split()
        for group, packages in json.loads(
            (root / ".github/ci-package-groups.json").read_text(encoding="utf-8")
        ).items()
    }
    if not groups:
        raise ValueError("No package test groups found")
    package_names = {package for packages in groups.values() for package in packages}
    docs = all(inert_doc(path) for path in paths) and bool(paths)
    if docs:
        needs_site = any(docs_site_path(path) for path in paths)
        return {
            "packages": [],
            "broad": False,
            "python": False,
            "frontend": False,
            "integration": False,
            "docs": needs_site,
            "mutation": False,
            "reasons": {
                "docs": "explicit inert documentation"
                if needs_site
                else "release notes only (checked in quality lane)",
                "code": "no executable changes",
            },
        }

    package_changes = {
        path.split("/")[1]
        for path in paths
        if path.startswith("packages/") and len(path.split("/")) > 2
    }
    dependents: dict[str, set[str]] = {package: set() for package in package_names}
    for package in package_names:
        metadata = tomllib.loads((root / "packages" / package / "pyproject.toml").read_text())
        project = metadata["project"]
        requirements = project.get("dependencies", []) + [
            requirement
            for extra in project.get("optional-dependencies", {}).values()
            for requirement in extra
        ]
        for requirement in requirements:
            match = DEPENDENCY_PATTERN.match(requirement)
            if match and match[1] in dependents:
                dependents[match[1]].add(package)

    def with_dependents(changed: set[str]) -> set[str]:
        affected = set(changed)
        pending = list(affected)
        while pending:
            for dependent in dependents[pending.pop()] - affected:
                affected.add(dependent)
                pending.append(dependent)
        return affected

    broad = (
        not paths
        or bool(package_changes - package_names)
        or any(path.startswith("packages/") and len(path.split("/")) < 3 for path in paths)
        or any(not path.startswith("packages/") and not inert_doc(path) for path in paths)
    )
    if broad:
        return {
            "packages": sorted(package_names),
            "broad": True,
            "python": True,
            "frontend": True,
            "integration": True,
            "docs": True,
            "mutation": True,
            "reasons": {"all": "empty diff or unrecognised path requires full validation"},
        }

    affected = with_dependents(package_changes)
    frontend = "phlo-api" in affected or any(
        # The pages that other packages bring are tested with Observatory's own.
        path.startswith("packages/phlo-observatory/")
        or "/observatory_ui/" in path
        or "/observatory_assets/" in path
        for path in paths
    )
    integration = bool(affected & INTEGRATION_PACKAGES)
    has_docs = any(docs_site_path(path) for path in paths)
    return {
        "packages": sorted(affected),
        "broad": False,
        "python": bool(package_changes),
        "frontend": frontend,
        "integration": integration,
        "docs": has_docs,
        "mutation": "phlo-api" in affected,
        "reasons": {
            "python": "changed packages and reverse dependencies: " + ", ".join(sorted(affected)),
            "frontend": "Observatory or authoritative API inputs"
            if frontend
            else "no client/API changes",
            "integration": "integration-covered packages changed"
            if integration
            else "leaf package change; full integration runs in merge queue",
            "docs": "documentation files changed" if has_docs else "no documentation changes",
        },
    }


def git_paths(
    base: str, head: str = "HEAD", *, working_tree: bool = False, root: Path = ROOT
) -> set[str]:
    """Read committed changes, optionally including all local edits and untracked files."""
    commands = [["git", "diff", "--name-only", "--no-renames", "-z", base, head]]
    if working_tree:
        commands.extend(
            [
                ["git", "diff", "--name-only", "--no-renames", "-z", "HEAD"],
                ["git", "diff", "--name-only", "--no-renames", "-z", "--cached"],
                ["git", "ls-files", "--others", "--exclude-standard", "-z"],
            ]
        )
    return {
        path
        for command in commands
        for path in subprocess.check_output(command, cwd=root).decode().split("\0")
        if path
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base", required=True)
    parser.add_argument("--head", default="HEAD")
    parser.add_argument("--working-tree", action="store_true")
    args = parser.parse_args()
    paths = git_paths(args.base, args.head, working_tree=args.working_tree)
    print(json.dumps(select(paths), separators=(",", ":")))


if __name__ == "__main__":
    main()
