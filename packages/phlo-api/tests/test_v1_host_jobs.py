"""Administrators ask the host for what is on its list, and see how it went."""

import json
from collections import OrderedDict
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest
from phlo.audit.events import AuditPersistenceError
from phlo.capabilities import AuthResult
from phlo.hostjobs import health, store, usage
from security_test_support import authenticated_client

from phlo_api.api import operation_controls, v1_host_jobs

ASK = {"kind": "services.restart", "details": {"services": ["trino"]}}


def _helper(root, seen_at=None, **state):
    state = store.HelperState(
        seen_at=seen_at or datetime.now(UTC), version="1.2.3", process=1, **state
    )
    store.write_private(root / store.RECORDS / "helper.json", state.model_dump_json())


@pytest.fixture
def root(monkeypatch, tmp_path):
    monkeypatch.setattr(operation_controls, "_RATE_LIMITS", OrderedDict())
    monkeypatch.setenv("PHLO_PROJECT_PATH", str(tmp_path))
    return tmp_path


def test_as_many_requests_as_someone_asks_for(root):
    for _ in range(60):
        job = store.ask(root, "services.restart", ASK["details"], "ada")
        store.keep(root, job.model_copy(update={"state": "done"}))
    items = authenticated_client("admin").get("/api/v1/host-jobs?limit=60").json()["items"]
    assert len(items) == 60


def test_a_request_waits_for_the_host_and_then_shows_its_answer(root):
    client = authenticated_client("admin")
    _helper(root)
    asked = client.post("/api/v1/host-jobs", json=ASK)
    assert asked.status_code == 202, asked.text
    job = asked.json()
    assert (job["state"], job["title"]) == ("waiting", "Restart services")

    listed = client.get("/api/v1/host-jobs").json()
    assert listed["helper"] == {"running": True, "version": "1.2.3"}
    assert [item["id"] for item in listed["items"]] == [job["id"]]
    assert '"operation":"host_jobs.services.restart"' in (
        (root / ".phlo/audit/operations.jsonl").read_text().replace(" ", "")
    )

    [(name, _)] = store.requests(root)
    answered = store.Job(
        **{key: value for key, value in job.items() if key not in {"title", "left_alone"}}
    )
    answered.state, answered.said = "failed", "Trino did not start."
    store.keep(root, answered)
    store.discard(root, name)
    (root / store.RECORDS / f"{job['id']}.log").write_text("Restarting\nTrino is slow\n")
    one = client.get(f"/api/v1/host-jobs/{job['id']}?last=1").json()
    assert (one["state"], one["said"]) == ("failed", "Trino did not start.")
    assert one["lines"] == ["Trino is slow"]


def test_a_request_names_who_asked_by_their_address(root, monkeypatch):
    who = {"subject": "3f1c", "name": "ada@example.com", "scopes": ["admin"]}
    monkeypatch.setattr(v1_host_jobs, "require_scope", lambda *_: who)
    _helper(root)
    asked = authenticated_client("admin").post("/api/v1/host-jobs", json=ASK)
    assert asked.json()["asked_by"] == "ada@example.com"


def _sealed(monkeypatch, emit):
    monkeypatch.setattr(operation_controls, "audit_enabled", lambda: True)
    monkeypatch.setattr(
        operation_controls.EnforcementContext,
        "get_instance",
        classmethod(lambda cls: SimpleNamespace(audit_emitter=SimpleNamespace(emit=emit))),
    )


def test_the_audit_log_names_what_was_changed_and_never_its_value(root, monkeypatch):
    events = []
    _sealed(monkeypatch, lambda event, *, require_durable: events.append(event))
    client = authenticated_client("admin")
    _helper(root)
    ask = {"kind": "secrets.set", "details": {"name": "MY_KEY", "value": "s3cret-value"}}

    assert client.post("/api/v1/host-jobs", json=ask).status_code == 202
    assert (
        client.get("/api/v1/host-looks/secrets.look").status_code == 200
    )  # A look is not a change.

    [event] = events
    assert (event.action, event.resource_id) == ("secrets.set", "MY_KEY")
    assert (event.event_type, event.outcome) == ("mutation", "asked")
    assert "s3cret-value" not in json.dumps(event.to_dict())


def test_nothing_is_asked_that_the_audit_log_cannot_keep(root, monkeypatch):
    def refuse(event, *, require_durable):
        assert require_durable
        raise AuditPersistenceError("full")

    _sealed(monkeypatch, refuse)
    _helper(root)

    response = authenticated_client("admin").post("/api/v1/host-jobs", json=ASK)

    assert response.status_code == 503, response.text
    assert list(store.requests(root)) == []


def test_a_job_that_nobody_will_finish_says_so(root):
    client = authenticated_client("admin")
    _helper(root)
    job = client.post("/api/v1/host-jobs", json=ASK).json()
    assert job["left_alone"] is False
    _helper(root, seen_at=datetime.now(UTC) - timedelta(minutes=1))  # It was killed.
    assert client.get(f"/api/v1/host-jobs/{job['id']}").json()["left_alone"] is True
    [listed] = client.get("/api/v1/host-jobs").json()["items"]
    assert listed["left_alone"] is True


def test_nothing_is_kept_for_a_host_that_is_not_there(root):
    client = authenticated_client("admin")
    assert client.get("/api/v1/host-jobs").json()["helper"]["running"] is False
    for state in ({}, {"seen_at": datetime.now(UTC) - timedelta(minutes=2)}, {"leaving": True}):
        if state:
            _helper(root, **state)
        refused = client.post("/api/v1/host-jobs", json=ASK)
        assert refused.status_code == 409
        assert "phlo helper start" in refused.text
    assert not list(store.requests(root))


@pytest.mark.parametrize(
    "body",
    [
        {"kind": "shell", "details": {"command": "ls"}},
        {"kind": "services.restart", "details": {"services": ["--volumes"]}},
    ],
)
def test_only_what_is_on_the_list_can_be_asked_for(root, body):
    _helper(root)
    assert authenticated_client("admin").post("/api/v1/host-jobs", json=body).status_code == 422
    assert not list(store.requests(root))


@pytest.mark.parametrize(
    "kind", ["access.change", "changes.live", "changes.try", "changes.undo", "tries.discard"]
)
def test_what_has_a_route_of_its_own_is_not_taken_here(root, kind):
    _helper(root)
    body = {"kind": kind, "details": {}}
    refused = authenticated_client("admin").post("/api/v1/host-jobs", json=body)
    assert refused.status_code == 422
    assert "route of its own" in refused.text
    assert not list(store.requests(root))


def test_the_second_factor_is_needed_to_stop_asking_for_it(root, monkeypatch):
    _helper(root)
    client = authenticated_client("admin")

    def ask(change):
        body = {"kind": "settings.set", "details": {"changes": [change]}}
        return client.post("/api/v1/host-jobs", json=body)

    assert ask("api.second_factor=true").status_code == 202
    monkeypatch.setattr("phlo_api.second_factor.needs_second_factor", lambda: True)
    nobody = AuthResult(authenticated=False, reason_code="no_session")
    monkeypatch.setattr("phlo_api.second_factor.authenticate_request", lambda _request: nobody)
    refused = ask("api.second_factor=false")
    assert refused.status_code == 403
    assert refused.json()["error"]["code"] == "second_factor_required"
    assert ask("api.audit=true").status_code == 202
    odd = {"kind": "settings.set", "details": {"changes": 123}}
    assert client.post("/api/v1/host-jobs", json=odd).status_code == 422


def test_alerts_say_where_they_go_without_the_secret(root):
    client = authenticated_client("admin")
    file = root / "phlo.yaml"
    file.write_text("name: demo\n")
    off = {"on": False, "to": None, "by_hand": False, "away": False, "observatory": False}
    assert client.get("/api/v1/alerts").json() == off
    file.write_text("name: demo\nalerts: ${ALERTS_URL}\n")
    now = datetime.now(UTC)
    job = store.Job(
        id="a" * 32,
        kind="alerts.on",
        details={"place": "slack", "values": None},
        asked_by="x",
        asked_at=now,
    )
    job.state, job.result = "done", {"label": "slack (https://hooks.slack.com)"}
    store.keep(root, job)
    # Turned on in Observatory after that, which has no address.
    here = {"id": "b" * 32, "details": {"place": "observatory"}, "result": {"label": "Observatory"}}
    store.keep(root, job.model_copy(update=here | {"asked_at": now + timedelta(seconds=1)}))
    on = {**off, "on": True, "to": "slack (https://hooks.slack.com)", "away": True}
    assert client.get("/api/v1/alerts").json() == on
    file.write_text("name: demo\nalerts: [observatory, '${ALERTS_URL}']\n")
    assert client.get("/api/v1/alerts").json() == {**on, "observatory": True}
    file.write_text("name: demo\nalerts: observatory\n")
    assert client.get("/api/v1/alerts").json() == {**off, "on": True, "observatory": True}
    file.write_text("name: demo\nalerts: https://example.org/hook\n")
    assert client.get("/api/v1/alerts").json() == {**on, "to": None, "by_hand": True}
    # The address of the page, with a filter that the page does not know.
    file.write_text("name: demo\nalerts:\n  to: ${ALERTS_URL}\n  events: [run_failed]\n")
    assert client.get("/api/v1/alerts").json() == {**on, "to": None, "by_hand": True}


@pytest.mark.parametrize("who", ["viewer", "operator"])
def test_only_an_administrator_asks_or_looks(root, who):
    _helper(root)
    client = authenticated_client(who)
    assert client.post("/api/v1/host-jobs", json=ASK).status_code == 403
    assert client.get("/api/v1/host-jobs").status_code == 403
    assert client.get("/api/v1/alerts").status_code == 403
    assert client.get(f"/api/v1/host-jobs/{'0' * 32}").status_code == 403


@pytest.mark.parametrize("job_id", ["0" * 32, "helper", "..%2Fhelper"])
def test_an_unknown_request_is_not_found(root, job_id):
    _helper(root)
    assert authenticated_client("admin").get(f"/api/v1/host-jobs/{job_id}").status_code == 404


def test_the_services_are_read_once_someone_looks(root):
    client = authenticated_client("viewer")
    assert client.get("/api/v1/host-services").json() == {"seen_at": None, "items": []}
    assert (root / usage._MARK).exists()
    now = datetime.now(UTC)
    service = usage.ServiceUsage(
        service="trino",
        running=True,
        mark="ok",
        since=now,
        memory_bytes=5,
        page=usage.ServicePage(
            title="Trino",
            port=1,
            path="/",
            scheme="http",
            open_to_others=False,
            public_url=None,
            first=None,
            password=None,
            inside=True,
            own=False,
        ),
    )
    seen = usage.Usage(seen_at=now, services=[service])
    file = root / store.RECORDS / "services.json"
    store.write_private(file, seen.model_dump_json())
    reading = {"at": now.isoformat(), "services": {"trino": ["bad", 5, 1.5]}}
    store.write_private(root / store.RECORDS / "services-history.jsonl", json.dumps(reading))
    [trino] = client.get("/api/v1/host-services").json()["items"]
    assert (trino["memory_bytes"], trino["close_to_limit"]) == (5, False)
    assert (trino["stopped"], trino["can_stop"], trino["carries_pages"]) == (False, False, False)
    [point] = trino["history"]
    assert (point["mark"], point["memory_bytes"], point["cpu_percent"]) == ("bad", 5, 1.5)
    seen.seen_at = now - timedelta(hours=1)
    store.write_private(file, seen.model_dump_json())
    assert client.get("/api/v1/host-services").json()["items"] == []


def test_everyone_who_sees_the_services_sees_how_full_the_computer_is(root):
    client = authenticated_client("viewer")
    nothing = {"seen_at": None, "mark": "unknown", "machines": []}
    assert client.get("/api/v1/host-health", params={"look": False}).json() == nothing
    assert not (root / usage._MARK).exists()
    assert client.get("/api/v1/host-health").json() == nothing
    assert (root / usage._MARK).exists()
    now = datetime.now(UTC)
    computer = health.Machine(
        id="computer",
        cores=8,
        memory=health.Memory(total_bytes=16, used_bytes=6, mark="ok"),
        processor=health.Processor(),
        disks=[health.Disk(id="project", total_bytes=500, free_bytes=20, mark="warn")],
    )
    seen = health.Health(seen_at=now, machines=[computer])
    health.keep_health(root, seen)
    point = {"at": now.isoformat(), "memory_bytes": 7, "free_bytes": {"project": 20}}
    reading = {"at": now.isoformat(), "machines": {"computer": point}}
    store.write_private(root / store.RECORDS / "services-history.jsonl", json.dumps(reading))
    answer = client.get("/api/v1/host-health").json()
    [machine] = answer["machines"]
    assert (answer["mark"], machine["mark"], machine["processor"]["percent"]) == (
        "warn",
        "warn",
        None,
    )
    [past] = machine["history"]
    assert (past["memory_bytes"], past["free_bytes"]) == (7, {"project": 20})
    seen.seen_at = now - timedelta(hours=1)
    health.keep_health(root, seen)
    assert client.get("/api/v1/host-health").json() == nothing


def test_a_look_waits_for_the_host_and_then_has_its_answer(root):
    client = authenticated_client("admin")
    _helper(root)
    first = client.get("/api/v1/host-looks/backups.look").json()
    assert (first["looking"], first["seen_at"], first["result"]) == (True, None, None)
    [(name, asked)] = store.requests(root)
    job = store.Job(**asked.model_dump())
    job.state, job.finished_at, job.result = "done", datetime.now(UTC), {"backups": []}
    job.version = "1.2.3"
    store.keep(root, job)
    store.discard(root, name)
    then = client.get("/api/v1/host-looks/backups.look").json()
    assert (then["looking"], then["result"]) == (False, {"backups": []})


def test_a_look_can_be_at_one_thing(root):
    client = authenticated_client("admin")
    _helper(root)
    look = "/api/v1/host-looks/tools.add.look"
    assert client.get(look, params={"name": "superset"}).status_code == 200
    [(_, asked)] = store.requests(root)
    assert asked.details == {"name": "superset"}
    assert client.get(look).status_code == 422
    assert client.get(look, params={"name": "--yes"}).status_code == 422
    assert client.get("/api/v1/host-looks/tools.look", params={"name": "a"}).status_code == 422


def test_a_look_can_be_at_packages(root):
    client = authenticated_client("admin")
    _helper(root)
    look = "/api/v1/host-looks/packages.add.look"
    assert client.get(look, params={"packages": ["lxml", "pandas>=2"]}).status_code == 200
    [(_, asked)] = store.requests(root)
    assert asked.details == {"packages": ["lxml", "pandas>=2"]}
    assert client.get(look).status_code == 422
    assert client.get(look, params={"packages": "--yes"}).status_code == 422


def test_only_administrators_look_and_only_at_what_is_listed(root):
    _helper(root)
    assert authenticated_client("admin").get("/api/v1/host-looks/alerts.off").status_code == 404
    assert authenticated_client("viewer").get("/api/v1/host-looks/backups.look").status_code == 403
    assert not list(store.requests(root))


def test_the_audit_log_names_roles_and_not_groups_of_the_sign_in_service(root, monkeypatch):
    events = []
    _sealed(monkeypatch, lambda event, *, require_durable: events.append(event))
    monkeypatch.setattr(operation_controls, "roles_in_use", lambda _principal: ("data_team",))
    _helper(root)

    assert authenticated_client("admin").post("/api/v1/host-jobs", json=ASK).status_code == 202

    assert [event.actor_roles for event in events] == [("data_team",)]
