"""Reading assets, jobs and runs from phlo-api, and its two-step actions."""

from __future__ import annotations

import json
from typing import TYPE_CHECKING

import click
import httpx
import pytest

from phlo.monitor import lakehouse
from phlo.monitor.lakehouse import ApiError, ApiTarget, LakehouseApi, auth_headers, resolve_target

if TYPE_CHECKING:
    from pathlib import Path


class Recorder:
    def __init__(self, routes: dict[tuple[str, str], object]) -> None:
        self.routes = routes
        self.requests: list[httpx.Request] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        answer = self.routes.get((request.method, request.url.path))
        if isinstance(answer, httpx.Response):
            return answer
        if callable(answer):
            return answer(request)
        if answer is None:
            return httpx.Response(404, json={"detail": "not here"})
        return httpx.Response(200, json=answer)


def _api(routes: dict, headers=None) -> tuple[LakehouseApi, Recorder]:
    recorder = Recorder(routes)
    api = LakehouseApi(
        ApiTarget(url="http://127.0.0.1:4000/", env="dev"),
        headers=headers,
        transport=httpx.MockTransport(recorder),
    )
    return api, recorder


def test_assets_are_read_page_by_page_in_the_environment() -> None:
    def assets(request: httpx.Request) -> httpx.Response:
        if request.url.params.get("cursor") == "next":
            return httpx.Response(200, json={"items": [{"id": "b"}], "next_cursor": None})
        return httpx.Response(200, json={"items": [{"id": "a"}], "next_cursor": "next"})

    api, recorder = _api(
        {
            ("GET", "/api/v1/assets"): assets,
            ("GET", "/api/v1/jobs"): {"items": [{"id": "daily"}]},
            ("GET", "/api/v1/schedules"): {"items": [{"id": "s"}]},
            ("GET", "/api/v1/runs"): {"items": [{"run_id": "r"}]},
        },
        headers=lambda: {"Authorization": "Bearer t"},
    )
    assert [item["id"] for item in api.assets()] == ["a", "b"]
    assert api.jobs() == [{"id": "daily"}]
    assert api.schedules() == [{"id": "s"}]
    assert api.runs() == [{"run_id": "r"}]
    assert all(request.url.params["env"] == "dev" for request in recorder.requests)
    assert recorder.requests[0].headers["authorization"] == "Bearer t"
    api.close()


@pytest.mark.parametrize(
    ("response", "expected"),
    [
        (httpx.Response(401, json={"detail": "no token"}), "refused the request (401): no token"),
        (
            httpx.Response(503, json={"error": {"message": "Dagster is unavailable."}}),
            "503: Dagster",
        ),
        (httpx.Response(500, text="boom"), "500: boom"),
        (httpx.Response(409, json={"other": 1}), '409: {"other": 1}'),
        (
            httpx.Response(409, json={"detail": {"error": "operation_in_progress"}}),
            "409: operation in progress",
        ),
        (httpx.Response(200, text="not json"), "not JSON"),
    ],
)
def test_api_failures_say_what_happened(response: httpx.Response, expected: str) -> None:
    api, _ = _api({("GET", "/api/v1/jobs"): response})
    with pytest.raises(ApiError, match=expected.replace("(", r"\(").replace(")", r"\)")):
        api.jobs()


def test_an_api_that_does_not_answer_says_how_to_start_it() -> None:
    def down(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("refused", request=request)

    api, _ = _api({("GET", "/api/v1/jobs"): down})
    with pytest.raises(ApiError, match="phlo services start"):
        api.jobs()


def test_materialize_confirms_exactly_the_shown_plan() -> None:
    plan = {"plan_hash": "h1", "job_name": "daily", "job_selection": "explicit"}
    api, recorder = _api(
        {
            ("GET", "/api/v1/assets/dlt_events/materialization-estimate"): plan,
            ("POST", "/api/v1/assets/dlt_events/run"): {"result": {"run_ids": ["r1"]}},
        }
    )
    shown = api.materialize_plan("dlt_events")
    assert recorder.requests[-1].url.params["mode"] == "latest"
    assert api.materialize("dlt_events", shown) == {"result": {"run_ids": ["r1"]}}
    body = json.loads(recorder.requests[-1].content)
    assert body["plan_hash"] == "h1" and body["confirmed"] is True and body["dry_run"] is False
    assert body["job_name"] == "daily" and body["idempotency_key"]
    with pytest.raises(ApiError, match="no plan"):
        api.materialize("dlt_events", {"plan_hash": None})


def test_launch_run_and_schedule_actions_send_the_api_contract() -> None:
    api, recorder = _api(
        {
            ("POST", "/api/v1/jobs/daily/launch"): {"result": {"run_id": "r2"}},
            ("POST", "/api/v1/runs/r1/cancel"): {"result": {"status": "skipped"}},
            ("POST", "/api/v1/schedules/s1/pause"): {"result": {}},
            ("POST", "/api/v1/schedules/s1/resume"): {"result": {}},
        }
    )
    api.launch_plan("daily")
    assert json.loads(recorder.requests[-1].content)["dry_run"] is True
    api.launch("daily")
    launched = json.loads(recorder.requests[-1].content)
    assert launched["confirmed"] is True and launched["dry_run"] is False
    api.run_action_plan("r1", "cancel", "STARTED")
    assert json.loads(recorder.requests[-1].content) | {"idempotency_key": ""} == {
        "idempotency_key": "",
        "expected_status": "STARTED",
        "dry_run": True,
    }
    api.run_action("r1", "cancel", "STARTED")
    assert json.loads(recorder.requests[-1].content)["confirmed"] is True
    api.set_schedule("s1", running=False)
    assert json.loads(recorder.requests[-1].content)["expected_status"] == "RUNNING"
    api.set_schedule("s1", running=True)
    assert json.loads(recorder.requests[-1].content)["expected_status"] == "STOPPED"


GATEWAYLESS = {
    "phlo-api": {"ports": [{"target": 4000, "published": "4100", "host_ip": "127.0.0.1"}]}
}


def test_the_target_is_the_port_the_stack_publishes(tmp_path: Path) -> None:
    target = resolve_target(tmp_path, api_url=None, env="dev", compose_services=lambda: GATEWAYLESS)
    assert target == ApiTarget(url="http://127.0.0.1:4100", env="dev")
    given = resolve_target(tmp_path, api_url="http://api:4000/", env="prod", compose_services=dict)
    assert given == ApiTarget(url="http://api:4000", env="prod")


def test_a_stack_without_the_api_is_named(tmp_path: Path) -> None:
    with pytest.raises(ApiError, match="no phlo-api"):
        resolve_target(tmp_path, api_url=None, env="dev", compose_services=lambda: {"trino": {}})
    with pytest.raises(ApiError, match="published"):
        resolve_target(tmp_path, api_url=None, env="dev", compose_services=lambda: {"phlo-api": {}})

    def broken() -> dict:
        raise click.ClickException("compose is broken")

    with pytest.raises(ApiError, match="compose is broken"):
        resolve_target(tmp_path, api_url=None, env="dev", compose_services=broken)


def test_the_environment_defaults_to_the_project_default(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(
        "phlo.config.project.get_default_environment_ref", lambda root: ("local", "main")
    )
    target = resolve_target(tmp_path, api_url="http://x", env=None, compose_services=dict)
    assert target.env == "local"


def test_a_configured_token_wins_over_the_local_sign_in(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("PHLO_AUTHZ_TOKEN", "secret-token")
    assert auth_headers("http://127.0.0.1:4000", tmp_path)() == {
        "Authorization": "Bearer secret-token"
    }
    monkeypatch.delenv("PHLO_AUTHZ_TOKEN")
    monkeypatch.setattr(
        "phlo.infrastructure.sign_in.gateway_auth_headers", lambda url, root: {"From": url}
    )
    assert auth_headers("http://127.0.0.1:4000", tmp_path)() == {"From": "http://127.0.0.1:4000"}
    assert lakehouse._asset_path("/a/b/") == "/api/v1/assets/a/b"


def test_a_project_without_environments_still_has_an_api_to_read(tmp_path: Path) -> None:
    (tmp_path / "phlo.yaml").write_text("name: demo\ninfrastructure:\n  container_backend: none\n")
    target = resolve_target(tmp_path, api_url=None, env=None, compose_services=dict)
    assert target == ApiTarget(url="http://127.0.0.1:4000", env="sandbox")
