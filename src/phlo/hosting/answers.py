"""What this computer asks of the phlo on the machine, answered with JSON."""

from __future__ import annotations

import json
import sys
import time
from datetime import datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any

from phlo.config.process import get_process_settings
from phlo.deploy.answers import answer
from phlo.hosting import machine

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence


def _begin(root: Path) -> dict[str, Any]:
    """Say that the project is complete and its version live, so that the keeper starts."""
    from phlo.deploy.engine import record_first

    record_first(root, by=get_process_settings().phlo_asked_by)
    mark = root / machine.MARK
    mark.parent.mkdir(parents=True, exist_ok=True)
    mark.touch()
    return {}


def _take_secrets(root: Path, values: Mapping[str, str]) -> dict[str, Any]:
    from phlo.config.project_secrets import update_project_secrets

    update_project_secrets(root / ".phlo", dict(values))
    return {"names": sorted(values)}


def _secret_names(root: Path) -> dict[str, Any]:
    from phlo.config.project_secrets import read_project_secrets

    return {
        "names": sorted(
            name for name, value in read_project_secrets(root / ".phlo").items() if value
        )
    }


def _shared(root: Path) -> dict[str, Any]:
    """The address that others open Observatory by, if there is one."""
    from phlo.config.sharing import shared

    sharing = shared(root)
    return {"url": sharing.url if sharing else None}


def _roles(root: Path, commit: str) -> dict[str, Any]:
    """The files about people that were changed here, and that ``commit`` changes too."""
    from phlo.deploy.roles import in_the_way

    return {
        "files": {
            path: {"base": file.base or "", "now": file.now}
            for path, file in in_the_way(root, commit).items()
            if file.now is not None
        }
    }


def _wait_until_known(project: Any, orchestrator: Any, seconds: float) -> None:
    """Give a worker that just started the time to read the schedules of its version."""
    from phlo.deploy.engine import read_versions

    live = read_versions(project.root).live
    since = datetime.fromisoformat(live.at).timestamp() if live else 0.0
    deadline = time.monotonic() + seconds
    while orchestrator.activity(project, since=since).starting and time.monotonic() < deadline:
        time.sleep(1)


def _wakes(root: Path, seconds: float) -> dict[str, Any]:
    """When the machine is awake by itself, for the person who set it up."""
    from phlo.capabilities.interfaces import SleepingOrchestrator
    from phlo.config.project import load_project_model, project_timezone
    from phlo.hosting.keeper import Project
    from phlo.orchestrators.selection import get_active_orchestrator

    project, orchestrator, config = (
        Project(root),
        get_active_orchestrator(),
        load_project_model(root),
    )
    if not isinstance(orchestrator, SleepingOrchestrator):
        raise RuntimeError(f"{orchestrator.metadata.name} cannot say when its next run is due")
    _wait_until_known(project, orchestrator, seconds)
    zone = project_timezone(root).key
    times = [
        {"cron": item.cron, "timezone": item.timezone, "for": "loads"}
        for item in orchestrator.wake_times(project)
    ]
    if config.backup.schedule:
        times.append({"cron": config.backup.schedule, "timezone": zone, "for": "backup"})
    host = config.host
    times += [
        {"cron": text, "timezone": zone, "for": "host.wake"} for text in (host.wake if host else [])
    ]
    hours = [{"cron": text, "timezone": zone} for text in (host.awake if host else [])]
    return {"times": times, "hours": hours, "watches": list(orchestrator.watches(project))}


def main(arguments: Sequence[str]) -> int:
    """Answer one question with a JSON object on the last line of standard output."""
    root = Path.cwd()
    match arguments[0]:
        case "begin":
            return answer(lambda: _begin(root))
        case "secrets":
            return answer(lambda: _take_secrets(root, json.load(sys.stdin)))
        case "secret-names":
            return answer(lambda: _secret_names(root))
        case "shared":
            return answer(lambda: _shared(root))
        case "roles":
            return answer(lambda: _roles(root, arguments[1]))
        case _:
            return answer(lambda: _wakes(root, float(arguments[1])))


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
