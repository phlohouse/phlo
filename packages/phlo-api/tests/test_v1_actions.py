"""What agents can do, what they ask for, and what a person's yes does."""

from __future__ import annotations

import asyncio
import json
import sys
import time
from collections import OrderedDict
from collections.abc import Callable, Iterator
from dataclasses import asdict
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from typing import Any, cast
from unittest.mock import AsyncMock

import pytest
import yaml
from fastapi.testclient import TestClient
from phlo.capabilities.alerts import AlertField
from phlo.hostjobs import store as host_store
from phlo.hostjobs.kinds import KINDS
from security_test_support import authenticated_client, client_that_stays

from phlo_api.actions import before, kept, requests, words
from phlo_api.actions import catalogue as listed
from phlo_api.actions.levels import may_be_auto
from phlo_api.actions.signing import SIGNED_ACTIONS
from phlo_api.api import operation_controls
from phlo_api.errors import BadGatewayError, UnprocessableInputError
from phlo_api.main import app
from phlo_api.second_factor import takes_factor
from phlo_api.security_manifest import HTTP_ROUTE_KEY_MANIFEST

LIST = {"env": "dev", "name": "Daily", "tables": ["orders"]}


@pytest.fixture
def root(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setattr(operation_controls, "_RATE_LIMITS", OrderedDict())
    monkeypatch.setattr(operation_controls, "get_authorization_mode", lambda: "required")
    monkeypatch.setenv("PHLO_PROJECT_PATH", str(tmp_path))
    monkeypatch.setenv(
        "PHLO_V1_ENVIRONMENTS",
        json.dumps({"dev": {"dagster_location": "phlo", "nessie_ref": "main"}}),
    )
    (tmp_path / "phlo.yaml").write_text("name: shop\n")
    (tmp_path / "domains").mkdir()
    (tmp_path / "domains/shop.py").write_text("import phlo\n")
    _helper(tmp_path)
    _here(monkeypatch, None)
    return tmp_path


def _helper(root: Path) -> None:
    state = host_store.HelperState(seen_at=datetime.now(UTC), version="1", process=1)
    host_store.write_private(root / host_store.RECORDS / "helper.json", state.model_dump_json())


def _here(monkeypatch: pytest.MonkeyPatch, why_not: str | None) -> None:
    """Whether the page is open at the lakehouse's own computer."""
    for name in ("phlo_api.api.v1_host_jobs", "phlo_api.actions.doing"):
        monkeypatch.setattr(sys.modules[name], "why_not_from_here", lambda *_: why_not)


@pytest.fixture
def admin(root: Path) -> Iterator[TestClient]:
    with client_that_stays("admin") as client:
        yield client


def _levels(root: Path, **levels: str) -> None:
    text = {"name": "shop", "agents": {"actions": levels}}
    (root / "phlo.yaml").write_text(yaml.safe_dump(text))


def _step(action: str, **arguments: Any) -> dict[str, Any]:
    return {"action": action, "arguments": arguments}


def _ask(client: TestClient, *steps: dict[str, Any], **more: Any) -> Any:
    title = {"title": "Two things"} if len(steps) > 1 else {}
    body = {"steps": list(steps), "why": "It helps.", "through": "mcp"} | title | more
    return client.post("/api/v1/action-requests", json=body)


def _decide(client: TestClient, request: Any, decision: str = "approve", **more: Any) -> Any:
    body = {"decision": decision, **more}
    return client.post(f"/api/v1/action-requests/{request['id']}/decide", json=body)


def _read(client: TestClient, request: Any) -> Any:
    return client.get(f"/api/v1/action-requests/{request['id']}").json()


def _until(client: TestClient, request: Any, *states: str) -> Any:
    ends = time.monotonic() + 20
    while time.monotonic() < ends:
        now = _read(client, request)
        if now["state"] in states:
            return now
        # reason: the work runs in the API's own loop, on another thread, and tells nobody.
        time.sleep(0.05)
    raise AssertionError(f"It never became {states}: {now}")


def _until_true(check: Callable[[], Any]) -> Any:
    ends = time.monotonic() + 20
    while time.monotonic() < ends:
        if found := check():
            return found
        # reason: the work runs in the API's own loop, on another thread, and tells nobody.
        time.sleep(0.05)
    raise AssertionError("It never happened")


def _finish(
    root: Path,
    kind: str,
    state: Any = "done",
    said: str | None = None,
    before: Callable[[], object] = lambda: None,
) -> dict[str, Any]:
    """Do as the helper does with a job that was asked for, and give what it was told."""

    def asked() -> Any:
        waiting = (request for _, request in host_store.requests(root) if request is not None)
        return next((request for request in waiting if request.kind == kind), None)

    request = _until_true(asked)
    before()
    job = host_store.find(root, request.id)
    assert job is not None
    job.state, job.said = state, said
    host_store.keep(root, job)
    host_store.discard(root, f"{request.id}.json")
    return request.details


# -- the list ------------------------------------------------------------------------------


def test_everything_that_a_person_can_do_is_on_the_list() -> None:
    """A new route or a new job of the lakehouse's computer has to be put in words.py."""
    app.openapi()
    specs = HTTP_ROUTE_KEY_MANIFEST.items()
    routes = {spec.operation_name for _, spec in specs}
    changing = {spec.operation_name for (method, _), spec in specs if method not in {"GET", "HEAD"}}
    known = words.CHANGES.keys() | words.ONLY_LOOKS | words.NOT_OFFERED.keys()
    assert not changing - known, "Say in words.py what these do, or why agents do not get them"
    assert not known - routes - KINDS.keys(), "These are gone"

    kinds = {action.kind for action in listed.catalogue(app).values() if action.kind}
    theirs = kinds | words.OWN_WAY.keys() | words.NOT_OFFERED.keys()
    assert not KINDS.keys() - theirs, "Say in words.py what these jobs are, or their own way"
    assert not words.OWN_WAY.keys() - KINDS.keys()
    assert not set(words.OWN_WAY.values()) - listed.catalogue(app).keys()


def test_every_action_says_what_it_is_and_takes() -> None:
    for action in listed.catalogue(app).values():
        assert action.title and action.does and action.area, action.name
        assert action.schema["type"] == "object", action.name
        assert action.secret_names <= action.takes, action.name
        assert all(one.help for one in action.secrets), f"{action.name}: say what to fill in"
        if action.secrets or action.name in SIGNED_ACTIONS:
            assert not may_be_auto(action), action.name


def test_someone_finds_an_action_in_their_own_words(admin: TestClient) -> None:
    def names(search: str) -> list[str]:
        found = admin.get("/api/v1/actions", params={"q": search, "limit": 5}).json()
        return [item["name"] for item in found["items"]]

    assert "branch_merge" in names("merge branch")
    assert "services.restart" in names("restart a service")
    assert "table_rollback" in names("roll back table")
    everything = admin.get("/api/v1/actions?limit=500").json()
    assert everything["total"] == len(everything["items"]) == len(listed.catalogue(app))


def test_an_action_says_what_it_takes_and_who_decides(root: Path, admin: TestClient) -> None:
    merge = admin.get("/api/v1/actions/branch_merge").json()
    assert (merge["level"], merge["may_be_auto"], merge["looks"]) == ("ask", False, False)
    assert merge["person_gives"] == ["signature"]
    assert "signature_id" not in merge["takes"]["properties"]
    assert "idempotency_key" not in merge["takes"]["properties"]
    # Even a file written by hand cannot let it go by itself.
    _levels(root, branch_merge="auto", table_list_create="auto", saved_query_delete="never")
    level = {
        name: admin.get(f"/api/v1/actions/{name}").json()["level"]
        for name in ("branch_merge", "table_list_create", "saved_query_delete", "tables")
    }
    assert level == {
        "branch_merge": "ask",
        "table_list_create": "auto",
        "saved_query_delete": "never",
        "tables": "auto",
    }


def test_commands_are_found_too(admin: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    commands = [{"command": "phlo contracts check", "does": "Check contracts", "takes": ["--json"]}]
    monkeypatch.setattr(sys.modules["phlo_api.actions.commands"], "_known", commands)
    found = admin.get("/api/v1/actions?q=contracts check").json()
    assert found["commands"] == commands
    assert admin.get("/api/v1/actions?q=zebra").json()["commands"] == []


# -- reading -------------------------------------------------------------------------------


def test_reading_needs_nobody_and_has_your_own_rights(root: Path) -> None:
    analyst, operator = map(authenticated_client, ("analyst", "operator"))
    path = {"arguments": {"path": "domains/shop.py"}}
    found = operator.post("/api/v1/actions/project_file_text/look", json=path)
    assert found.json()["result"]["lines"] == ["import phlo"]
    refused = analyst.post("/api/v1/actions/project_file_text/look", json=path).json()
    assert refused["works"] is False
    changes = operator.post("/api/v1/actions/table_list_create/look", json={"arguments": LIST})
    assert changes.status_code == 409


def test_wrong_arguments_are_refused_with_a_reason(admin: TestClient) -> None:
    unknown = _ask(admin, _step("table_list_create", **LIST, colour="red"))
    assert unknown.status_code == 422
    assert "colour" in unknown.text
    assert _ask(admin, _step("table_list_create", env="dev")).status_code == 422
    assert _ask(admin, _step("no_such_thing")).status_code == 404
    signature = _ask(admin, _step("branch_merge", env="dev", signature_id="x"))
    assert "the person gives that" in signature.text
    looks = _ask(admin, _step("tables", env="dev"))
    assert "only reads" in looks.text


# -- asking and deciding -------------------------------------------------------------------


def test_nothing_happens_until_a_person_says_yes(admin: TestClient) -> None:
    asked = _ask(admin, _step("table_list_create", name="Daily", tables=["orders"]))
    assert asked.status_code == 202
    request = asked.json()
    assert (request["state"], request["by_itself"]) == ("pending", False)
    assert request["steps"][0]["target"] == "Daily"
    assert admin.get("/api/v1/table-lists?env=dev").json()["items"] == []
    assert admin.get("/api/v1/action-requests").json()["waiting"] == 1

    assert _decide(admin, request).status_code == 202
    done = _until(admin, request, "done", "failed")
    assert done["state"] == "done", done
    assert done["decided_name"]
    [made] = admin.get("/api/v1/table-lists?env=dev").json()["items"]
    assert done["steps"][0]["result"]["id"] == made["id"]
    assert _decide(admin, request).status_code == 409
    assert admin.get("/api/v1/action-requests").json()["waiting"] == 0


def test_a_no_ends_it_and_says_why(admin: TestClient) -> None:
    request = _ask(admin, _step("table_list_create", **LIST)).json()
    refused = _decide(admin, request, "reject", reason="We have one").json()
    assert (refused["state"], refused["reason"]) == ("rejected", "We have one")
    assert _decide(admin, request).status_code == 409


def test_asking_twice_makes_one_request(admin: TestClient) -> None:
    first = _ask(admin, _step("table_list_create", **LIST)).json()
    assert _ask(admin, _step("table_list_create", **LIST)).json()["id"] == first["id"]
    other = LIST | {"name": "Weekly"}
    second = _ask(admin, _step("table_list_create", **other), key="k").json()
    _decide(admin, second, "reject")
    assert _ask(admin, _step("table_list_create", **other), key="k").json()["state"] == "rejected"
    assert _ask(admin, _step("table_list_create", **other)).json()["id"] != second["id"]


def test_nobody_asks_for_or_approves_what_they_may_not_do(admin: TestClient) -> None:
    analyst, operator = map(authenticated_client, ("analyst", "operator"))
    settings = _step("services.restart", services=["trino"])
    assert _ask(operator, settings).status_code == 403
    request = _ask(admin, settings).json()
    assert _decide(operator, request).status_code == 403
    assert _read(admin, request)["state"] == "pending"
    # An analyst sees only their own.
    assert analyst.get(f"/api/v1/action-requests/{request['id']}").status_code == 404
    assert analyst.get("/api/v1/action-requests").json() == {"items": [], "waiting": 0}


def test_a_program_cannot_approve(admin: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    from phlo.capabilities import AuthPrincipal

    request = _ask(admin, _step("table_list_create", **LIST)).json()
    for principal in (
        AuthPrincipal(subject="bot", principal_type="service"),
        AuthPrincipal(subject="t", principal_type="user", issuer=requests.API_TOKENS),
    ):
        with monkeypatch.context() as patch:
            patch.setattr(requests, "get_request_principal", lambda _, one=principal: one)
            assert _decide(admin, request).status_code == 403
            assert _decide(admin, request, "reject").status_code == 403


def test_a_token_asks_only_for_what_its_scopes_allow(
    root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    tokens = {"looks": {"subject": "agent:looks", "scopes": ["lakehouse:read"]}}
    monkeypatch.setenv("PHLO_API_TOKENS", json.dumps(tokens))
    client = authenticated_client("viewer")
    client.headers.pop("X-Test-Principal")
    client.headers["Authorization"] = "Bearer looks"
    assert _ask(client, _step("branch_create", env="dev", name="dev-x")).status_code == 403
    mine = _ask(client, _step("table_list_create", **LIST))
    assert mine.status_code == 202
    assert _decide(client, mine.json()).status_code == 403


def test_the_project_can_let_it_or_never_let_it(root: Path, admin: TestClient) -> None:
    _levels(root, table_list_create="auto", table_list_delete="never")
    request = _ask(admin, _step("table_list_create", **LIST)).json()
    assert request["by_itself"] is True
    done = _until(admin, request, "done", "failed")
    assert (done["state"], done["decided_name"]) == ("done", None)
    # Whoever asks can still leave it to a person.
    asked = _step("table_list_create", **LIST | {"name": "Monthly"})
    assert _ask(admin, asked, wait=True).json()["state"] == "pending"
    never = _ask(admin, _step("table_list_delete", env="dev", list_id="x"))
    assert (never.status_code, never.json()["error"]["code"]) == (403, "never_for_agents")
    # One step that has to be asked for is enough to ask for all of it.
    more = _step("table_list_create", **LIST | {"name": "Weekly"})
    file = _step("project_file_write", path="domains/new.py", content="x = 1\n")
    assert _ask(admin, more, file).json()["state"] == "pending"


def test_an_admin_sets_what_agents_may_do(root: Path, admin: TestClient) -> None:
    def put(client: TestClient, **levels: str) -> Any:
        return client.put("/api/v1/agents/levels", json={"levels": levels})

    assert put(authenticated_client("operator"), table_list_create="auto").status_code == 403
    assert put(admin, no_such_thing="auto").status_code == 422
    assert put(admin, branch_merge="auto").status_code == 422
    job = put(admin, table_list_create="auto", branch_merge="never").json()
    kept_job = host_store.find(root, job["id"])
    assert kept_job is not None
    assert kept_job.details["levels"] == ["branch_merge=never", "table_list_create=auto"]


# -- plans ---------------------------------------------------------------------------------


def test_a_plan_uses_results_and_stops_before_it_ends_something(admin: TestClient) -> None:
    delete = _step("table_list_delete", env="dev", list_id={"$ref": "1.id"})
    request = _ask(admin, _step("table_list_create", **LIST), delete).json()
    _decide(admin, request)
    paused = _until(admin, request, "paused", "failed", "done")
    assert paused["state"] == "paused", paused
    assert len(admin.get("/api/v1/table-lists?env=dev").json()["items"]) == 1
    _decide(admin, request)
    assert _until(admin, request, "done", "failed")["state"] == "done"
    assert admin.get("/api/v1/table-lists?env=dev").json()["items"] == []

    again = _ask(admin, _step("table_list_create", **LIST), delete).json()
    _decide(admin, again, run_all=True)
    assert _until(admin, again, "done", "failed", "paused")["state"] == "done"


def test_a_plan_stops_at_the_first_failure(admin: TestClient) -> None:
    missing = _step("table_list_update", env="dev", list_id="nope", name="X", tables=["a"])
    request = _ask(admin, missing, _step("table_list_create", **LIST)).json()
    _decide(admin, request, run_all=True)
    failed = _until(admin, request, "failed", "done")
    assert [step["state"] for step in failed["steps"]] == ["failed", "skipped"]
    assert failed["steps"][0]["said"]
    assert admin.get("/api/v1/table-lists?env=dev").json()["items"] == []


def test_a_plan_can_be_stopped_between_steps(admin: TestClient) -> None:
    delete = _step("table_list_delete", env="dev", list_id={"$ref": "1.id"})
    request = _ask(admin, _step("table_list_create", **LIST), delete).json()
    _decide(admin, request)
    _until(admin, request, "paused")
    stopped = _decide(admin, request, "reject").json()
    assert stopped["state"] == "stopped"
    assert [step["state"] for step in stopped["steps"]] == ["done", "skipped"]


def test_a_plan_that_runs_ends_after_the_step_it_is_at(root: Path, admin: TestClient) -> None:
    command = _step("command_run", command="ls")
    request = _ask(admin, command, _step("table_list_create", **LIST)).json()
    _decide(admin, request, run_all=True)
    # Turned down before its first step began, it would end without doing anything.
    _until_true(lambda: _read(admin, request)["steps"][0]["state"] == "running")
    assert _decide(admin, request, "reject").status_code == 202
    _finish(root, "commands.run")
    stopped = _until(admin, request, "stopped", "done", "failed")
    assert [step["state"] for step in stopped["steps"]] == ["done", "skipped"]


def test_a_step_can_only_use_what_came_before(admin: TestClient) -> None:
    for text in ("1.id", "2.id", "id"):
        delete = _step("table_list_delete", env="dev", list_id={"$ref": text})
        assert _ask(admin, delete).status_code == 422
    wrong = _step("table_list_delete", env="dev", list_id={"$ref": "1.nothing"})
    request = _ask(admin, _step("table_list_create", **LIST), wrong).json()
    _decide(admin, request, run_all=True)
    failed = _until(admin, request, "failed", "done")
    assert failed["steps"][1]["said"].startswith("Step 1 gave no nothing. It has id,")


def test_a_signature_is_asked_for_once_a_result_is_known(
    admin: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    signs = sys.modules["phlo_api.actions.signing"]._SIGNS
    monkeypatch.setitem(signs, "table_list_update", (None, "name"))
    change = _step(
        "table_list_update", env="dev", list_id={"$ref": "1.id"}, name="Weekly", tables=["a"]
    )
    request = _ask(admin, _step("table_list_create", **LIST), change).json()
    _decide(admin, request, run_all=True)
    paused = _until(admin, request, "paused", "failed", "done")
    assert paused["state"] == "paused", paused
    # The person signs what it really is, and not a reference to it.
    made = paused["steps"][0]["result"]["id"]
    step = paused["steps"][1]
    assert (step["sign_with"], step["arguments"]["list_id"]) == ("Weekly", made)


def test_a_person_sees_all_of_a_file_and_a_command(admin: TestClient) -> None:
    earlier = _step("table_list_create", **LIST)
    for name, given in (
        ("project_file_write", {"path": "domains/a.py", "content": {"$ref": "1.id"}}),
        ("command_run", {"command": {"$ref": "1.id"}}),
    ):
        refused = _ask(admin, earlier, _step(name, **given))
        assert refused.status_code == 422
        assert "a person has to see all of it" in refused.text


def test_a_plan_stops_before_it_deletes_a_file(admin: TestClient) -> None:
    delete = _step("project_file_write", path="domains/shop.py", content=None)
    request = _ask(admin, _step("table_list_create", **LIST), delete).json()
    assert [step["ends"] for step in request["steps"]] == [False, True]
    _decide(admin, request)
    assert _until(admin, request, "paused", "failed", "done")["state"] == "paused"


def test_a_load_from_a_file_is_planned_by_a_person() -> None:
    # Both keep what they find, and the load goes by it.
    actions = listed.catalogue(app)
    assert not any(actions[f"csv_candidate_{name}"].looks for name in ("plan", "reconcile"))


# -- the lakehouse's computer --------------------------------------------------------------


def test_a_file_shows_what_changes_and_can_be_undone(root: Path, admin: TestClient) -> None:
    new = _step("project_file_write", path="domains/shop.py", content="import phlo\nx = 1\n")
    request = _ask(admin, new).json()
    [change] = request["steps"][0]["changes"]
    assert (change["before"], change["after"]) == ("import phlo\n", "import phlo\nx = 1\n")
    _decide(admin, request)
    assert _finish(root, "files.write")["content"] == "import phlo\nx = 1\n"
    done = _until(admin, request, "done", "failed")
    assert done["way_back"] == ["Change a file of the project"]

    (root / "domains/shop.py").write_text("import phlo\nx = 1\n")
    undo = admin.post(f"/api/v1/action-requests/{request['id']}/undo").json()
    assert undo["undoes"] == request["id"]
    assert _finish(root, "files.write")["content"] == "import phlo\n"
    assert _until(admin, undo, "done", "failed")["state"] == "done"
    assert _read(admin, request)["undone_by"] == undo["id"]
    again = admin.post(f"/api/v1/action-requests/{request['id']}/undo")
    assert again.status_code == 409


def test_a_card_shows_what_the_page_does_not_say_now(monkeypatch: pytest.MonkeyPatch) -> None:
    action = listed.catalogue(app)["change_edit"]
    given = {"env": "dev", "note": "new", "take_live": True, "digest": "x"}
    monkeypatch.setattr(before, "_read", AsyncMock(return_value={"note": "old"}))
    request = cast(Any, SimpleNamespace(app=app))
    shown = asyncio.run(before.differences(request, action, given))
    assert [(one.label, one.before, one.after) for one in shown] == [
        ("note", "old", "new"),
        ("take live", None, "true"),
    ]
    # Where it says none of them, the card shows the arguments themselves.
    monkeypatch.setattr(before, "_read", AsyncMock(return_value={"else": 1}))
    assert asyncio.run(before.differences(request, action, given)) == []


def test_a_card_says_what_each_table_has_before_it_is_published(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    action = listed.catalogue(app)["data_product_publish"]
    given = {"env": "dev", "product_id": "shop", "expected_version": 1}
    request = cast(Any, SimpleNamespace(app=app))
    table = {"table_id": "raw.orders", "state": "ready", "has": ["It has an owner."], "lacks": []}
    now = {"state": "ready", "review_required": False, "tables": [table]}

    def shown(**also: Any) -> list[tuple[str, str | None, str | None]]:
        monkeypatch.setattr(before, "_read", AsyncMock(return_value={**now, **also}))
        found = asyncio.run(before.differences(request, action, given))
        return [(one.label, one.before, one.after) for one in found]

    has = "It has an owner."
    assert shown() == [("raw.orders", "Not published", f"Published. {has}")]
    [(_, _, after)] = shown(review_required=True)
    assert after == f"Published, once a second person has approved it. {has}"
    # What cannot be published is said when it is asked for, and not after a person's yes.
    lacking = {**table, "state": "blocked", "lacks": ["A check failed."]}
    with pytest.raises(UnprocessableInputError, match="raw.orders: A check failed."):
        shown(state="blocked", tables=[lacking])
    with pytest.raises(UnprocessableInputError, match="published already"):
        shown(state="published", tables=[{**table, "state": "published"}])


def test_the_next_step_knows_what_a_file_defines(
    root: Path, admin: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    doing = sys.modules["phlo_api.actions.doing"]
    places = {"dev": "phlo", "prod": "phlo-prod"}
    environments = {env: {"dagster_location": at, "nessie_ref": env} for env, at in places.items()}
    monkeypatch.setenv("PHLO_V1_ENVIRONMENTS", json.dumps(environments))
    reload = AsyncMock(return_value=True)
    tables = AsyncMock(return_value=frozenset({"orders"}))
    monkeypatch.setattr(doing, "tables_of_project", tables)
    monkeypatch.setattr(doing, "reload_project", reload)

    def write(path: str) -> str | None:
        step = _step("project_file_write", path=path, content="x = 1\n")
        request = _ask(admin, step).json()
        reload.reset_mock()
        _decide(admin, request)
        _finish(root, "files.write", before=lambda: (root / path).write_text("x = 1\n"))
        done = _until(admin, request, "done", "failed")
        assert done["state"] == "done"
        return done["steps"][0]["said"]

    assert write("domains/notes.md") is None
    reload.assert_not_awaited()
    # It has been read after it was written, whatever it was before, in every environment.
    write("domains/shop.py")
    assert [asked.args for asked in reload.await_args_list] == [("phlo",), ("phlo-prod",)]
    file = datetime.fromtimestamp((root / "domains/shop.py").stat().st_mtime, UTC)
    waits = reload.await_args.kwargs
    assert abs(waits["written"] - file) < timedelta(milliseconds=1)
    assert waits["before"] is None
    write("domains/new.py")
    assert reload.await_args.kwargs["before"] == {"orders"}
    # A file that is gone changed its folder at that moment.
    gone = _ask(admin, _step("project_file_write", path="domains/new.py", content=None)).json()
    _decide(admin, gone)
    _finish(root, "files.write", before=(root / "domains/new.py").unlink)
    assert _until(admin, gone, "done", "failed")["state"] == "done"
    folder = datetime.fromtimestamp((root / "domains").stat().st_mtime, UTC)
    assert reload.await_args.kwargs["written"] == folder
    # An orchestrator does not watch this one, so nobody waits for it to notice.
    write("other.yml")
    reload.assert_awaited_with("phlo-prod", written=None, before=None)

    tables.side_effect = BadGatewayError("It is away.")
    reload.side_effect = BadGatewayError("It does not answer.")
    assert "has not read it yet: It does not answer." in (write("domains/newer.py") or "")
    reload.side_effect = None
    reload.return_value = False
    assert "It took too long." in (write("domains/newest.py") or "")


def test_a_file_that_changed_since_is_left_alone(root: Path, admin: TestClient) -> None:
    from phlo.project_files import digest

    new = _step("project_file_write", path="domains/shop.py", content="x = 1\n")
    request = _ask(admin, new).json()
    (root / "domains/shop.py").write_text("someone = 'else'\n")
    _decide(admin, request)
    # The helper compares it with what the person saw, not with what is there now.
    assert _finish(root, "files.write", "refused", "It changed")["was"] == digest("import phlo\n")
    failed = _until(admin, request, "done", "failed")
    assert (failed["state"], failed["steps"][0]["said"]) == ("failed", "It changed")


def test_commands_run_only_from_the_lakehouses_own_computer(
    root: Path, admin: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    command = _step("command_run", command="phlo contracts check")
    request = _ask(admin, command).json()
    _decide(admin, request)
    assert _finish(root, "commands.run")["command"] == "phlo contracts check"
    assert _until(admin, request, "done", "failed")["state"] == "done"
    _here(monkeypatch, "It is open elsewhere.")
    elsewhere = _ask(admin, command).json()
    _decide(admin, elsewhere)
    failed = _until(admin, elsewhere, "done", "failed")
    assert "own computer" in failed["steps"][0]["said"]


def test_a_secret_goes_to_the_job_and_is_kept_nowhere(root: Path, admin: TestClient) -> None:
    refused = _ask(admin, _step("secrets.set", name="KEY", value="hunter2"))
    assert "the person gives that" in refused.text
    request = _ask(admin, _step("secrets.set", name="KEY")).json()
    [value] = request["steps"][0]["secrets"]
    assert (value["name"], value["label"], value["required"]) == ("value", "Password or key", True)
    assert _decide(admin, request).status_code == 422
    _decide(admin, request, secrets={"value": "hunter2"})
    assert _finish(root, "secrets.set")["value"] == "hunter2"
    assert _until(admin, request, "done", "failed")["state"] == "done"
    for path in (root / kept.FOLDER).iterdir():
        assert b"hunter2" not in path.read_bytes()


def _places(root: Path, state: Any = "done") -> None:
    """What the helper saw when it looked at where alerts can go."""
    email = [
        AlertField("server", "Mail server"),
        AlertField("port", "Port", kind="port", default="587"),
        AlertField("password", "Password", kind="password", required=False),
    ]
    places = [
        {"name": "observatory", "label": "Here in Observatory", "fields": []},
        {"name": "email", "label": "Email", "fields": [asdict(one) for one in email]},
    ]
    job = host_store.Job(
        id="a" * 32,
        kind="alerts.look",
        details={},
        asked_by="x",
        asked_at=datetime.now(UTC),
        finished_at=datetime.now(UTC),
        state=state,
        said=None if state == "done" else "It broke.",
        result={"places": places},
        version="1",
    )
    host_store.keep(root, job)


def test_alerts_in_observatory_ask_the_person_for_nothing(root: Path, admin: TestClient) -> None:
    _places(root)
    request = _ask(admin, _step("alerts.on", place="observatory")).json()
    [step] = request["steps"]
    assert step["secrets"] == []
    assert [one["after"] for one in step["changes"]] == ["Here in Observatory"]
    assert _decide(admin, request).status_code == 202
    _finish(root, "alerts.on")
    done = _until(admin, request, "done", "failed")
    # The address, if there is one too, stays when this is undone.
    assert (done["state"], done["way_back"]) == ("done", ["Stop showing alerts in Observatory"])


def test_a_place_for_alerts_names_what_it_needs(root: Path, admin: TestClient) -> None:
    _places(root)
    request = _ask(admin, _step("alerts.on", place="email")).json()
    needs = {one["name"]: one["label"] for one in request["steps"][0]["secrets"]}
    assert needs == {
        "values.server": "Mail server",
        "values.port": "Port",
        "values.password": "Password",
    }
    refused = _decide(admin, request, secrets={"values.password": "hunter2"})
    assert (refused.status_code, "first: Mail server." in refused.text) == (422, True)
    filled = {"values.server": " mail.shop ", "values.password": "hunter2"}
    assert _decide(admin, request, secrets=filled).status_code == 202
    values = json.loads(_finish(root, "alerts.on")["values"])
    assert values == {"server": "mail.shop", "port": "587", "password": "hunter2"}
    done = _until(admin, request, "done", "failed")
    assert done["way_back"] == ["Stop sending alerts to the address"]


@pytest.mark.parametrize(
    ("state", "why"), [("done", "There is: observatory, email."), ("failed", "It broke.")]
)
def test_a_place_that_is_not_there_is_refused(
    root: Path, admin: TestClient, state: Any, why: str
) -> None:
    _places(root, state)
    refused = _ask(admin, _step("alerts.on", place="pigeon"))
    assert (refused.status_code, why in refused.text) == (422, True)


def test_alerts_are_refused_when_nobody_can_say_what_they_need(
    root: Path, admin: TestClient
) -> None:
    (root / host_store.RECORDS / "helper.json").unlink()
    refused = _ask(admin, _step("alerts.on", place="email"))
    assert (refused.status_code, "phlo helper start" in refused.text) == (422, True)


def test_a_request_that_an_earlier_phlo_kept_can_be_read(root: Path) -> None:
    store = kept.RequestStore(root)
    store.add(_kept(), None)
    record = _kept().model_dump(mode="json")
    record["steps"][0] |= {"secrets": ["access_key", "token"], "optional": ["token"]}
    with store._open() as db:
        db.execute("UPDATE requests SET record = ?", (json.dumps(record),))
    found = store.find("r1")
    assert found is not None
    [step] = found.steps
    assert [(one.label, one.required) for one in step.secrets] == [
        ("Access key", True),
        ("Token", False),
    ]


def test_what_was_approved_ahead_says_so_and_does_not_stop(admin: TestClient) -> None:
    delete = _step("table_list_delete", env="dev", list_id={"$ref": "1.id"})
    request = _ask(admin, _step("table_list_create", **LIST), delete).json()
    assert _decide(admin, request, run_all=True, ahead=True).status_code == 202
    done = _until(admin, request, "done", "failed", "paused")
    assert (done["state"], done["ahead"], done["by_itself"]) == ("done", True, False)


def test_a_password_cannot_be_given_ahead(admin: TestClient) -> None:
    secret = _step("secrets.set", name="KEY")
    request = _ask(admin, _step("table_list_create", **LIST), secret).json()
    refused = _decide(admin, request, run_all=True, ahead=True)
    assert (refused.status_code, "only they can give" in refused.text) == (403, True)
    assert _read(admin, request)["state"] == "pending"


@pytest.mark.parametrize(
    ("action", "given", "job"),
    [
        ("settings.set", {"changes": ["assistant.enabled=true"]}, "settings.set"),
        ("agent_levels_put", {"levels": {"table_list_create": "auto"}}, "agents.set"),
    ],
)
def test_settings_and_rights_can_be_approved_ahead(
    root: Path, admin: TestClient, action: str, given: dict[str, Any], job: str
) -> None:
    request = _ask(admin, _step(action, **given)).json()
    assert _decide(admin, request, run_all=True, ahead=True).status_code == 202
    _finish(root, job)
    over = _until(admin, request, "done", "failed")
    assert (over["state"], over["ahead"]) == ("done", True)


@pytest.mark.parametrize("change", ["api.second_factor=false", "assistant.enabled=true"])
def test_a_recent_sign_in_cannot_be_given_ahead(
    root: Path, admin: TestClient, monkeypatch: pytest.MonkeyPatch, change: str
) -> None:
    monkeypatch.setattr("phlo_api.second_factor.needs_second_factor", lambda: True)
    nobody = SimpleNamespace(session=None)
    monkeypatch.setattr("phlo_api.second_factor.authenticate_request", lambda _request: nobody)
    request = _ask(admin, _step("settings.set", changes=[change])).json()
    answer = _decide(admin, request, run_all=True, ahead=True)
    if change.startswith("api.second_factor"):
        assert (answer.status_code, "second factor" in answer.text) == (403, True)
        assert _read(admin, request)["state"] == "pending"
    else:
        assert answer.status_code == 202
        _finish(root, "settings.set")
        assert _until(admin, request, "done", "failed")["state"] == "done"


@pytest.mark.parametrize(
    ("action", "given", "takes"),
    [
        ("admin_access_change", {"sql": "GRANT"}, True),
        ("table_rollback", {}, True),
        ("asset_run", {"mode": "full"}, True),
        ("asset_run", {"mode": "full", "dry_run": True}, False),
        ("asset_run", {}, False),
        ("agent_levels_put", {}, False),
    ],
)
def test_what_takes_a_recent_sign_in_is_known(
    action: str, given: dict[str, Any], takes: bool
) -> None:
    assert action in listed.catalogue(app)
    assert takes_factor(action, given) is takes


def test_only_reviews_are_left_to_a_person_each_time() -> None:
    reviews = {action.name for action in listed.catalogue(app).values() if action.reviews}
    assert reviews == {"change_review", "data_product_publish", "wap_approval"}


def test_nothing_is_added_to_what_was_approved_ahead(admin: TestClient) -> None:
    request = _ask(admin, _step("table_list_create", **LIST)).json()
    for more in ({"secrets": {"name": "Other"}}, {"words": "Because."}):
        assert _decide(admin, request, ahead=True, **more).status_code == 422
    assert _read(admin, request)["state"] == "pending"


def test_a_stop_between_two_steps_keeps_the_next_from_starting(
    admin: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    fill = requests._fill

    async def slow(request: Any, now: kept.Request, step: kept.Step) -> kept.Request:
        filled = await fill(request, now, step)
        await requests.turn_down(request, now.id, "Enough.")
        return filled

    monkeypatch.setattr(requests, "_fill", slow)
    delete = _step("table_list_delete", env="dev", list_id={"$ref": "1.id"})
    request = _ask(admin, _step("table_list_create", **LIST), delete).json()
    _decide(admin, request, run_all=True)
    stopped = _until(admin, request, "stopped", "done", "failed")
    assert [step["state"] for step in stopped["steps"]] == ["done", "skipped"]


def test_a_signature_cannot_be_given_ahead(
    admin: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    signs = sys.modules["phlo_api.actions.signing"]._SIGNS
    monkeypatch.setitem(signs, "table_list_create", (None, "name"))
    request = _ask(admin, _step("table_list_create", **LIST)).json()
    refused = _decide(admin, request, run_all=True, ahead=True)
    assert "it takes their signature" in refused.text
    assert _read(admin, request)["state"] == "pending"


# -- what phlo remembers -------------------------------------------------------------------


def _kept(state: Any = "pending", asked_at: datetime | None = None, **more: Any) -> kept.Request:
    step = kept.Step(
        number=1,
        action="table_list_create",
        title="T",
        target=None,
        area="A",
        arguments=LIST,
        ends=False,
        sign_with=None,
        secrets=[],
        changes=[],
    )
    return kept.Request(
        id=more.pop("id", "r1"),
        title="T",
        why="W",
        asked_by="test:admin",
        asked_name="Admin",
        through="mcp",
        asked_at=asked_at or datetime.now(UTC),
        state=state,
        steps=[step],
        **more,
    )


def test_a_key_that_the_project_has_already_is_optional(root: Path, admin: TestClient) -> None:
    request = _ask(admin, _step("assistant.use.company", company="openai", model="m")).json()
    step = request["steps"][0]
    assert [(one["name"], one["required"]) for one in step["secrets"]] == [("key", False)]
    assert _decide(admin, request, secrets={"key": ""}).status_code == 202
    assert _finish(root, "assistant.use.company").get("key") is None


def test_what_nobody_decided_about_expires(root: Path) -> None:
    store = kept.RequestStore(root)
    store.add(_kept(asked_at=datetime.now(UTC) - timedelta(days=8)), None)
    found = store.find("r1")
    assert found is not None
    assert found.state == "expired"
    assert store.waiting(None) == 0


def test_a_stopped_api_does_not_leave_it_running(root: Path, monkeypatch: Any) -> None:
    store = kept.RequestStore(root)
    store.add(_kept("running"), None)
    store.change("r1", lambda one: setattr(one.steps[0], "state", "running"))
    found = store.find("r1")
    assert found is not None
    assert found.state == "running"
    monkeypatch.setattr(kept, "_ALIVE", timedelta(seconds=-1))
    cut = store.find("r1")
    assert cut is not None
    assert (cut.state, cut.steps[0].said) == ("failed", kept.CUT_OFF)


def _left_by_the_api(root: Path, job_state: str, *, cut_off: bool, steps: int = 1) -> None:
    """A request whose job went on when the API stopped."""
    job = host_store.ask(root, "services.restart", {"services": ["trino"]}, "test:admin")
    found = host_store.find(root, job.id)
    assert found is not None
    found.state = cast(Any, job_state)
    if job_state in host_store.OVER:
        found.finished_at = datetime.now(UTC) - timedelta(minutes=1)
    host_store.keep(root, found)
    one = _kept("running")
    first = one.steps[0]
    first.state, first.job = "running", job.id
    one.steps += [
        first.model_copy(update={"number": number, "state": "waiting", "job": None})
        for number in range(2, steps + 1)
    ]
    if cut_off:
        first.state, first.said = "failed", kept.CUT_OFF
        kept.end(one, "failed", None)
    kept.RequestStore(root).add(one, None)


@pytest.mark.parametrize("cut_off", [True, False])
@pytest.mark.parametrize(("job", "ends"), [("done", "done"), ("failed", "failed")])
def test_it_says_how_a_job_went_that_outlived_the_api(
    root: Path, admin: TestClient, job: str, ends: str, cut_off: bool
) -> None:
    _left_by_the_api(root, job, cut_off=cut_off)
    listed = admin.get("/api/v1/action-requests").json()["items"][0]
    assert (listed["state"], listed["steps"][0]["state"]) == (ends, ends)
    found = _read(admin, {"id": "r1"})
    assert (found["state"], found["steps"][0]["state"]) == (ends, ends)


def test_a_plan_can_go_on_after_a_step_that_started_the_api_again(
    root: Path, admin: TestClient
) -> None:
    _left_by_the_api(root, "done", cut_off=True, steps=2)
    listed = admin.get("/api/v1/action-requests").json()
    assert (listed["items"][0]["state"], listed["waiting"]) == ("paused", 1)
    assert [step["state"] for step in listed["items"][0]["steps"]] == ["done", "waiting"]


def _left_after_a_restart(root: Path, by: str) -> None:
    """A plan of two, whose first step started the API again, approved by someone."""
    _left_by_the_api(root, "done", cut_off=True, steps=2)

    def approved(one: kept.Request) -> None:
        one.run_all, one.decided_by = True, by
        one.steps[1].action, one.steps[1].arguments = "services.restart", {"services": ["trino"]}

    kept.RequestStore(root).change("r1", approved)


def test_what_was_approved_goes_on_once_after_a_restart(root: Path, admin: TestClient) -> None:
    me = _ask(admin, _step("services.restart", services=["postgres"])).json()["asked_by"]
    _left_after_a_restart(root, me)
    found = _read(admin, {"id": "r1"})
    assert (found["state"], found["interrupted"]) == ("paused", True)
    assert _decide(admin, found, "go_on").status_code == 202
    assert _decide(admin, found, "go_on").status_code == 409
    job = _until_true(lambda: _read(admin, found)["steps"][1]["job"])
    asked = [one.id for _, one in host_store.requests(root)]
    assert asked.count(job) == 1


def test_only_who_approved_it_has_it_go_on(root: Path, admin: TestClient) -> None:
    _left_after_a_restart(root, "someone:else")
    found = _read(admin, {"id": "r1"})
    assert _decide(admin, found, "go_on").status_code == 403
    assert _read(admin, found)["state"] == "paused"


def test_a_job_that_still_runs_is_not_called_a_failure(root: Path, admin: TestClient) -> None:
    _left_by_the_api(root, "running", cut_off=True, steps=2)
    found = _read(admin, {"id": "r1"})
    assert found["state"] == "running"
    assert [step["state"] for step in found["steps"]] == ["running", "waiting"]


def test_results_fill_the_arguments_of_later_steps() -> None:
    request = _kept("running")
    request.steps[0].result = {"items": [{"id": "a"}, {"id": "b"}]}
    given = {"one": {"$ref": "1.items.1.id"}, "many": [{"$ref": "1.items.0.id"}, "c"]}
    assert requests._filled(given, request) == {"one": "b", "many": ["a", "c"]}


def test_undo_has_a_way_back_only_when_all_of_it_does() -> None:
    from phlo_api.actions.back import way_back

    request = _kept("done")
    request.steps[0].state, request.steps[0].result = "done", {"id": "l1"}
    assert way_back(request) == [("table_list_delete", {"env": "dev", "list_id": "l1"})]
    other = request.steps[0].model_copy(update={"number": 2, "action": "table_list_delete"})
    request.steps.append(other)
    assert way_back(request) is None
