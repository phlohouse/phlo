"""Airflow's ``orchestrator_read_model``: the Observatory's view of a project on Airflow.

Everything comes from Airflow's REST API v2 (``/api/v2``) and the descriptors
phlo puts on each Airflow asset (:mod:`phlo_airflow.descriptor`), so the API
process needs neither Airflow nor the project's code (ADR 0127):

* assets: ``GET /assets`` (one Airflow asset per phlo asset, ``phlo://`` URIs);
* writes: ``GET /assets/events``, each event's ``extra`` holding the write's
  metadata, partition and ref;
* jobs and schedules: the DAGs tagged ``phlo-asset``; a DAG with a timetable
  is a schedule, running while the DAG is unpaused;
* runs: DAG runs of those DAGs, with phlo's run tags from the run's ``conf``.
  A run's phlo id is ``<dag_id>~<dag_run_id>`` (Airflow run ids are unique per
  DAG only). A run without ``phlo/ref`` (a schedule started it) wrote to the
  default environment's ref and is reported with it;
* checks: the ``check__<name>`` tasks of the asset's DAG;
* launch, retry (clear the failed tasks), cancel (mark the run failed, noting
  who cancelled it) and schedule start/stop (unpause/pause the DAG).

Airflow's own sign-in applies: with ``SIMPLE_AUTH_MANAGER_ALL_ADMINS`` (phlo's
stack) requests need no credentials, else ``AIRFLOW_API_USERNAME`` and
``AIRFLOW_API_PASSWORD`` from the project environment get a token.

This module imports nothing from Airflow.
"""

from __future__ import annotations

import asyncio
from collections.abc import Mapping, Sequence
from dataclasses import replace
from datetime import UTC, date, datetime, timedelta
from typing import Any
from urllib.parse import quote
from zoneinfo import ZoneInfo

import httpx
from phlo.capabilities.orchestrator_reads import (
    ALL_FEATURES,
    AssetKey,
    CheckStatus,
    OrchestratorActionRefused,
    OrchestratorAsset,
    OrchestratorCheck,
    OrchestratorCheckExecution,
    OrchestratorInvalid,
    OrchestratorJob,
    OrchestratorMaterialization,
    OrchestratorRun,
    OrchestratorRunEvent,
    OrchestratorRunPage,
    OrchestratorSchedule,
    OrchestratorStepLog,
    OrchestratorUnavailable,
    RunStatus,
)
from phlo.config.env import project_env_value
from phlo.config.network import resolve_url
from phlo.orchestrators.partition_keys import DAILY_START_DATE, DAILY_TIMEZONE

from phlo_airflow import descriptor, naming

DEFAULT_API_URL = "http://airflow:8080"
RUN_ID_SEPARATOR = "~"
LOCATION = "airflow"
CANCEL_NOTE_PREFIX = "Cancelled by phlo"
_PAGE = 100
_EVENT_SCAN_LIMIT = 1000
_LOG_BYTES = 256 * 1024
_TIMEOUT = 10.0

_STATES_FROM_AIRFLOW: dict[str, RunStatus] = {
    "queued": "QUEUED",
    "running": "STARTED",
    "success": "SUCCESS",
    "failed": "FAILURE",
}
_STATES_TO_AIRFLOW: dict[str, str] = {
    "QUEUED": "queued",
    "NOT_STARTED": "queued",
    "STARTING": "queued",
    "STARTED": "running",
    "CANCELING": "running",
    "SUCCESS": "success",
    "FAILURE": "failed",
    "CANCELED": "failed",
}


def api_url() -> str:
    """The Airflow API server, from ``AIRFLOW_API_URL`` or the stack's service."""
    return resolve_url(
        project_env_value("AIRFLOW_API_URL") or DEFAULT_API_URL, port_env_var="AIRFLOW_PORT"
    ).rstrip("/")


def phlo_run_id(dag_id: str, dag_run_id: str) -> str:
    """The id phlo gives an Airflow DAG run."""
    return f"{dag_id}{RUN_ID_SEPARATOR}{dag_run_id}"


def split_run_id(run_id: str) -> tuple[str, str]:
    """The DAG id and DAG run id of a phlo run id; ValueError when it is not one."""
    dag_id, separator, dag_run_id = run_id.partition(RUN_ID_SEPARATOR)
    if not separator or not dag_id or not dag_run_id:
        raise ValueError(f"{run_id!r} is not an Airflow run id")
    return dag_id, dag_run_id


def asset_key(key: str) -> AssetKey:
    """A phlo asset key string as a key path (``a.b`` is ``("a", "b")``, as on Dagster)."""
    return tuple(key.split(".")) if "." in key else (key,)


def key_string(key: AssetKey) -> str:
    """The phlo asset key string of a key path."""
    return ".".join(key)


def _time(value: Any) -> datetime | None:
    if value is None:
        return None
    if not isinstance(value, str):
        raise OrchestratorInvalid("Airflow returned an invalid timestamp.")
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError as exc:
        raise OrchestratorInvalid("Airflow returned an invalid timestamp.") from exc
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=UTC)


def _default_ref() -> str | None:
    """The default environment's ref: where a run started without one writes."""
    from phlo.config.project import get_default_environment, get_environment_targets

    try:
        return get_environment_targets()[get_default_environment()].nessie_ref
    except (OSError, ValueError, TypeError, KeyError):
        return None


def daily_partition_keys(spec: Mapping[str, Any], now: datetime | None = None) -> list[str]:
    """Every complete day of a daily partition, newest first (as Dagster lists them)."""
    zone = ZoneInfo(spec.get("timezone") or DAILY_TIMEZONE)
    start = date.fromisoformat(spec.get("start_date") or DAILY_START_DATE)
    moment = (now or datetime.now(UTC)).astimezone(zone)
    newest = moment.date() - timedelta(days=1)
    days = (newest - start).days
    return [(newest - timedelta(days=offset)).isoformat() for offset in range(max(days + 1, 0))]


class AirflowClient:
    """A small async client for Airflow's REST API v2."""

    def __init__(self, base_url: str | None = None, transport: Any = None) -> None:
        self._base_url = base_url
        self._transport = transport
        self._token: str | None = None

    def _url(self) -> str:
        return self._base_url or api_url()

    async def _get_token(self, client: httpx.AsyncClient) -> str:
        username = project_env_value("AIRFLOW_API_USERNAME")
        password = project_env_value("AIRFLOW_API_PASSWORD")
        if username and password:
            response = await client.post(
                "/auth/token", json={"username": username, "password": password}
            )
        else:
            # Airflow's simple auth manager with every user an admin (phlo's stack).
            response = await client.get("/auth/token")
        if response.status_code >= 400:
            raise OrchestratorUnavailable(
                "Airflow refused the API sign-in. Set AIRFLOW_API_USERNAME and "
                "AIRFLOW_API_PASSWORD for phlo-api."
            )
        token = response.json().get("access_token")
        if not isinstance(token, str) or not token:
            raise OrchestratorInvalid("Airflow returned no API token.")
        return token

    async def request(
        self,
        method: str,
        path: str,
        *,
        params: Any = None,
        json: Any = None,
        accept: str = "application/json",
    ) -> Any:
        """Call ``/api/v2<path>``; None for 404, raises for other failures."""
        try:
            async with httpx.AsyncClient(
                base_url=self._url(), timeout=_TIMEOUT, transport=self._transport
            ) as client:
                for attempt in range(2):
                    headers = {"Accept": accept}
                    if self._token:
                        headers["Authorization"] = f"Bearer {self._token}"
                    response = await client.request(
                        method, f"/api/v2{path}", params=params, json=json, headers=headers
                    )
                    if response.status_code in {401, 403} and attempt == 0:
                        self._token = await self._get_token(client)
                        continue
                    break
        except httpx.HTTPError as exc:
            raise OrchestratorUnavailable("Airflow is unavailable.") from exc
        if response.status_code == 404:
            return None
        if response.status_code in {401, 403}:
            raise OrchestratorUnavailable("Airflow refused phlo-api's request.")
        if response.status_code in {400, 409, 422}:
            raise OrchestratorActionRefused(_detail(response))
        if response.status_code >= 400:
            raise OrchestratorUnavailable(f"Airflow answered HTTP {response.status_code}.")
        if accept != "application/json":
            return response.text
        try:
            return response.json()
        except ValueError as exc:
            raise OrchestratorInvalid("Airflow returned invalid JSON.") from exc


def _detail(response: httpx.Response) -> str:
    try:
        detail = response.json().get("detail")
    except (ValueError, AttributeError):
        detail = None
    text = detail if isinstance(detail, str) else response.text[:300]
    return f"Airflow refused the request: {text}"


def _items(payload: Any, field: str) -> list[dict[str, Any]]:
    items = payload.get(field) if isinstance(payload, dict) else None
    if not isinstance(items, list) or any(not isinstance(item, dict) for item in items):
        raise OrchestratorInvalid(f"Airflow returned an invalid {field} list.")
    return items


class AirflowReadModel:
    """The ``orchestrator_read_model`` of a project that runs on Airflow."""

    def __init__(self, client: AirflowClient | None = None) -> None:
        self._client = client or AirflowClient()

    @property
    def features(self) -> frozenset[str]:
        return ALL_FEATURES

    async def _get(self, path: str, **params: Any) -> Any:
        return await self._client.request("GET", path, params=params or None)

    async def _pages(self, path: str, field: str, *, limit: int, **params: Any) -> list[dict]:
        found: list[dict[str, Any]] = []
        offset = 0
        while len(found) < limit:
            size = min(_PAGE, limit - len(found))
            payload = await self._get(path, limit=size, offset=offset, **params)
            if payload is None:
                return found
            items = _items(payload, field)
            found.extend(items)
            offset += len(items)
            total = payload.get("total_entries")
            if len(items) < size or (isinstance(total, int) and offset >= total):
                break
        return found

    # --- readers -----------------------------------------------------------

    async def locations(self) -> set[str]:
        health = await self._client.request("GET", "/monitor/health")
        if not isinstance(health, dict):
            raise OrchestratorUnavailable("Airflow is unavailable.")
        return {LOCATION}

    async def _airflow_assets(self) -> list[dict[str, Any]]:
        assets = await self._pages(
            "/assets",
            "assets",
            limit=10_000,
            uri_prefix_pattern=f"{naming.ASSET_URI_SCHEME}://asset/",
        )
        return [asset for asset in assets if isinstance(asset.get("name"), str)]

    async def list_assets(self) -> list[OrchestratorAsset]:
        return [_asset(item) for item in await self._airflow_assets()]

    async def _dag_asset_keys(self) -> dict[str, tuple[AssetKey, ...]]:
        """Each asset DAG's assets: an Airflow run always runs every one of them."""
        by_dag: dict[str, list[AssetKey]] = {}
        for item in await self.list_assets():
            for job_id in item.job_ids:
                by_dag.setdefault(job_id, []).append(item.key)
        return {dag_id: tuple(sorted(keys)) for dag_id, keys in by_dag.items()}

    async def _with_assets(self, runs: list[OrchestratorRun]) -> list[OrchestratorRun]:
        if not runs:
            return runs
        by_dag = await self._dag_asset_keys()
        return [replace(run, assets=by_dag.get(run.job_id, ())) for run in runs]

    async def _dags(self) -> list[dict[str, Any]]:
        return await self._pages("/dags", "dags", limit=10_000, tags=[naming.ASSET_TAG])

    async def list_jobs(self) -> list[OrchestratorJob]:
        assets = await self.list_assets()
        by_dag: dict[str, list[AssetKey]] = {}
        for item in assets:
            for job_id in item.job_ids:
                by_dag.setdefault(job_id, []).append(item.key)
        jobs = []
        for dag in await self._dags():
            dag_id = dag.get("dag_id")
            if not isinstance(dag_id, str):
                raise OrchestratorInvalid("Airflow returned a DAG without an id.")
            owners = tuple(
                owner for owner in dag.get("owners") or [] if owner and owner != "airflow"
            )
            jobs.append(
                OrchestratorJob(
                    job_id=dag_id,
                    assets=tuple(sorted(by_dag.get(dag_id, []))),
                    description=dag.get("description"),
                    tags={
                        tag["name"]: "true"
                        for tag in dag.get("tags") or []
                        if isinstance(tag, dict) and isinstance(tag.get("name"), str)
                    },
                    owners=owners,
                )
            )
        return jobs

    async def list_schedules(self) -> list[OrchestratorSchedule]:
        return [
            _schedule(dag)
            for dag in await self._dags()
            if dag.get("timetable_summary") not in (None, "", "None")
        ]

    async def set_schedule_running(self, schedule_id: str, running: bool) -> OrchestratorSchedule:
        dag = await self._client.request(
            "PATCH", f"/dags/{quote(schedule_id, safe='')}", json={"is_paused": not running}
        )
        if dag is None:
            raise OrchestratorActionRefused(f"Airflow has no DAG {schedule_id!r}.")
        return _schedule(dag)

    async def _runs(
        self,
        *,
        limit: int,
        offset: int = 0,
        dag_id: str | None = None,
        states: Sequence[str] = (),
    ) -> list[dict[str, Any]]:
        params: dict[str, Any] = {
            "limit": limit,
            "offset": offset,
            "order_by": "-run_after",
            "tags": [naming.ASSET_TAG],
        }
        if states:
            params["state"] = list(states)
        payload = await self._client.request(
            "GET", f"/dags/{quote(dag_id or '~', safe='~')}/dagRuns", params=params
        )
        if payload is None:
            return []
        return _items(payload, "dag_runs")

    async def list_runs(
        self,
        *,
        limit: int,
        cursor: str | None = None,
        job_id: str | None = None,
        statuses: Sequence[RunStatus] | None = None,
    ) -> OrchestratorRunPage:
        try:
            offset = int(cursor) if cursor else 0
        except ValueError as exc:
            raise OrchestratorActionRefused("Invalid Airflow run cursor.") from exc
        states = sorted({_STATES_TO_AIRFLOW[status] for status in statuses or ()})
        rows = await self._runs(limit=limit, offset=offset, dag_id=job_id, states=states)
        ref = _default_ref()
        runs = await self._with_assets([_run(row, ref) for row in rows])
        if statuses:
            runs = [run for run in runs if run.status in statuses]
        next_cursor = str(offset + len(rows)) if len(rows) == limit else None
        return OrchestratorRunPage(runs=runs, next_cursor=next_cursor)

    async def _dag_run(self, run_id: str) -> dict[str, Any] | None:
        try:
            dag_id, dag_run_id = split_run_id(run_id)
        except ValueError:
            return None
        return await self._get(
            f"/dags/{quote(dag_id, safe='')}/dagRuns/{quote(dag_run_id, safe='')}"
        )

    async def get_run(self, run_id: str) -> OrchestratorRun | None:
        row = await self._dag_run(run_id)
        if row is None:
            return None
        return (await self._with_assets([_run(row, _default_ref())]))[0]

    async def _task_instances(self, run_id: str) -> list[dict[str, Any]]:
        dag_id, dag_run_id = split_run_id(run_id)
        payload = await self._get(
            f"/dags/{quote(dag_id, safe='')}/dagRuns/{quote(dag_run_id, safe='')}/taskInstances",
            limit=_PAGE,
        )
        return _items(payload, "task_instances") if payload is not None else []

    async def run_events(self, run_id: str) -> list[OrchestratorRunEvent]:
        row = await self._dag_run(run_id)
        if row is None:
            return []
        run = _run(row, _default_ref())
        events: list[OrchestratorRunEvent] = [
            OrchestratorRunEvent(
                event_type="RUN_ENQUEUED",
                message=f"Airflow queued {run.job_id}.",
                timestamp=run.created_at,
            )
        ]
        if run.started_at:
            events.append(
                OrchestratorRunEvent(
                    event_type="RUN_START",
                    message="Run started.",
                    timestamp=run.started_at,
                )
            )
        for task in await self._task_instances(run_id):
            events.extend(_task_events(task))
        if run.ended_at:
            outcome = {
                "SUCCESS": ("RUN_SUCCESS", "Run succeeded.", "INFO"),
                "CANCELED": ("RUN_CANCELED", row.get("note") or "Run cancelled.", "WARNING"),
            }.get(run.status, ("RUN_FAILURE", "Run failed.", "ERROR"))
            events.append(
                OrchestratorRunEvent(
                    event_type=outcome[0],
                    message=outcome[1],
                    timestamp=run.ended_at,
                    level=outcome[2],
                )
            )
        return sorted(events, key=lambda event: event.timestamp)

    async def run_logs(self, run_id: str) -> list[OrchestratorStepLog]:
        dag_id, dag_run_id = split_run_id(run_id)
        logs = []
        for task in await self._task_instances(run_id):
            task_id = task.get("task_id")
            tries = task.get("try_number")
            if not isinstance(task_id, str):
                continue
            if not isinstance(tries, int) or tries < 1:
                logs.append(OrchestratorStepLog(step_key=task_id, text=None, available=False))
                continue
            payload = await self._client.request(
                "GET",
                f"/dags/{quote(dag_id, safe='')}/dagRuns/{quote(dag_run_id, safe='')}"
                f"/taskInstances/{quote(task_id, safe='')}/logs/{tries}",
                params={"full_content": "true"},
            )
            text = _log_text(payload)
            truncated = text is not None and len(text.encode()) > _LOG_BYTES
            if truncated and text is not None:
                text = text.encode()[-_LOG_BYTES:].decode(errors="ignore")
            logs.append(
                OrchestratorStepLog(
                    step_key=task_id, text=text, available=text is not None, truncated=truncated
                )
            )
        return logs

    async def list_materializations(
        self, asset_keys: Sequence[AssetKey] | None, *, limit_per_asset: int
    ) -> list[OrchestratorMaterialization]:
        if limit_per_asset < 1:
            return []
        assets = await self._airflow_assets()
        wanted = {key_string(key) for key in asset_keys} if asset_keys is not None else None
        selected = [item for item in assets if wanted is None or item["name"] in wanted]
        events: list[dict[str, Any]] = []
        if wanted is not None and len(selected) <= 5:
            for item in selected:
                events.extend(
                    await self._pages(
                        "/assets/events",
                        "asset_events",
                        limit=limit_per_asset,
                        asset_id=item["id"],
                        order_by="-timestamp",
                    )
                )
        else:
            names = {item["name"] for item in selected}
            scanned = await self._pages(
                "/assets/events", "asset_events", limit=_EVENT_SCAN_LIMIT, order_by="-timestamp"
            )
            counts: dict[str, int] = {}
            for event in scanned:
                name = event.get("name")
                if (
                    isinstance(name, str)
                    and name in names
                    and counts.get(name, 0) < limit_per_asset
                ):
                    counts[name] = counts.get(name, 0) + 1
                    events.append(event)
        runs = await self._runs_for_events(events)
        found = []
        for event in events:
            item = _materialization(event, runs)
            if item is not None:
                found.append(item)
        return sorted(found, key=lambda item: item.timestamp, reverse=True)

    async def _runs_for_events(
        self, events: Sequence[Mapping[str, Any]]
    ) -> dict[tuple[str, str], OrchestratorRun]:
        wanted = {
            (event["source_dag_id"], event["source_run_id"])
            for event in events
            if isinstance(event.get("source_dag_id"), str)
            and isinstance(event.get("source_run_id"), str)
        }
        if not wanted:
            return {}
        ref = _default_ref()
        found: dict[tuple[str, str], OrchestratorRun] = {}
        for row in await self._runs(limit=_PAGE):
            dag_id, dag_run_id = row.get("dag_id"), row.get("dag_run_id")
            if (
                isinstance(dag_id, str)
                and isinstance(dag_run_id, str)
                and (dag_id, dag_run_id) in wanted
            ):
                found[(dag_id, dag_run_id)] = _run(row, ref)
        missing = [key for key in wanted if key not in found][:50]
        rows = await asyncio.gather(*(self._dag_run(phlo_run_id(*key)) for key in missing))
        for key, row in zip(missing, rows, strict=True):
            if row is not None:
                found[key] = _run(row, ref)
        return found

    async def list_check_executions(
        self, asset_key: AssetKey, *, limit: int
    ) -> list[OrchestratorCheckExecution]:
        matches = [item for item in await self._airflow_assets() if _asset(item).key == asset_key]
        if not matches:
            return []
        declared = _descriptor(matches[0])
        dag_id = declared.get("dag_id")
        if not isinstance(dag_id, str) or not dag_id:
            return []
        checks = [
            check
            for check in declared.get("checks") or []
            if isinstance(check, dict) and isinstance(check.get("name"), str)
        ]
        blocking = {check["name"]: bool(check.get("blocking", True)) for check in checks}
        ref = _default_ref()
        runs: dict[str, OrchestratorRun | None] = {}

        async def run_for(dag_run_id: str) -> OrchestratorRun | None:
            run_id = phlo_run_id(dag_id, dag_run_id)
            if run_id not in runs:
                row = await self._dag_run(run_id)
                runs[run_id] = _run(row, ref) if row is not None else None
            return runs[run_id]

        executions: list[OrchestratorCheckExecution] = []
        for check in checks:
            task_id = check.get("task")
            if not isinstance(task_id, str):
                continue
            for task in await self._task_runs(dag_id, task_id, limit):
                dag_run_id, when = (
                    task.get("dag_run_id"),
                    _time(task.get("end_date") or task.get("start_date")),
                )
                if not isinstance(dag_run_id, str) or when is None:
                    continue
                status: CheckStatus = _CHECK_STATES.get(str(task.get("state")), "IN_PROGRESS")
                executions.append(
                    OrchestratorCheckExecution(
                        asset_key=asset_key,
                        check_name=check["name"],
                        run_id=phlo_run_id(dag_id, dag_run_id),
                        timestamp=when,
                        status=status,
                        run=await run_for(dag_run_id),
                        passed={"SUCCEEDED": True, "FAILED": False}.get(status),
                        severity="ERROR" if blocking.get(check["name"], True) else "WARN",
                    )
                )
        if any(not isinstance(check.get("task"), str) for check in checks):
            executions.extend(
                await self._in_band_check_executions(asset_key, dag_id, limit, run_for, blocking)
            )
        return sorted(executions, key=lambda item: item.timestamp, reverse=True)[:limit]

    async def _task_runs(self, dag_id: str, task_id: str, limit: int) -> list[dict[str, Any]]:
        payload = await self._get(
            f"/dags/{quote(dag_id, safe='')}/dagRuns/~/taskInstances",
            task_id=task_id,
            order_by="-start_date",
            limit=limit,
        )
        return _items(payload, "task_instances") if payload is not None else []

    async def _in_band_check_executions(
        self,
        asset_key: AssetKey,
        dag_id: str,
        limit: int,
        run_for: Any,
        blocking: Mapping[str, bool],
    ) -> list[OrchestratorCheckExecution]:
        """In-band check results the materialize task kept as an XCom (see execution)."""
        key = naming.check_results_xcom_key(key_string(asset_key))
        tasks = [
            task
            for task in await self._task_runs(dag_id, naming.MATERIALIZE_TASK, limit)
            if isinstance(task.get("dag_run_id"), str)
            and str(task.get("state")) in {"success", "failed"}
        ]
        entries = await asyncio.gather(
            *(
                self._get(
                    f"/dags/{quote(dag_id, safe='')}/dagRuns/"
                    f"{quote(task['dag_run_id'], safe='')}/taskInstances/"
                    f"{naming.MATERIALIZE_TASK}/xcomEntries/{quote(key, safe='')}",
                    deserialize="true",
                    map_index=task.get("map_index", -1),
                )
                for task in tasks
            )
        )
        executions = []
        for task, entry in zip(tasks, entries, strict=True):
            when = _time(task.get("end_date") or task.get("start_date"))
            value = entry.get("value") if isinstance(entry, dict) else None
            if when is None or not isinstance(value, list):
                continue
            for result in value:
                if not isinstance(result, dict) or not isinstance(result.get("check"), str):
                    continue
                passed = result.get("passed")
                executions.append(
                    OrchestratorCheckExecution(
                        asset_key=asset_key,
                        check_name=result["check"],
                        run_id=phlo_run_id(dag_id, task["dag_run_id"]),
                        timestamp=when,
                        status="SUCCEEDED" if passed is True else "FAILED",
                        run=await run_for(task["dag_run_id"]),
                        passed=passed if isinstance(passed, bool) else None,
                        severity=_check_severity(result, blocking.get(result["check"], True)),
                    )
                )
        return executions

    async def list_partitions(self, asset_key: AssetKey) -> list[str]:
        for item in await self._airflow_assets():
            if _asset(item).key == asset_key:
                spec = _descriptor(item).get("partitions")
                if not isinstance(spec, dict):
                    return []
                if spec.get("kind") != "daily":
                    raise OrchestratorActionRefused(
                        f"Partitions of kind {spec.get('kind')!r} are not listed on Airflow."
                    )
                return daily_partition_keys(spec)
        return []

    # --- actions -----------------------------------------------------------

    async def launch(
        self,
        job_id: str,
        *,
        assets: Sequence[AssetKey] = (),
        partition: str | None = None,
        tags: Mapping[str, str] | None = None,
    ) -> OrchestratorRun:
        dag = await self._get(f"/dags/{quote(job_id, safe='')}")
        if dag is None:
            raise OrchestratorActionRefused(f"Airflow has no DAG {job_id!r}.")
        if dag.get("is_paused"):
            raise OrchestratorActionRefused(
                f"{job_id} is paused in Airflow, so a run would wait until it is resumed. "
                "Start its schedule first."
            )
        runs_together = (await self._dag_asset_keys()).get(job_id, ())
        if assets and set(assets) != set(runs_together):
            raise OrchestratorActionRefused(
                f"{job_id} runs {', '.join(key_string(key) for key in runs_together)} together, "
                "and Airflow cannot run part of it. Select all of them."
            )
        conf: dict[str, Any] = {"tags": {"phlo/trigger": "observatory", **dict(tags or {})}}
        if partition:
            conf["partition"] = partition
        row = await self._client.request(
            "POST",
            f"/dags/{quote(job_id, safe='')}/dagRuns",
            json={"logical_date": None, "conf": conf, "note": "Started from the Observatory"},
        )
        if not isinstance(row, dict):
            raise OrchestratorInvalid("Airflow returned an invalid run.")
        return _run(row, _default_ref())

    async def start_queued_launch(self, logical_run_id: str) -> None:
        from phlo_airflow import wap_schedules

        dag_id = wap_schedules.REQUESTS_DAG_ID
        run_id = wap_schedules.request_dag_run_id(logical_run_id)
        path = f"/dags/{quote(dag_id, safe='')}/dagRuns"
        existing = await self._get(f"{path}/{quote(run_id, safe='')}")
        if existing is not None:
            if str(existing.get("state") or "").lower() == "failed":
                raise OrchestratorActionRefused(
                    f"This request already ran in Airflow ({dag_id} run {run_id}) and failed, "
                    "so nothing will launch it again. Ask again as a new request."
                )
            return  # Started already: a retried request starts it once.
        dag = await self._get(f"/dags/{quote(dag_id, safe='')}")
        if dag is None:
            raise OrchestratorActionRefused(
                f"Airflow has no {dag_id} DAG yet; it appears once wap.enabled is set and "
                "the DAG files are parsed again."
            )
        if dag.get("is_paused"):
            raise OrchestratorActionRefused(
                f"{dag_id} is paused in Airflow, so queued Write-Audit-Publish runs would not "
                "start. Resume it first."
            )
        try:
            await self._client.request(
                "POST",
                path,
                json={
                    "dag_run_id": run_id,
                    "logical_date": None,
                    "conf": {"logical_run_id": logical_run_id},
                    "note": "Started from the Observatory",
                },
            )
        except OrchestratorActionRefused:
            # Started meanwhile (the sweep, a retried request): one run per
            # request, and it needs the queue record, so this is no refusal.
            if await self._get(f"{path}/{quote(run_id, safe='')}") is None:
                raise

    async def retry(self, run_id: str, *, tags: Mapping[str, str] | None = None) -> OrchestratorRun:
        run = await self.get_run(run_id)
        if run is None:
            raise OrchestratorActionRefused("Airflow has no such run.")
        if run.tags.get("phlo/wap_branch") or run.tags.get("phlo/airflow_batch"):
            raise OrchestratorActionRefused(
                "A Write-Audit-Publish run is retried with a new phlo materialize, "
                "which stages a fresh branch."
            )
        if run.status != "FAILURE":
            raise OrchestratorActionRefused("Only failed runs can be retried.")
        dag_id, dag_run_id = split_run_id(run_id)
        await self._client.request(
            "POST",
            f"/dags/{quote(dag_id, safe='')}/dagRuns/{quote(dag_run_id, safe='')}/clear",
            json={"dry_run": False, "only_failed": True},
        )
        refreshed = await self.get_run(run_id)
        if refreshed is None:
            raise OrchestratorInvalid("Airflow lost the retried run.")
        return refreshed

    async def cancel(self, run_id: str, *, reason: str | None = None) -> OrchestratorRun:
        dag_id, dag_run_id = split_run_id(run_id)
        note = CANCEL_NOTE_PREFIX + (f": {reason}" if reason else "")
        path = f"/dags/{quote(dag_id, safe='')}/dagRuns/{quote(dag_run_id, safe='')}"
        row = await self._client.request("PATCH", path, json={"state": "failed"})
        if row is None:
            raise OrchestratorActionRefused("Airflow has no such run.")
        row = await self._client.request("PATCH", path, json={"note": note[:1000]}) or row
        return _run(row, _default_ref())


def _mapping(value: Any) -> dict[str, Any]:
    return value if isinstance(value, dict) else {}


def _descriptor(item: Mapping[str, Any]) -> dict[str, Any]:
    extra = item.get("extra")
    value = extra.get(descriptor.EXTRA_KEY) if isinstance(extra, dict) else None
    return value if isinstance(value, dict) else {}


def _asset(item: Mapping[str, Any]) -> OrchestratorAsset:
    declared = _descriptor(item)
    name = declared.get("key") or item.get("name")
    if not isinstance(name, str) or not name:
        raise OrchestratorInvalid("Airflow returned an asset without a name.")
    producing = [
        task.get("dag_id")
        for task in item.get("producing_tasks") or []
        if isinstance(task, dict) and isinstance(task.get("dag_id"), str)
    ]
    dag_id = declared.get("dag_id")
    job_ids = tuple(dict.fromkeys([*([dag_id] if isinstance(dag_id, str) else []), *producing]))
    partitions = declared.get("partitions")
    tags = _mapping(declared.get("tags"))
    metadata = _mapping(declared.get("metadata"))
    fail = declared.get("freshness_fail_seconds")
    return OrchestratorAsset(
        key=asset_key(name),
        description=declared.get("description"),
        group=declared.get("group"),
        kinds=tuple(str(kind) for kind in declared.get("kinds") or []),
        deps=tuple(asset_key(str(dep)) for dep in declared.get("deps") or []),
        tags={str(k): str(v) for k, v in tags.items()},
        metadata=metadata,
        job_ids=job_ids,
        checks=tuple(
            OrchestratorCheck(
                name=str(check["name"]),
                description=check.get("description"),
                blocking=bool(check.get("blocking", True)),
            )
            for check in declared.get("checks") or []
            if isinstance(check, dict) and isinstance(check.get("name"), str)
        ),
        partition_kind=partitions.get("kind") if isinstance(partitions, dict) else None,
        freshness_fail_seconds=fail if isinstance(fail, int) and fail > 0 else None,
    )


def _schedule(dag: Mapping[str, Any]) -> OrchestratorSchedule:
    dag_id = dag.get("dag_id")
    if not isinstance(dag_id, str):
        raise OrchestratorInvalid("Airflow returned a DAG without an id.")
    summary = dag.get("timetable_summary")
    return OrchestratorSchedule(
        schedule_id=dag_id,
        job_id=dag_id,
        running=not bool(dag.get("is_paused")),
        cron=summary if isinstance(summary, str) else None,
    )


def _check_severity(result: Mapping[str, Any], blocking: bool) -> str:
    """The check's declared severity, as Dagster reports it; a warn result stays WARN."""
    if str(result.get("severity") or "").lower() in {"warn", "warning"}:
        return "WARN"
    return "ERROR" if blocking else "WARN"


_CHECK_STATES: dict[str, CheckStatus] = {
    "success": "SUCCEEDED",
    "failed": "FAILED",
    "upstream_failed": "SKIPPED",
    "skipped": "SKIPPED",
}


def _run(row: Mapping[str, Any], default_ref: str | None) -> OrchestratorRun:
    dag_id, dag_run_id = row.get("dag_id"), row.get("dag_run_id")
    if not isinstance(dag_id, str) or not isinstance(dag_run_id, str):
        raise OrchestratorInvalid("Airflow returned a run without an id.")
    state = str(row.get("state") or "queued")
    status = _STATES_FROM_AIRFLOW.get(state)
    if status is None:
        raise OrchestratorInvalid(f"Airflow returned an unknown run state {state!r}.")
    note = row.get("note")
    if status == "FAILURE" and isinstance(note, str) and note.startswith(CANCEL_NOTE_PREFIX):
        status = "CANCELED"
    conf = _mapping(row.get("conf"))
    declared = _mapping(conf.get("tags"))
    tags = {str(k): str(v) for k, v in declared.items() if v is not None}
    if not any(tags.get(key) for key in ("phlo/wap_branch", "phlo/ref")) and default_ref:
        tags["phlo/ref"] = default_ref
    tags.setdefault("phlo/orchestrator", "airflow")
    tags["airflow/dag_id"] = dag_id
    tags["airflow/run_type"] = str(row.get("run_type") or "")
    if isinstance(conf.get("partition"), str):
        tags.setdefault("phlo/partition", conf["partition"])
    created = _time(row.get("queued_at") or row.get("run_after") or row.get("start_date"))
    if created is None:
        raise OrchestratorInvalid("Airflow returned a run without a time.")
    return OrchestratorRun(
        run_id=phlo_run_id(dag_id, dag_run_id),
        job_id=dag_id,
        status=status,
        created_at=created,
        location=LOCATION,
        started_at=_time(row.get("start_date")),
        ended_at=_time(row.get("end_date")),
        tags=tags,
    )


def _materialization(
    event: Mapping[str, Any], runs: Mapping[tuple[str, str], OrchestratorRun]
) -> OrchestratorMaterialization | None:
    name = event.get("name")
    dag_id, dag_run_id = event.get("source_dag_id"), event.get("source_run_id")
    when = _time(event.get("timestamp"))
    if not isinstance(name, str) or when is None:
        return None
    written = descriptor.written(event.get("extra"))
    accepted = descriptor.accepted_run_id(written)
    if accepted is not None:
        partition = written.get("partition")
        return OrchestratorMaterialization(
            asset_key=asset_key(name),
            run_id=accepted,
            timestamp=when,
            partition=partition if isinstance(partition, str) else None,
        )
    if not isinstance(dag_id, str) or not isinstance(dag_run_id, str):
        return None  # Not written by a phlo run (an API-created event).
    metadata = _mapping(written.get("metadata"))
    partition = written.get("partition") or event.get("partition_key")
    return OrchestratorMaterialization(
        asset_key=asset_key(name),
        run_id=phlo_run_id(dag_id, dag_run_id),
        timestamp=when,
        run=runs.get((dag_id, dag_run_id)),
        partition=partition if isinstance(partition, str) else None,
        metadata=metadata,
    )


def _task_events(task: Mapping[str, Any]) -> list[OrchestratorRunEvent]:
    task_id = task.get("task_id")
    if not isinstance(task_id, str):
        return []
    events = []
    started, ended = _time(task.get("start_date")), _time(task.get("end_date"))
    if started:
        events.append(
            OrchestratorRunEvent(
                event_type="STEP_START",
                message=f"Started {task_id}.",
                timestamp=started,
                step_key=task_id,
                level="INFO",
            )
        )
    state = str(task.get("state") or "")
    if ended:
        if state == "success":
            kind, message, level = "STEP_SUCCESS", f"{task_id} succeeded.", "INFO"
        elif state in {"failed", "upstream_failed"}:
            kind, level = "STEP_FAILURE", "ERROR"
            message = f"{task_id} failed" + (
                f" after {task.get('try_number')} tries." if task.get("try_number") else "."
            )
        elif state == "skipped":
            kind, message, level = "STEP_SKIPPED", f"{task_id} was skipped.", "INFO"
        else:
            kind, message, level = "STEP_OUTPUT", f"{task_id} ended as {state}.", "INFO"
        events.append(
            OrchestratorRunEvent(
                event_type=kind,
                message=message,
                timestamp=ended,
                step_key=task_id,
                level=level,
                error=message if kind == "STEP_FAILURE" else None,
            )
        )
    elif state == "up_for_retry" and started:
        events.append(
            OrchestratorRunEvent(
                event_type="STEP_UP_FOR_RETRY",
                message=f"{task_id} will be retried.",
                timestamp=started,
                step_key=task_id,
                level="WARNING",
            )
        )
    return events


# Fields every Airflow task log line repeats: the run and task are already on screen.
_LOG_CONTEXT_FIELDS = frozenset(
    {
        "timestamp",
        "level",
        "event",
        "ti_id",
        "run_id",
        "task_id",
        "map_index",
        "try_number",
        "dag_id",
        "logger",
        "service",
        "environment",
        "sources",
    }
)
_LOG_BLOCK_FIELDS = ("error_detail", "exception", "exc_info", "traceback")


def _log_line(entry: Mapping[str, Any]) -> str:
    parts = [
        str(entry.get(key))
        for key in ("timestamp", "level", "event")
        if entry.get(key) not in (None, "")
    ]
    parts.extend(
        f"{key}={value}"
        for key, value in entry.items()
        if key not in _LOG_CONTEXT_FIELDS
        and key not in _LOG_BLOCK_FIELDS
        and value not in (None, "")
    )
    blocks = [str(entry[key]).rstrip() for key in _LOG_BLOCK_FIELDS if entry.get(key)]
    return "\n".join([" ".join(parts), *blocks])


def _log_text(payload: Any) -> str | None:
    if payload is None:
        return None
    content = payload.get("content") if isinstance(payload, dict) else payload
    if isinstance(content, str):
        return content
    if not isinstance(content, list):
        return None
    lines = []
    for entry in content:
        if isinstance(entry, dict):
            lines.append(_log_line(entry))
        elif isinstance(entry, str):
            lines.append(entry)
    return "\n".join(lines)
