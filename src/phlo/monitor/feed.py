"""The feed behind ``phlo monitor``'s screen.

The screen is a separate program (the ``phlo-monitor`` binary) that only
draws. This module reads the lakehouse for it and writes one JSON message a
line on stdout: ``hello`` once, then ``services``, ``runs`` and ``lakehouse``
on their own clocks, and an ``event`` for each change worth a line. The
screen sends requests, one JSON line each, on stdin: ``tree``, ``why`` and
``output`` return text; ``plan`` says what an action would do and returns a
token; ``do`` carries out the planned action for that token, so nothing
changes without the person seeing it first and pressing ``y``.
"""

from __future__ import annotations

import json
import secrets
import subprocess
import sys
import threading
import time
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import IO, Any

from phlo.monitor.lakehouse import ApiError, LakehouseApi
from phlo.monitor.runs import RunsSnapshot, RunsSource
from phlo.monitor.services import ServiceMonitor, ServiceRow, ServiceSnapshot, uptime
from phlo.monitor.text import span
from phlo.orchestrators.job_names import SELECTED_TABLES
from phlo.runs.journal import short_run_id

SERVICES_SECONDS = 1.0
RUNS_SECONDS = 2.0
LAKEHOUSE_SECONDS = 5.0

_ACTIONS = ("restart", "materialize", "launch", "schedule", "cancel", "retry")


@dataclass
class MonitorSources:
    """What the feed reads; each part may be missing, with the reason it is."""

    project: str
    services: ServiceMonitor | None
    runs: RunsSource
    api: LakehouseApi | None
    env: str | None = None
    api_note: str = ""
    services_note: str = ""
    restart: Callable[[str], subprocess.CompletedProcess[str]] | None = None
    service_output: Callable[[str], list[str]] | None = None


@dataclass
class _Plan:
    """An action the person was shown and may confirm."""

    run: Callable[[], str]


@dataclass
class _Lakehouse:
    assets: list[dict[str, Any]] = field(default_factory=list)
    jobs: list[dict[str, Any]] = field(default_factory=list)
    schedules: list[dict[str, Any]] = field(default_factory=list)
    runs: list[dict[str, Any]] = field(default_factory=list)
    error: str = ""


#: How the orchestrator's run statuses read on screen.
_RUN_STATUS_WORDS = {
    "QUEUED": "queued",
    "NOT_STARTED": "not started",
    "STARTING": "starting",
    "STARTED": "running",
    "SUCCESS": "succeeded",
    "FAILURE": "failed",
    "CANCELING": "cancelling",
    "CANCELED": "cancelled",
}


def job_label(job_id: str) -> str:
    """What to call a pipeline that phlo-api gives no name."""
    if job_id == "__ASSET_JOB" or job_id.startswith("__ASSET_JOB_"):
        return SELECTED_TABLES
    return job_id


def _asset_id(asset: Mapping[str, Any]) -> str:
    return str(asset.get("id") or "/".join(asset.get("key") or []))


def _iso(moment: datetime | None) -> str:
    return moment.astimezone(UTC).isoformat().replace("+00:00", "Z") if moment else ""


class Feed:
    """Reads the sources and answers the screen."""

    def __init__(self, sources: MonitorSources, out: IO[str]) -> None:
        self.sources = sources
        self._out = out
        self._write_lock = threading.Lock()
        self._plans: dict[str, _Plan] = {}
        self._lakehouse = _Lakehouse()
        self._lakehouse_read = False
        self._seen_runs: dict[str, str] = {}
        self._seen_unusual: set[tuple[str, str, str]] = set()
        self._seen_assets: dict[str, str] = {}
        self._first_runs = True
        self._reasons: dict[str, str] = {}
        self._stop = threading.Event()

    # -- writing ---------------------------------------------------------------------

    def send(self, kind: str, data: Mapping[str, Any]) -> None:
        """Write one message."""
        line = json.dumps({"type": kind, "data": data}, default=str)
        with self._write_lock:
            self._out.write(line + "\n")
            self._out.flush()

    def event(
        self, text: str, severity: str = "info", who: str = "", at: datetime | None = None
    ) -> None:
        """Write a line for the screen's events."""
        self.send(
            "event",
            {"at": _iso(at or datetime.now(UTC)), "severity": severity, "who": who, "text": text},
        )

    def hello(self) -> None:
        """What the screen shows before the first readings."""
        self.send(
            "hello",
            {
                "project": self.sources.project,
                "env": self.sources.env or "",
                "api_note": self.sources.api_note,
                "services_note": self.sources.services_note,
                "services_seconds": SERVICES_SECONDS,
            },
        )

    # -- services --------------------------------------------------------------------

    def services(self) -> None:
        """Sample the services once and send them, with what changed."""
        monitor = self.sources.services
        if monitor is None:
            return
        try:
            snapshot = monitor.sample()
        except Exception as exc:  # noqa: BLE001  # reason: shown on screen, the next sample retries
            snapshot = ServiceSnapshot(
                at=datetime.now(UTC), rows=[], changes=[], available=False, note=str(exc)
            )
        capacity = monitor.capacity
        self.send(
            "services",
            {
                "available": snapshot.available,
                "note": snapshot.note,
                "cpus": capacity.cpus if capacity else 0,
                "memory": capacity.memory_bytes if capacity else 0,
                "not_counted": list(snapshot.not_counted),
                "rows": [_service(row, snapshot.at) for row in snapshot.rows],
            },
        )
        for change in snapshot.changes:
            self.event(change.message, change.severity, at=change.at)

    # -- runs ------------------------------------------------------------------------

    def runs(self) -> None:
        """Read the run journal and send the last day's runs, with what changed."""
        try:
            snapshot = self.sources.runs.sample()
        except Exception as exc:  # noqa: BLE001  # reason: shown on screen, the next read retries
            snapshot = RunsSnapshot(runs=[], available=False, note=f"Could not read runs: {exc}")
        self._run_events(snapshot)
        rows = []
        # The orchestrator knows a cancel is under way before the journal does.
        cancelling = {
            str(row.get("run_id"))
            for row in self._lakehouse.runs
            if row.get("status") == "CANCELING"
        }
        for run in snapshot.runs:
            now = snapshot.now.get(run.run_id)
            doing = now.doing if now else ""
            if run.status == "running" and run.run_id in cancelling:
                doing = "cancelling"
            rows.append(
                {
                    "run_id": run.run_id,
                    "assets": run.assets,
                    "status": run.status,
                    "started_at": run.started_at,
                    "ended_at": run.ended_at if run.status != "running" else "",
                    "partition": run.partition or "",
                    "doing": doing,
                    "elapsed_ms": now.elapsed_ms if now else None,
                    "usual": now.usual if now and now.usual else "",
                    "slow": bool(now and now.slow),
                    "reason": self._reason(run.run_id) if run.status == "failed" else "",
                }
            )
        self.send("runs", {"available": snapshot.available, "note": snapshot.note, "runs": rows})

    def _reason(self, run_id: str) -> str:
        """Why a failed run failed, in one line; a failed run never changes, so once."""
        if run_id not in self._reasons:
            try:
                self._reasons[run_id] = self.sources.runs.reason(run_id)
            except Exception:  # noqa: BLE001  # reason: the run shows without its reason
                # Not kept, so the next read tries again.
                return ""
        return self._reasons[run_id]

    def _run_events(self, snapshot: RunsSnapshot) -> None:
        for run in snapshot.runs:
            before = self._seen_runs.get(run.run_id)
            if not self._first_runs and before != run.status:
                what = ", ".join(run.assets[:2]) or short_run_id(run.run_id)
                who = f"run {short_run_id(run.run_id)}"
                if run.status == "running" and before is None:
                    self.event(f"started: {what}", "info", who)
                elif run.status == "failed":
                    self.event(f"failed: {what}", "error", who)
                elif run.status == "ok":
                    self.event(f"finished: {what}", "ok", who)
                elif run.status == "cancelled":
                    self.event(f"cancelled: {what}", "warning", who)
                elif run.status == "interrupted":
                    self.event(f"interrupted: {what}", "warning", who)
            self._seen_runs[run.run_id] = run.status
        for item in snapshot.unusual:
            if item.key not in self._seen_unusual:
                self._seen_unusual.add(item.key)
                if not self._first_runs or item.kind != "failed":
                    self.event(item.text, "warning", item.subject)
        self._first_runs = False

    # -- assets and pipelines ----------------------------------------------------------

    def lakehouse(self) -> None:
        """Read assets, pipelines, schedules and the orchestrator's runs from phlo-api."""
        api = self.sources.api
        if api is None:
            return
        try:
            state = _Lakehouse(
                assets=api.assets(), jobs=api.jobs(), schedules=api.schedules(), runs=api.runs()
            )
        except ApiError as exc:
            state = _Lakehouse(error=str(exc))
        self._lakehouse_events(state)
        self._lakehouse = state
        self._lakehouse_read = True
        self.send("lakehouse", _lakehouse_message(state))

    def _lakehouse_events(self, state: _Lakehouse) -> None:
        before = self._lakehouse
        if state.error and state.error != before.error:
            self.event(state.error, "warning", "phlo-api")
        elif not state.error and before.error and self._lakehouse_read:
            self.event("is answering again", "ok", "phlo-api")
        if state.error:
            return
        for asset in state.assets:
            key = _asset_id(asset)
            fresh = str(asset.get("freshness_status") or "unknown")
            was = self._seen_assets.get(key)
            if self._lakehouse_read and was not in (None, fresh):
                if fresh == "stale":
                    self.event("went stale", "warning", key)
                elif fresh == "fresh":
                    self.event("is fresh again", "ok", key)
            self._seen_assets[key] = fresh

    # -- requests --------------------------------------------------------------------

    def answer(self, request: Mapping[str, Any]) -> dict[str, Any]:
        """The reply to one request from the screen."""
        reply: dict[str, Any] = {"id": request.get("id", 0)}
        op = request.get("op")
        target = str(request.get("target") or "")
        try:
            if op == "tree":
                reply["lines"] = self.sources.runs.tree_lines(
                    target, verbose=bool(request.get("verbose"))
                )
            elif op == "why":
                reply["lines"] = self.sources.runs.why_lines(target)
            elif op == "output":
                if self.sources.service_output is None:
                    raise _Refused(self.sources.services_note or "No container runtime.")
                lines = self.sources.service_output(target)
                reply["lines"] = lines
                reply["title"] = f"{target} · last {len(lines)} lines"
            elif op == "plan" and request.get("action") in _ACTIONS:
                reply.update(self._plan(str(request["action"]), target))
            elif op == "do":
                plan = self._plans.pop(str(request.get("token") or ""), None)
                if plan is None:
                    raise _Refused("That question has expired. Ask again.")
                try:
                    reply["toast"] = plan.run()
                except _AskAgain as again:
                    reply.update(again.reply)
                    reply["note"] = again.note
            else:
                raise _Refused(f"Unknown request {op!r}.")
        except _Refused as exc:
            reply["error"] = str(exc)
        except ApiError as exc:
            reply["error"] = str(exc)
        except Exception as exc:  # noqa: BLE001  # reason: one failed request must not end the feed
            reply["error"] = f"{type(exc).__name__}: {exc}"
        return reply

    def _confirm(
        self,
        title: str,
        lines: Iterable[str],
        yes: str,
        run: Callable[[], str],
        *,
        danger: bool = False,
    ) -> dict[str, Any]:
        token = secrets.token_hex(8)
        self._plans[token] = _Plan(run=run)
        return {
            "confirm": {
                "title": title,
                "lines": list(lines),
                "yes": yes,
                "token": token,
                "danger": danger,
            }
        }

    def _api(self) -> LakehouseApi:
        if self.sources.api is None:
            raise _Refused(self.sources.api_note or "phlo-api is not available.")
        return self.sources.api

    def _plan(self, action: str, target: str) -> dict[str, Any]:
        return {
            "restart": self._plan_restart,
            "materialize": self._plan_materialize,
            "launch": self._plan_launch,
            "schedule": self._plan_schedule,
            "cancel": lambda t: self._plan_run_action(t, "cancel"),
            "retry": lambda t: self._plan_run_action(t, "retry"),
        }[action](target)

    def _plan_restart(self, service: str) -> dict[str, Any]:
        restart = self.sources.restart
        if restart is None:
            raise _Refused(self.sources.services_note or "No container runtime.")

        def run() -> str:
            self.event("restarting…", "info", service)
            result = restart(service)
            if result.returncode != 0:
                tail = (result.stderr or result.stdout or "").strip().splitlines()[-1:] or [""]
                self.event(f"restart failed: {tail[0]}", "error", service)
                raise _Refused(f"restart of {service} failed: {tail[0]}")
            self.event("restarted", "ok", service)
            return f"{service} restarted"

        return self._confirm(
            f"Restart {service}",
            [
                f"Runs `phlo services restart --service {service}`.",
                "The service stops and starts again; work it is doing now is lost.",
            ],
            "restart",
            run,
            danger=True,
        )

    def _plan_materialize(
        self, asset_id: str, plan: dict[str, Any] | None = None
    ) -> dict[str, Any]:
        api = self._api()
        if plan is None:
            plan = api.materialize_plan(asset_id)
        lines = [
            f"pipeline    {self._job_name(str(plan.get('job_name') or '-'))}",
            "assets      " + (", ".join(plan.get("selected_assets") or []) or asset_id),
        ]
        if plan.get("partition_keys"):
            keys = list(plan["partition_keys"])
            more = f" and {len(keys) - 5} more" if len(keys) > 5 else ""
            lines.append("partitions  " + ", ".join(keys[:5]) + more)
        if plan.get("nessie_ref"):
            lines.append(f"writes to   {plan['nessie_ref']}")
        if plan.get("estimated_rows") is not None:
            lines.append(f"about       {plan['estimated_rows']:,} rows")
        if plan.get("estimated_duration_seconds") is not None:
            lines.append(f"takes about {span(plan['estimated_duration_seconds'])}")

        def run() -> str:
            try:
                response = api.materialize(asset_id, plan)
            except ApiError as exc:
                if exc.status != 409:
                    raise
                # phlo-api refuses with 409 both when the plan went out of date
                # and when the same work is already in hand. Only a plan whose
                # hash moved on is shown again; any other refusal is its own.
                now = api.materialize_plan(asset_id)
                if now.get("plan_hash") == plan.get("plan_hash"):
                    raise
                raise _AskAgain(
                    self._plan_materialize(asset_id, now),
                    "The lakehouse changed since that plan was shown. Check it again.",
                ) from exc
            result = response.get("result") or {}
            ids = result.get("run_ids") or ([result["run_id"]] if result.get("run_id") else [])
            started = ", ".join(short_run_id(str(run_id)) for run_id in ids)
            self.event(
                f"materialize started{': run ' + started if started else ''}", "ok", asset_id
            )
            self._refresh_lakehouse()
            return f"materializing {asset_id}" + (f" · run {started}" if started else "")

        return self._confirm(f"Materialize {asset_id}", lines, "materialize", run)

    def _job_name(self, job_id: str) -> str:
        """The name phlo-api gives a pipeline, which its id only stands in for."""
        jobs = self._lakehouse.jobs
        named = next((job.get("name") for job in jobs if str(job.get("id")) == job_id), None)
        return str(named or job_label(job_id))

    def _job(self, job_id: str) -> dict[str, Any]:
        job = next((j for j in self._lakehouse.jobs if str(j.get("id")) == job_id), None)
        if job is None:
            raise _Refused(f"No pipeline {job_id}.")
        return job

    def _plan_launch(self, job_id: str) -> dict[str, Any]:
        api = self._api()
        job = self._job(job_id)
        api.launch_plan(job_id)
        assets = ["/".join(key) for key in job.get("selected_assets") or []]
        more = f" and {len(assets) - 8} more" if len(assets) > 8 else ""
        # A pipeline of partitioned assets runs one partition at a time: the
        # latest, as materializing one of its assets would.
        partition = self._latest_partition(api, assets)
        lines = ["Starts a run of every asset in the pipeline:", ", ".join(assets[:8]) + more]
        if partition:
            lines.append(f"partition {partition} (the latest)")

        def run() -> str:
            response = api.launch(job_id, partition)
            run_id = (response.get("result") or {}).get("run_id")
            short = short_run_id(str(run_id)) if run_id else ""
            self.event(f"launched{': run ' + short if short else ''}", "ok", self._job_name(job_id))
            self._refresh_lakehouse()
            return f"launched {self._job_name(job_id)}" + (f" · run {short}" if short else "")

        return self._confirm(f"Launch {self._job_name(job_id)}", lines, "launch", run)

    @staticmethod
    def _latest_partition(api: LakehouseApi, assets: list[str]) -> str | None:
        if not assets:
            return None
        keys = api.materialize_plan(assets[0]).get("partition_keys") or []
        return str(keys[-1]) if keys else None

    def _plan_schedule(self, job_id: str) -> dict[str, Any]:
        api = self._api()
        schedules = [s for s in self._lakehouse.schedules if str(s.get("job_id")) == job_id]
        if not schedules:
            return {"toast": f"{self._job_name(job_id)} has no schedule."}
        schedule = schedules[0]
        schedule_id = str(schedule.get("id"))
        running = schedule.get("status") == "RUNNING"

        def run() -> str:
            api.set_schedule(schedule_id, running=not running)
            word = "paused" if running else "resumed"
            self.event(f"schedule {word}", "ok", self._job_name(job_id))
            self._refresh_lakehouse()
            return f"{self._job_name(job_id)} {word}"

        return self._confirm(
            f"{'Pause' if running else 'Resume'} {self._job_name(job_id)}",
            [
                "It starts no runs until it is resumed."
                if running
                else "It starts runs on its schedule again."
            ],
            "pause" if running else "resume",
            run,
            danger=running,
        )

    def _plan_run_action(self, run_id: str, action: str) -> dict[str, Any]:
        api = self._api()
        if not self._lakehouse_read:
            raise _Refused("Still reading the orchestrator's runs. Try again in a moment.")
        found = next((r for r in self._lakehouse.runs if r.get("run_id") == run_id), None)
        if found is None:
            raise _Refused(
                f"The orchestrator has no run {short_run_id(run_id)} in its recent runs."
            )
        status = str(found.get("status"))
        # The dry run proves the orchestrator accepts the action; its own
        # message ("validated, nothing sent") is for API clients, not people.
        api.run_action_plan(run_id, action, status)
        body = {
            "cancel": "Stops the run. Steps that have not finished are abandoned.",
            "retry": "Runs the run's failed steps again, as a new run.",
        }[action]

        def run() -> str:
            api.run_action(run_id, action, status)
            self.event(f"{action} accepted", "ok", f"run {short_run_id(run_id)}")
            self._refresh_lakehouse()
            return f"{action} of run {short_run_id(run_id)} accepted"

        return self._confirm(
            f"{action.title()} run {short_run_id(run_id)} ({_RUN_STATUS_WORDS.get(status, status.lower())})",
            [body],
            action,
            run,
            danger=action == "cancel",
        )

    def _refresh_lakehouse(self) -> None:
        threading.Thread(target=self.lakehouse, daemon=True).start()

    # -- running ---------------------------------------------------------------------

    def _every(self, seconds: float, read: Callable[[], None]) -> None:
        # A steady clock: a read that takes a while shortens the wait after it.
        while not self._stop.is_set():
            started = time.monotonic()
            read()
            self._stop.wait(max(0.0, seconds - (time.monotonic() - started)))

    def serve(self, requests: IO[str]) -> None:
        """Send readings until the screen closes the feed's stdin."""
        self.hello()
        loops = [(RUNS_SECONDS, self.runs)]
        if self.sources.services is not None:
            loops.append((SERVICES_SECONDS, self.services))
        if self.sources.api is not None:
            loops.append((LAKEHOUSE_SECONDS, self.lakehouse))
        for seconds, read in loops:
            threading.Thread(target=self._every, args=(seconds, read), daemon=True).start()
        for line in requests:
            try:
                request = json.loads(line)
            except ValueError:
                continue
            if isinstance(request, dict):
                threading.Thread(target=self._reply, args=(request,), daemon=True).start()
        self._stop.set()

    def _reply(self, request: Mapping[str, Any]) -> None:
        self.send("reply", self.answer(request))


class _Refused(Exception):
    """A request the feed cannot carry out, with the reason for the person."""


class _AskAgain(Exception):
    """A confirmed plan went out of date before it ran: the fresh plan, to confirm again."""

    def __init__(self, reply: dict[str, Any], note: str) -> None:
        super().__init__(note)
        self.reply = reply
        self.note = note


def _service(row: ServiceRow, now: datetime) -> dict[str, Any]:
    up = uptime(row, now)
    return {
        "service": row.service,
        "container": row.container,
        "state": row.state,
        "status": row.status,
        "health": row.health or "",
        "restarts": row.restarts,
        "exit_code": row.exit_code,
        "oom": row.out_of_memory,
        "uptime": up,
        "ports": list(row.ports),
        "cpu": row.cpu or 0.0,
        "memory": row.memory or 0,
        "memory_limit": row.memory_limit or 0,
        "net_in": row.net_in_rate or 0.0,
        "net_out": row.net_out_rate or 0.0,
        "disk_read": row.disk_read_rate or 0.0,
        "disk_write": row.disk_write_rate or 0.0,
        "has_usage": row.cpu is not None,
    }


def _written(asset: Mapping[str, Any]) -> tuple[str, str]:
    """When the asset's data last changed, and what says so."""
    if asset.get("last_materialization_at"):
        by = f"run {short_run_id(str(asset['last_run_id']))}" if asset.get("last_run_id") else ""
        return str(asset["last_materialization_at"]), by
    if asset.get("freshness_observed_at"):
        return str(asset["freshness_observed_at"]), "table commit"
    return "", ""


def _asset(asset: Mapping[str, Any], readers: Mapping[str, list[str]]) -> dict[str, Any]:
    key = _asset_id(asset)
    written_at, written_by = _written(asset)
    facts: list[dict[str, str]] = []
    if asset.get("freshness_sla_seconds"):
        facts.append(
            {"label": "expected every", "value": span(float(asset["freshness_sla_seconds"]))}
        )
    for label, name in (
        ("owner", "owner"),
        ("table", "relation"),
        ("source", "source_name"),
        ("contract", "schema_contract"),
    ):
        if asset.get(name):
            facts.append({"label": label, "value": str(asset[name])})
    deps = ["/".join(dep) for dep in asset.get("dependencies") or []]
    if deps:
        facts.append({"label": "reads", "value": ", ".join(deps)})
    if readers.get(key):
        facts.append({"label": "read by", "value": ", ".join(readers[key])})
    reason = asset.get("freshness_reason")
    return {
        "id": key,
        "group": str(asset.get("group_name") or ""),
        "layer": str(asset.get("layer") or ""),
        "kind": str(asset.get("compute_kind") or ""),
        "description": str(asset.get("description") or ""),
        "fresh": str(asset.get("freshness_status") or "unknown"),
        "fresh_reason": str(reason).replace("_", " ") if reason else "",
        "written_at": written_at,
        "written_by": written_by,
        "rows": asset.get("row_count"),
        "size": asset.get("size_bytes"),
        "facts": facts,
    }


def _lakehouse_message(state: _Lakehouse) -> dict[str, Any]:
    if state.error:
        return {"error": state.error, "assets": [], "pipelines": []}
    readers: dict[str, list[str]] = {}
    for asset in state.assets:
        for dep in asset.get("dependencies") or []:
            readers.setdefault("/".join(dep), []).append(_asset_id(asset))
    pipelines = []
    for job in state.jobs:
        job_id = str(job.get("id"))
        runs = [run for run in state.runs if run.get("job_id") == job_id]
        pipelines.append(
            {
                "id": job_id,
                "name": str(job.get("name") or job_label(job_id)),
                "description": str(job.get("description") or ""),
                "owners": [str(owner) for owner in job.get("owners") or []],
                "assets": ["/".join(key) for key in job.get("selected_assets") or []],
                "schedules": [
                    {"id": str(s.get("id")), "status": str(s.get("status"))}
                    for s in state.schedules
                    if str(s.get("job_id")) == job_id
                ],
                "runs": [
                    {
                        "run_id": str(run.get("run_id")),
                        "status": str(run.get("status")),
                        "created_at": str(run.get("created_at") or ""),
                        "seconds": run.get("duration_seconds"),
                    }
                    for run in runs
                ],
            }
        )
    return {
        "error": "",
        "assets": [_asset(asset, readers) for asset in state.assets],
        "pipelines": pipelines,
    }


def main(sources: MonitorSources) -> None:
    """Run the feed on this process's stdin and stdout."""
    Feed(sources, sys.stdout).serve(sys.stdin)


__all__ = ["Feed", "MonitorSources", "job_label", "main"]
