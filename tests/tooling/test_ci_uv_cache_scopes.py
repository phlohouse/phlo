"""Which pull request jobs use a uv cache, and that no two share one."""

import re
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[2]


def _render(value, context):
    """Resolve the context references and boolean choice used by cache inputs."""

    def expression(match):
        body = match[1].strip()
        if " && " in body:
            condition, choices = body.split(" && ")
            yes, no = choices.split(" || ")
            return (yes if context[condition] else no).strip("'")
        return context[body]

    return re.sub(r"\$\{\{\s*(.*?)\s*\}\}", expression, str(value))


def _setup_steps(steps, context):
    for step in steps:
        uses = step.get("uses", "")
        if uses.startswith("astral-sh/setup-uv@"):
            yield step.get("with", {}), context
        elif uses.startswith("./.github/actions/"):
            action = yaml.safe_load((ROOT / uses / "action.yml").read_text())
            inputs = {
                name: spec.get("default", "") for name, spec in action.get("inputs", {}).items()
            } | step.get("with", {})
            nested = context | {
                f"inputs.{name}": _render(value, context) for name, value in inputs.items()
            }
            yield from _setup_steps(action["runs"].get("steps", []), nested)


def _pr_consumers(python_selected=True):
    """Follow reusable workflows and composite actions, including nested callers."""
    pending = [".github/workflows/pr.yml"]
    seen = set()
    consumers = {}
    while pending:
        path = pending.pop()
        if path in seen:
            continue
        seen.add(path)
        workflow = yaml.safe_load((ROOT / path).read_text())
        for job_id, job in workflow["jobs"].items():
            if job.get("uses", "").startswith("./.github/workflows/"):
                pending.append(job["uses"].removeprefix("./"))
            context = {
                "fromJSON(inputs.selection).python": python_selected,
                **{
                    f"env.{name}": value
                    for name, value in (workflow.get("env", {}) | job.get("env", {})).items()
                },
            }
            for settings, resolved in _setup_steps(job.get("steps", []), context):
                key = (Path(path).name, job_id)
                assert key not in consumers, f"Review the multiple uv cache lifecycles in {key}"
                if str(settings.get("enable-cache", "auto")).lower() == "false":
                    consumers[key] = None
                else:
                    assert settings.get("cache-suffix"), f"Unscoped uv cache in {key}"
                    consumers[key] = _render(settings["cache-suffix"], resolved)
    return consumers


@pytest.mark.parametrize("python_selected", [True, False])
def test_full_installs_use_no_uv_cache_and_partial_ones_do_not_share(python_selected):
    consumers = _pr_consumers(python_selected)
    workspace_jobs = {
        ("ci.yml", "python-tests"),
        ("ci.yml", "frontend"),
        ("integration.yml", "contracts"),
        ("integration.yml", "operations"),
    }

    # The full install downloads its wheels faster than a cache of them arrives, and
    # scripts/workspace_installs.py keeps what uv builds. So no uv cache may come back here.
    assert {consumers[job] for job in workspace_jobs} == {None}

    # The jobs that do use one are named apart, since setup-uv never replaces an entry and a
    # small install would otherwise take the place of a full one.
    quality = consumers["ci.yml", "python-quality"]
    assert (quality == "workspace-dev-3.12") is python_selected
    others = [key for job, key in consumers.items() if job not in workspace_jobs and key]
    assert len(others) == len(set(others))
