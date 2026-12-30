"""Create a dbt project's views without running its assets (``phlo migrate stack``)."""

from __future__ import annotations

import subprocess
import sys
from typing import TYPE_CHECKING

from phlo.plugins.base.transformation_provider import BuiltView

if TYPE_CHECKING:
    from pathlib import Path

VIEWS = "config.materialized:view"
_ERROR_LIMIT = 500


def build_views() -> list[BuiltView]:
    """Run every model that is a view, in each activated dbt project."""
    from phlo_dbt.exec_env import exec_command
    from phlo_dbt.runtime_config import resolve_dbt_target_name
    from phlo_dbt.settings import get_settings
    from phlo_dbt.transformer import ensure_compiled

    settings = get_settings()
    built: list[BuiltView] = []
    for project_dir in settings.dbt_project_paths:
        if not (project_dir / "dbt_project.yml").exists():
            continue
        profiles_dir = settings.dbt_profiles_path_for(project_dir)
        ensure_compiled(project_dir, profiles_dir)
        target = resolve_dbt_target_name()
        results = project_dir / "target" / "run_results.json"
        results.unlink(missing_ok=True)
        command = ["dbt", "run", "--select", VIEWS, "--target", target]
        command += ["--project-dir", str(project_dir), "--profiles-dir", str(profiles_dir)]
        wrapped = exec_command(command, project_dir=str(project_dir), target=target)
        finished = subprocess.run(
            [sys.executable, *wrapped[1:]],
            cwd=project_dir,
            capture_output=True,
            text=True,
            check=False,
        )
        built.extend(_outcomes(project_dir.name, results, finished))
    return built


def _outcomes(
    project: str, results: Path, finished: subprocess.CompletedProcess[str]
) -> list[BuiltView]:
    from phlo_dbt.transformer import _read_run_results

    payload = _read_run_results(results)
    if payload is None:
        if finished.returncode == 0:
            return []  # The project has no views.
        output = (finished.stdout or finished.stderr).strip()
        return [BuiltView(name=project, error=output[-_ERROR_LIMIT:] or "dbt did not run")]
    return [
        BuiltView(
            name=str(item.get("unique_id", "")).rsplit(".", 1)[-1],
            error=None
            if item.get("status") == "success"
            else str(item.get("message") or item.get("status"))[:_ERROR_LIMIT],
        )
        for item in payload.get("results", [])
    ]
