"""A shell and a password go only to a page that nobody at another computer can have open."""

from collections import OrderedDict
from datetime import UTC, datetime, timedelta

import pytest
from phlo.hostjobs import store, usage
from security_test_support import authenticated_client

from phlo_api.api import operation_controls, page_origin

JOBS = "/api/v1/host-jobs"
SHOW = {"kind": "secrets.show", "details": {"name": "TOKEN"}}
HERE = {"host": "phlo-api:4000", "phlo-page-host": "localhost:3001"}


@pytest.fixture
def root(monkeypatch, tmp_path):
    monkeypatch.setattr(operation_controls, "_RATE_LIMITS", OrderedDict())
    monkeypatch.setattr(operation_controls, "get_authorization_mode", lambda: "required")
    monkeypatch.setattr(page_origin, "signed_in", lambda _auth: False)
    monkeypatch.setenv("PHLO_PROJECT_PATH", str(tmp_path))
    state = store.HelperState(seen_at=datetime.now(UTC), version="1.2.3", process=1)
    store.write_private(tmp_path / store.RECORDS / "helper.json", state.model_dump_json())
    _seen(tmp_path, None)
    return tmp_path


def _seen(root, others_can, ago=timedelta(0)):
    seen = usage.Usage(seen_at=datetime.now(UTC) - ago, services=[], others_can=others_can)
    store.write_private(root / store.RECORDS / "services.json", seen.model_dump_json())


@pytest.mark.parametrize("kind", ["secrets.show", "connect.show", "terminal.on"])
def test_the_lakehouses_own_computer_gets_them(root, kind):
    details = {"secrets.show": {"name": "TOKEN"}, "connect.show": {"client": "duckdb"}}
    body = {"kind": kind, "details": details.get(kind, {})}
    origin = {"phlo-page-origin": "http://localhost:3001"}
    answer = authenticated_client("admin").post(JOBS, json=body, headers={**HERE, **origin})
    assert answer.status_code == 202
    assert authenticated_client("viewer").post(JOBS, json=body, headers=HERE).status_code == 403


@pytest.mark.parametrize(
    "headers",
    [
        # Another computer, by its address or by a name that this network gives out.
        {"phlo-page-host": "192.168.1.20:3001"},
        {"phlo-page-host": "nas.local:3001"},
        # A website that points its own name at this computer.
        {"phlo-page-host": "elsewhere.example:3001"},
        {"host": "elsewhere.example:4000"},
        # Another website that sends the browser here.
        {"phlo-page-origin": "https://elsewhere.example"},
        {"origin": "http://localhost:3001"},
        # Something in between, with people of its own.
        {"phlo-page-passed-on": "x-forwarded-for"},
        {"x-forwarded-for": "192.168.1.20"},
        # An Observatory that does not say where its page is open.
        {"phlo-page-host": ""},
    ],
)
def test_nobody_else_gets_them(root, headers):
    client = authenticated_client("admin")
    answer = client.post(JOBS, json=SHOW, headers={**HERE, **headers})
    assert (answer.status_code, not list(store.requests(root))) == (403, True)


def test_they_are_kept_back_when_the_host_says_that_others_can_open_it(root, monkeypatch):
    client = authenticated_client("admin")
    where = "/api/v1/host-terminals"
    assert client.get(where, headers=HERE).json()["not_from_here"] is None
    _seen(root, "Other computers can reach observatory.")
    refused = client.post(JOBS, json=SHOW, headers=HERE)
    assert (refused.status_code, "can reach observatory" in refused.text) == (403, True)
    assert client.get(where, headers=HERE).json()["not_from_here"] == (
        "Other computers can reach observatory."
    )
    monkeypatch.setattr(usage, "_WAIT_FOR_ONE", 0.1)
    # What was so four minutes ago may have changed since.
    _seen(root, None, ago=timedelta(minutes=4))
    assert client.post(JOBS, json=SHOW, headers=HERE).status_code == 403
    (root / store.RECORDS / "services.json").unlink()
    assert client.post(JOBS, json=SHOW, headers=HERE).status_code == 403


def test_someone_who_signed_in_may_come_through_the_sign_in(root, monkeypatch):
    monkeypatch.setattr(page_origin, "signed_in", lambda _auth: True)
    client = authenticated_client("admin")
    through = {**HERE, "phlo-page-passed-on": "x-forwarded-for"}
    assert client.post(JOBS, json=SHOW, headers=through).status_code == 202


def test_a_password_is_read_only_where_it_may_be_asked_for(root):
    client = authenticated_client("admin")
    job = client.post(JOBS, json=SHOW, headers=HERE).json()
    where = f"{JOBS}/{job['id']}"
    assert client.get(where, headers=HERE).status_code == 200
    elsewhere = {**HERE, "phlo-page-host": "elsewhere.example:3001"}
    assert client.get(where, headers=elsewhere).status_code == 403
    # What says nothing secret stays readable from anywhere.
    other = client.post(JOBS, json={"kind": "services.ports"}, headers=elsewhere).json()
    assert client.get(f"{JOBS}/{other['id']}", headers=elsewhere).status_code == 200
