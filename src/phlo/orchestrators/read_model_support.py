"""What every ``orchestrator_read_model`` needs: asset keys, the default ref, days, events.

An orchestrator package implements :class:`~phlo.capabilities.orchestrator_reads.
OrchestratorReadModel` over its own records; the parts here do not depend on
which orchestrator that is.
"""

from __future__ import annotations

from collections.abc import Mapping
from datetime import UTC, date, datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

from phlo.capabilities.events import EventSourceInvalid, EventSourceUnavailable
from phlo.capabilities.orchestrator_reads import (
    AssetKey,
    OrchestratorActionRefused,
    OrchestratorInvalid,
    OrchestratorReadModel,
    OrchestratorRun,
    OrchestratorUnavailable,
    RunStatus,
)
from phlo.orchestrators.partition_keys import DAILY_START_DATE, partition_timezone


def asset_key(key: str) -> AssetKey:
    """A phlo asset key string as a key path (``a.b`` is ``("a", "b")``, as on Dagster)."""
    return tuple(key.split(".")) if "." in key else (key,)


def key_string(key: AssetKey) -> str:
    """The phlo asset key string of a key path."""
    return ".".join(key)


def default_ref() -> str | None:
    """The default environment's ref: where a run started without one writes."""
    from phlo.config.project import get_default_environment, get_environment_targets

    try:
        return get_environment_targets()[get_default_environment()].nessie_ref
    except (OSError, ValueError, TypeError, KeyError):
        return None


def daily_partition_keys(spec: Mapping[str, Any], now: datetime | None = None) -> list[str]:
    """Every complete day of a daily partition, newest first (as Dagster lists them)."""
    named = spec.get("timezone")
    zone = ZoneInfo(named) if named else partition_timezone()
    start = date.fromisoformat(spec.get("start_date") or DAILY_START_DATE)
    moment = (now or datetime.now(UTC)).astimezone(zone)
    newest = moment.date() - timedelta(days=1)
    days = (newest - start).days
    return [(newest - timedelta(days=offset)).isoformat() for offset in range(max(days + 1, 0))]


def event_run_row(run: OrchestratorRun) -> dict[str, Any]:
    """One run in the shared run-row shape of :mod:`phlo.capabilities.events`."""
    return {
        "runId": run.run_id,
        "launchRunId": run.launch_run_id,
        "status": run.status,
        "tags": [{"key": key, "value": value} for key, value in sorted(run.tags.items())],
        "repositoryOrigin": {"repositoryLocationName": run.location},
    }


# A run that is being cancelled may not have begun, so asking for those can bring what waits.
_BEGUN: tuple[RunStatus, ...] = ("STARTED", "SUCCESS", "FAILURE", "CANCELED")


class ReadModelEventSource:
    """An orchestrator's location and recent runs, for the environment feed (``/v1/events``)."""

    def __init__(self, model: OrchestratorReadModel) -> None:
        self._model = model

    async def locations(self) -> set[str]:
        """The code locations the orchestrator serves."""
        try:
            return await self._model.locations()
        except (OrchestratorUnavailable, OrchestratorActionRefused) as exc:
            raise EventSourceUnavailable(str(exc)) from exc
        except OrchestratorInvalid as exc:
            raise EventSourceInvalid(str(exc)) from exc

    async def list_runs(self, limit: int) -> list[dict[str, Any]]:
        """The newest runs as run rows, with the latest that have begun.

        A load of many days can create hundreds of runs at once. The newest are then its last
        days, which only wait, while something happens to the others.
        """
        try:
            newest = (await self._model.list_runs(limit=limit)).runs
            begun = []
            if any(run.status == "QUEUED" for run in newest):
                begun = (await self._model.list_runs(limit=limit, statuses=_BEGUN)).runs
        except (OrchestratorUnavailable, OrchestratorActionRefused) as exc:
            raise EventSourceUnavailable(str(exc)) from exc
        except OrchestratorInvalid as exc:
            raise EventSourceInvalid(str(exc)) from exc
        half = limit // 2 if begun else limit
        found = {run.run_id: run for run in [*newest[:half], *begun, *newest[half:]]}
        return [event_run_row(run) for run in list(found.values())[:limit]]
