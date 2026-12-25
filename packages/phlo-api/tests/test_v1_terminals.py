"""An administrator gets a terminal of their own, only from Observatory, only where it is on."""

import json
from collections import OrderedDict
from datetime import UTC, datetime

import pytest
from phlo.hostjobs import store, terminals
from security_test_support import authenticated_client

from phlo_api.api import operation_controls, v1_terminals

WHERE = "/api/v1/host-terminals"
SIZE = {"columns": 90, "rows": 20}
ON = "terminal:\n  enabled: true\n"


@pytest.fixture
def root(monkeypatch, tmp_path):
    monkeypatch.setattr(operation_controls, "_RATE_LIMITS", OrderedDict())
    monkeypatch.setattr(v1_terminals, "_OPENS_WITHIN", 0.2)
    monkeypatch.setattr(operation_controls, "get_authorization_mode", lambda: "required")
    monkeypatch.setenv("PHLO_PROJECT_PATH", str(tmp_path))
    (tmp_path / "phlo.yaml").write_text(ON)
    state = store.HelperState(seen_at=datetime.now(UTC), version="1.2.3", process=1)
    store.write_private(tmp_path / store.RECORDS / "helper.json", state.model_dump_json())
    return tmp_path


def _keep(root, asked_by, name="a", said=b"$ ls\n", **how):
    now = datetime.now(UTC)
    one = terminals.Terminal(id=name * 32, asked_by=asked_by, opened_at=now, seen_at=now, **how)
    terminals.keep(root, one)
    store.write_private(root / terminals.ASKED / f"{one.id}.typed", "")
    if said:
        terminals.part(root, one.id, 0).write_bytes(said)
    return one.id


def _typed(root, terminal_id):
    text = (root / terminals.ASKED / f"{terminal_id}.typed").read_text()
    return [json.loads(line) for line in text.splitlines()]


def _me(client, root):
    """How the API calls the person who asks."""
    client.post(WHERE, json=SIZE)
    [opening] = terminals.openings(root)
    return opening.asked_by


def test_the_host_is_asked_for_one_and_the_audit_log_says_who(root):
    client = authenticated_client("admin")
    answer = client.post(WHERE, json=SIZE)
    # Nothing on this host opens it.
    assert (answer.status_code, "did not open" in answer.text) == (409, True)
    [opening] = terminals.openings(root)
    assert opening.size == terminals.Size(**SIZE)
    log = (root / ".phlo/audit/operations.jsonl").read_text()
    assert "host_terminals.open" in log and opening.asked_by in log


def test_someone_types_and_reads_in_their_own_only(root):
    client = authenticated_client("admin")
    mine = _keep(root, _me(client, root), "a", ended_at=datetime.now(UTC), said=b"$ ls\n")
    theirs = _keep(root, "someone-else", "b")
    read = client.get(f"{WHERE}/{mine}/output")
    assert (read.content, read.headers["phlo-terminal-start"]) == (b"$ ls\n", "0")
    assert client.get(f"{WHERE}/{mine}/output?start=5").status_code == 204
    assert client.post(f"{WHERE}/{mine}/input", json={"typed": "x"}).status_code == 409
    for answer in (
        client.get(f"{WHERE}/{theirs}/output"),
        client.post(f"{WHERE}/{theirs}/input", json={"typed": "x"}),
        client.delete(f"{WHERE}/{theirs}"),
        client.delete(f"{WHERE}/..%2Fhelper"),
    ):
        assert answer.status_code == 404
    assert _typed(root, theirs) == []


def test_what_is_typed_goes_to_the_host_in_order(root):
    client = authenticated_client("admin")
    mine = _keep(root, _me(client, root))
    _keep(root, "someone-else", "b")
    assert client.post(f"{WHERE}/{mine}/input", json={"typed": "ls\n"}).status_code == 204
    assert client.post(f"{WHERE}/{mine}/input", json={"size": SIZE}).status_code == 204
    assert client.delete(f"{WHERE}/{mine}").status_code == 204
    assert _typed(root, mine) == [{"typed": "ls\n"}, {"size": SIZE}, {"close": True}]
    listed = client.get(WHERE).json()
    assert (listed["on"], listed["helper_running"], listed["signed_in"]) == (True, True, True)
    assert [item["id"] for item in listed["items"]] == [mine]


def test_the_page_hears_why_one_ended(root):
    client = authenticated_client("admin")
    me, now = _me(client, root), datetime.now(UTC)
    off = "Terminals were turned off."
    terminal = _keep(root, me, "a", said=b"", ended_at=now)
    client.get(f"{WHERE}/{terminal}/output")
    path = root / terminals.SAID / f"{terminal}.json"
    path.write_text(json.dumps({**json.loads(path.read_text()), "said": off}))
    assert client.get(f"{WHERE}/{terminal}/output").headers["phlo-terminal-said"] == off


@pytest.mark.parametrize("name", ["viewer", "analyst", "operator"])
def test_only_administrators_get_one(root, name):
    client = authenticated_client(name)
    assert client.get(WHERE).status_code == 403
    assert client.post(WHERE, json=SIZE).status_code == 403
    assert not list(terminals.openings(root))


def test_nothing_opens_while_they_are_off(root):
    client = authenticated_client("admin")
    mine = _keep(root, _me(client, root))
    (root / "phlo.yaml").write_text("name: shop\n")
    assert client.get(WHERE).json() == {
        "on": False,
        "helper_running": True,
        "can_start_helper": False,
        "signed_in": True,
        "not_from_here": "Open Observatory there, at an address like localhost.",
        "items": [],
    }
    refused = client.post(WHERE, json=SIZE)
    assert (refused.status_code, "terminal.enabled=true" in refused.text) == (409, True)
    assert client.get(f"{WHERE}/{mine}/output").status_code == 409
    assert client.post(f"{WHERE}/{mine}/input", json={"typed": "x"}).status_code == 409


def test_another_website_gets_nothing(root):
    client = authenticated_client("admin")
    answer = client.post(WHERE, json=SIZE, headers={"origin": "https://elsewhere.example"})
    assert answer.status_code == 403
    assert not list(terminals.openings(root))


@pytest.mark.parametrize(
    ("host", "page", "opens"),
    [
        ("localhost:4000", "localhost:3001", True),
        ("phlo-api:4000", "192.168.1.20:3001", True),
        ("phlo-api:4000", "[::1]:3001", True),
        ("phlo-api:4000", "nas.local", True),
        ("phlo-api:4000", "elsewhere.example:3001", False),
        ("elsewhere.example:4000", None, False),
        ("localhost.elsewhere.example", None, False),
    ],
)
def test_without_sign_in_a_name_a_website_could_have_opens_none(
    root, monkeypatch, host, page, opens
):
    """A website can point its own name at this computer, and then it is no other website."""
    monkeypatch.setattr(v1_terminals, "signed_in", lambda _auth: False)
    headers = {"host": host, **({"phlo-page-host": page} if page else {})}
    answer = authenticated_client("admin").post(WHERE, json=SIZE, headers=headers)
    assert answer.status_code == (409 if opens else 403)
    assert bool(list(terminals.openings(root))) is opens


def test_everyone_is_the_same_person_where_nobody_signs_in(root, monkeypatch):
    monkeypatch.setattr(operation_controls, "get_authorization_mode", lambda: "optional")
    assert authenticated_client("admin").get(WHERE).json()["signed_in"] is False


def test_only_so_many_are_open(root):
    for number in range(terminals.MOST_OPEN):
        _keep(root, "someone-else", str(number))
    refused = authenticated_client("admin").post(WHERE, json=SIZE)
    assert (refused.status_code, "open already" in refused.text) == (409, True)
