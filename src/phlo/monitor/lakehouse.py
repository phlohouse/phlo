"""Assets, pipelines and runs, read from phlo-api.

phlo-api reads whichever orchestrator runs the project (through its
``orchestrator_read_model`` or the built-in reader), so the monitor never
names an orchestrator. It reaches the API the way the rest of the CLI does:
on the port the stack publishes on this machine, through the sign-in gateway
when the project has one, with ``PHLO_AUTHZ_TOKEN`` when it is set.

Every action is the API's own two-step action: a dry run or estimate first,
which the monitor shows, then the confirmed request with a fresh idempotency
key. A refused or failed request comes back as :class:`ApiError` with the
API's own message; nothing is retried behind the caller's back.
"""

from __future__ import annotations

import json
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any
from urllib.parse import quote
from uuid import uuid4

import httpx

if TYPE_CHECKING:
    from pathlib import Path

_TIMEOUT = httpx.Timeout(20.0, connect=3.0)
_ACTION_TIMEOUT = httpx.Timeout(120.0, connect=3.0)
_PAGE_LIMIT = 100
_MAX_ASSETS = 2000


class ApiError(RuntimeError):
    """phlo-api could not be reached, refused the request, or answered with an error."""

    def __init__(self, message: str, *, status: int | None = None) -> None:
        super().__init__(message)
        self.status = status


@dataclass(frozen=True)
class ApiTarget:
    """Where phlo-api is and which environment to read."""

    url: str
    env: str


def _detail(response: httpx.Response) -> str:
    try:
        payload = response.json()
    except ValueError:
        return response.text.strip()[:300]
    if isinstance(payload, Mapping):
        for key in ("message", "detail", "error"):
            value = payload.get(key)
            if isinstance(value, str) and value:
                return value
            if isinstance(value, Mapping):
                if isinstance(value.get("message"), str) and value["message"]:
                    return str(value["message"])
                if isinstance(value.get("error"), str) and value["error"]:
                    # A bare code such as operation_in_progress.
                    return str(value["error"]).replace("_", " ")
        return json.dumps(payload)[:300]
    return str(payload)[:300]


def _asset_path(asset_id: str) -> str:
    return f"/api/v1/assets/{quote(asset_id.strip('/'), safe='/')}"


class LakehouseApi:
    """A small synchronous client for the phlo-api routes the monitor uses."""

    def __init__(
        self,
        target: ApiTarget,
        *,
        headers: Callable[[], Mapping[str, str]] | None = None,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        self.target = target
        self._headers = headers or dict
        self._client = httpx.Client(
            base_url=target.url.rstrip("/"), timeout=_TIMEOUT, trust_env=False, transport=transport
        )

    def close(self) -> None:
        """Close the connection pool."""
        self._client.close()

    def _request(self, method: str, path: str, **kwargs: Any) -> Any:
        params = {"env": self.target.env, **kwargs.pop("params", {})}
        try:
            response = self._client.request(
                method, path, params=params, headers=dict(self._headers()), **kwargs
            )
        except httpx.HTTPError as exc:
            raise ApiError(
                f"phlo-api did not answer at {self.target.url} ({type(exc).__name__})."
                " Start it with `phlo services start`."
            ) from exc
        if response.status_code in {401, 403}:
            raise ApiError(
                f"phlo-api refused the request ({response.status_code}): {_detail(response)}."
                " Set PHLO_AUTHZ_TOKEN to a token allowed to read this environment.",
                status=response.status_code,
            )
        if response.status_code >= 400:
            raise ApiError(
                f"phlo-api answered {response.status_code}: {_detail(response)}",
                status=response.status_code,
            )
        try:
            return response.json()
        except ValueError as exc:
            raise ApiError("phlo-api answered with something that is not JSON.") from exc

    def _get(self, path: str, **params: Any) -> Any:
        return self._request("GET", path, params=params)

    def _post(self, path: str, body: Mapping[str, Any]) -> Any:
        return self._request("POST", path, json=dict(body), timeout=_ACTION_TIMEOUT)

    # -- reads ------------------------------------------------------------------------

    def assets(self) -> list[dict[str, Any]]:
        """Every asset in the environment."""
        items: list[dict[str, Any]] = []
        cursor: str | None = None
        while len(items) < _MAX_ASSETS:
            params: dict[str, Any] = {"limit": _PAGE_LIMIT}
            if cursor:
                params["cursor"] = cursor
            page = self._get("/api/v1/assets", **params)
            items.extend(page.get("items") or [])
            cursor = page.get("next_cursor")
            if not cursor:
                break
        return items

    def jobs(self) -> list[dict[str, Any]]:
        """Every job in the environment."""
        return list(self._get("/api/v1/jobs").get("items") or [])

    def schedules(self) -> list[dict[str, Any]]:
        """Every schedule in the environment."""
        return list(self._get("/api/v1/schedules").get("items") or [])

    def runs(self, *, limit: int = _PAGE_LIMIT) -> list[dict[str, Any]]:
        """The most recent runs, newest first."""
        return list(self._get("/api/v1/runs", limit=limit).get("items") or [])

    # -- actions ----------------------------------------------------------------------

    def materialize_plan(self, asset_id: str) -> dict[str, Any]:
        """What materializing the asset's latest data would run, with the plan's hash."""
        return dict(self._get(f"{_asset_path(asset_id)}/materialization-estimate", mode="latest"))

    def materialize(self, asset_id: str, plan: Mapping[str, Any]) -> dict[str, Any]:
        """Materialize exactly the plan that was shown."""
        if not plan.get("plan_hash"):
            raise ApiError("phlo-api returned no plan to confirm, so nothing was started.")
        body: dict[str, Any] = {
            "mode": "latest",
            "rebuild_downstream": False,
            "plan_hash": plan["plan_hash"],
            "idempotency_key": str(uuid4()),
            "confirmed": True,
            "dry_run": False,
        }
        if plan.get("job_name") and plan.get("job_selection") == "explicit":
            body["job_name"] = plan["job_name"]
        return dict(self._post(f"{_asset_path(asset_id)}/run", body))

    def launch_plan(self, job_id: str) -> dict[str, Any]:
        """Validate launching a job without starting it."""
        return dict(
            self._post(
                f"/api/v1/jobs/{quote(job_id, safe='')}/launch",
                {"idempotency_key": str(uuid4()), "dry_run": True},
            )
        )

    def launch(self, job_id: str, partition: str | None = None) -> dict[str, Any]:
        """Start a run of a job, of one partition when its assets are partitioned."""
        body: dict[str, Any] = {
            "idempotency_key": str(uuid4()),
            "dry_run": False,
            "confirmed": True,
        }
        if partition:
            body["partition_key"] = partition
        return dict(self._post(f"/api/v1/jobs/{quote(job_id, safe='')}/launch", body))

    def run_action_plan(self, run_id: str, action: str, status: str) -> dict[str, Any]:
        """Validate cancelling or retrying a run without doing it."""
        return dict(
            self._post(
                f"/api/v1/runs/{quote(run_id, safe='')}/{action}",
                {"idempotency_key": str(uuid4()), "expected_status": status, "dry_run": True},
            )
        )

    def run_action(self, run_id: str, action: str, status: str) -> dict[str, Any]:
        """Cancel or retry a run whose status is still ``status``."""
        return dict(
            self._post(
                f"/api/v1/runs/{quote(run_id, safe='')}/{action}",
                {
                    "idempotency_key": str(uuid4()),
                    "expected_status": status,
                    "dry_run": False,
                    "confirmed": True,
                    "reason": f"{action} from phlo monitor",
                },
            )
        )

    def set_schedule(self, schedule_id: str, *, running: bool) -> dict[str, Any]:
        """Pause or resume a schedule that is still in the opposite state."""
        action = "resume" if running else "pause"
        return dict(
            self._post(
                f"/api/v1/schedules/{quote(schedule_id, safe='')}/{action}",
                {
                    "idempotency_key": str(uuid4()),
                    "expected_status": "STOPPED" if running else "RUNNING",
                    "confirmed": True,
                },
            )
        )


def resolve_target(
    project_root: Path,
    *,
    api_url: str | None,
    env: str | None,
    compose_services: Callable[[], dict[str, Any]],
) -> ApiTarget:
    """Where to read phlo-api for this project.

    ``api_url`` wins when given; otherwise the port the stack publishes for
    phlo-api, or the port phlo-api has on this computer in a stack without
    containers. Raises :class:`ApiError` when the stack has no phlo-api.
    """
    from phlo.config.project import get_default_environment_ref, runs_without_containers
    from phlo.infrastructure.sign_in import project_env_values

    try:
        environment = env or get_default_environment_ref(project_root)[0]
    except ValueError as exc:
        raise ApiError(f"Could not read the project's environments: {exc}") from exc
    if api_url:
        return ApiTarget(url=api_url.rstrip("/"), env=environment)
    if runs_without_containers(project_root):
        port = project_env_values(project_root).get("PHLO_API_PORT") or 4000
        return ApiTarget(url=f"http://127.0.0.1:{port}", env=environment)
    import click

    from phlo.cli.commands.services.preflight import published_service_url

    try:
        services = compose_services()
    except (OSError, ValueError, click.ClickException) as exc:
        raise ApiError(f"Could not read the stack's Compose configuration: {exc}") from exc
    if "phlo-api" not in services:
        raise ApiError(
            "This stack has no phlo-api, so assets and jobs cannot be read."
            " Add it with `phlo services add api`, or pass --api-url."
        )
    try:
        url, _loopback = published_service_url(services, "phlo-api", 4000)
    except click.ClickException as exc:
        raise ApiError(exc.message) from exc
    return ApiTarget(url=url, env=environment)


def auth_headers(url: str, project_root: Path) -> Callable[[], dict[str, str]]:
    """Headers for each request: ``PHLO_AUTHZ_TOKEN`` when set, else the local sign-in."""
    from phlo.config.process import get_process_settings
    from phlo.infrastructure.sign_in import gateway_auth_headers

    token = get_process_settings().phlo_authz_token
    if token is not None and token.get_secret_value():
        fixed = {"Authorization": f"Bearer {token.get_secret_value()}"}
        return lambda: fixed
    return lambda: gateway_auth_headers(url, project_root)
