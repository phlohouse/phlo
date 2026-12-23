"""What in a project would not work on another stack (``phlo migrate stack``)."""

from __future__ import annotations

import os
from collections.abc import Iterable, Iterator
from contextlib import suppress
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from phlo.yaml_reader import load_yaml

# Folders whose SQL is generated or belongs to somebody else.
_SKIPPED = frozenset({"target", "dbt_packages", "logs", "node_modules", "site-packages"})


@dataclass(frozen=True, slots=True)
class SqlProblem:
    """SQL the new engine reads differently, or (not ``certain``) may."""

    text: str
    certain: bool


def project_sql(root: Path) -> Iterator[Path]:
    """Every SQL file the project keeps, generated and hidden folders left out."""
    for folder, names, files in os.walk(root):
        names[:] = sorted(
            name for name in names if name not in _SKIPPED and not name.startswith((".", "venv"))
        )
        yield from (Path(folder) / name for name in sorted(files) if name.endswith(".sql"))


def sql_problems(root: Path, *, read: str, write: str) -> list[SqlProblem]:
    """Models and access-policy expressions the new query engine reads differently."""
    if read == write:
        return []
    from phlo.sql_portability import check_paths, check_sql

    _checked, issues = check_paths(project_sql(root), read=read, write=write)
    for name, expression in _policy_sql(root):
        issues.extend(check_sql(f"SELECT {expression}", read=read, write=write, source=name))
    problems = []
    for issue in issues:
        source = issue.source.removeprefix(f"{root}/")
        form = f" (write: {issue.target_reading})" if issue.target_reading else ""
        problems.append(SqlProblem(f"{source}: {issue.reason}{form}", issue.certain))
    return problems


def _policy_sql(root: Path) -> Iterator[tuple[str, str]]:
    from phlo.security.access_policy import parse_access_policies

    config = load_yaml((root / "phlo.yaml").read_text(encoding="utf-8")) or {}
    policies = parse_access_policies(config)
    for policy in policies.tables if policies is not None else ():
        for column, mask in policy.column_masks.items():
            yield f"phlo.yaml, mask of {policy.table}.{column}", mask
        if policy.row_filter:
            yield f"phlo.yaml, row filter of {policy.table}", policy.row_filter


def unsupported_policies(root: Path) -> list[str]:
    """Ingestion policies the selected table store cannot carry out.

    Loads the project's workflows, so it runs with the new stack's packages.
    """
    from phlo.application.discovery import discover_capabilities
    from phlo.capabilities.registry import get_capability_registry
    from phlo.capabilities.resolver import resolve_capability
    from phlo.config.env import load_project_env
    from phlo.exceptions import PhloCapabilitySetupError
    from phlo.orchestrators.workflows import import_workflow_modules

    with suppress(PhloCapabilitySetupError):
        # Models may need an engine that is in the stack's images and not on
        # this machine. Table stores are registered before the models are read.
        discover_capabilities()
    env = load_project_env(root)
    folder = env.get("PHLO_WORKFLOWS_PATH") or env.get("WORKFLOWS_PATH") or "workflows"
    import_workflow_modules(root / folder)
    store = resolve_capability("table_store")
    if store is None:
        return ["No table store is selected"]
    return change_tracking_problems(store.provider, get_capability_registry().list("asset"))


def change_tracking_problems(table_store: Any, assets: Iterable[Any]) -> list[str]:
    """The assets whose ``change_tracking`` the table store refuses at run time."""
    from phlo.capabilities.change_merge import ChangeMergePolicy, require_change_merge_support
    from phlo.exceptions import PhloConfigError

    problems = []
    for asset in assets:
        declared = asset.metadata.get("change_tracking")
        if not isinstance(declared, dict):
            continue
        policy = ChangeMergePolicy(
            change_detection=bool(declared.get("change_detection")),
            soft_delete=bool(declared.get("soft_delete")),
            current_view=bool(declared.get("current_view")),
        )
        try:
            require_change_merge_support(table_store, policy)
        except PhloConfigError:
            problems.append(
                f"{asset.key} uses change_tracking, which the new table store does not do. "
                "Remove it from the asset"
            )
    return problems
