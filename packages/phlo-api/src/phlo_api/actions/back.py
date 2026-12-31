"""What takes an action back, where phlo has something that does."""

from __future__ import annotations

from collections.abc import Callable, Mapping
from typing import Any

from phlo.alerts import OBSERVATORY

from phlo_api.actions.catalogue import FILE
from phlo_api.actions.kept import Request, Step

Again = tuple[str, dict[str, Any]]


def _with(name: str, *kept: str) -> Callable[[Step], Again | None]:
    """The action ``name`` with some of the same arguments."""
    return lambda step: (name, {key: step.arguments[key] for key in kept})


def _version(name: str, key: str) -> Callable[[Step], Again | None]:
    """The action ``name`` on what is there now, at the version that this step left it at."""

    def back(step: Step) -> Again | None:
        version = _found(step.result, "version")
        if version is None:
            return None
        arguments = {"env": step.arguments["env"], key: step.arguments[key]}
        return name, {**arguments, "expected_version": version}

    return back


def _found(result: Any, name: str) -> Any:
    if not isinstance(result, Mapping):
        return None
    if name in result:
        return result[name]
    return next(
        (value for part in result.values() if (value := _found(part, name)) is not None), None
    )


def _schedule(step: Step) -> Again:
    turned_on = step.arguments["action"] == "resume"
    return "schedule_action", {
        **step.arguments,
        "action": "pause" if turned_on else "resume",
        "expected_status": "RUNNING" if turned_on else "STOPPED",
    }


def _branch(step: Step) -> Again | None:
    made = _found(step.result, "resulting_hash") or _found(step.result, "source_hash")
    if made is None:
        return None
    arguments = {"env": step.arguments["env"], "branch_name": step.arguments["name"]}
    return "branch_delete", {**arguments, "expected_hash": made}


def _made(name: str, takes: str) -> Callable[[Step], Again | None]:
    """The action ``name`` on what this step made."""

    def back(step: Step) -> Again | None:
        made = _found(step.result, "id")
        return (name, {"env": step.arguments["env"], takes: made}) if made else None

    return back


def _live_change(step: Step) -> Again | None:
    """Saved words are a change to the project, which is live unless it waits for a review."""
    if _found(step.result, "state") != "live":
        return None
    return "change_undo", {
        "env": step.arguments["env"],
        "change_id": _found(step.result, "change"),
    }


def _follow(step: Step) -> Again:
    watching = step.arguments.get("watching", True)
    return "problem_watch", {**step.arguments, "watching": not watching}


def _alerts(step: Step) -> Again:
    here = step.arguments["place"] == OBSERVATORY
    return ("alerts.observatory.off" if here else "alerts.address.off"), {}


_BACK: dict[str, Callable[[Step], Again | None]] = {
    FILE: lambda step: (FILE, {"path": step.arguments["path"], "content": step.was}),
    "branch_create": _branch,
    "change_create": _made("change_throw_away", "change_id"),
    "change_live": _with("change_undo", "env", "change_id"),
    "change_new_model": _made("change_throw_away", "change_id"),
    "data_product_archive": _version("data_product_restore", "product_id"),
    "data_product_restore": _version("data_product_archive", "product_id"),
    "descriptions_save": _live_change,
    "file_table_create": _with("file_table_undo", "env", "table"),
    "job_describe": _live_change,
    "metric_model_archive": _version("metric_model_restore", "model_id"),
    "metric_model_restore": _version("metric_model_archive", "model_id"),
    "problem_pause": _with("problem_start", "env", "problem_id"),
    "problem_solve": _with("problem_reopen", "env", "problem_id"),
    "problem_watch": _follow,
    "schedule_action": _schedule,
    "semantic_descriptions_save": _live_change,
    "table_list_create": _made("table_list_delete", "list_id"),
    "alerts.on": _alerts,
    "alerts.observatory.off": lambda _step: ("alerts.observatory.on", {}),
    "alerts.observatory.on": lambda _step: ("alerts.observatory.off", {}),
    "backups.remote.on": lambda _step: ("backups.remote.off", {}),
    "backups.schedule.on": lambda _step: ("backups.schedule.off", {}),
    "secrets.swap": lambda _step: ("secrets.swap.undo", {}),
    "services.stop": _with("services.start.chosen", "services"),
    "tools.add": _with("tools.remove", "name"),
}


def way_back(request: Request) -> list[Again] | None:
    """The steps that take a whole request back, the last one first. None when it has none."""
    if request.undone_by is not None or request.undoes is not None:
        return None
    done = [step for step in request.steps if step.state == "done"]
    if not done:
        return None
    back = [found(step) if (found := _BACK.get(step.action)) else None for step in reversed(done)]
    whole = [one for one in back if one is not None]
    return whole if len(whole) == len(back) else None


__all__ = ["way_back"]
