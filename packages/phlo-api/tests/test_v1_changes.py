"""Changes to models over HTTP: written, reviewed, and handed to the host."""

from __future__ import annotations

import copy
import json
from collections import OrderedDict
from datetime import UTC, datetime
from types import SimpleNamespace
from typing import TYPE_CHECKING, Any

import pytest
import security_test_support
from phlo.asks import AskStore
from phlo.capabilities.authentication import NO_AUTH_EMAIL
from phlo.capabilities.model_promotion import ModelPromotionInvalid, PromotedFile
from phlo.changes import live, model_files, records
from phlo.hostjobs import store
from phlo.rbac.models import CanonicalAction
from phlo.security.enforcement import EnforcementContext
from phlo.tries.compare import TableComparison
from phlo.tries.records import TryRecord, reserve_name, write_record
from security_test_support import authenticated_client
from test_v1_transform import _node

from phlo_api import security_manifest
from phlo_api.api import operation_controls, v1_assets, v1_changes

if TYPE_CHECKING:
    from pathlib import Path

MODEL = "customer_dimension"
FILE = "domains/customer360/transform/customer360/customer_dimension.sql"
BEFORE = "select 1 as id\n"
AFTER = "select 2 as id\n"


@pytest.fixture
def root(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    file = tmp_path / FILE
    file.parent.mkdir(parents=True)
    file.write_text(BEFORE)
    node = copy.deepcopy(_node())
    for entry in node["metadataEntries"]:
        if entry["label"] == "transform_workspace":
            entry["text"] = str(tmp_path)

    async def nodes(request, env, **kwargs):
        return [node]

    monkeypatch.setattr(v1_assets, "_asset_nodes", nodes)
    monkeypatch.setattr(model_files, "model_folders", lambda root: [file.parent.resolve()])
    monkeypatch.setattr(operation_controls, "_RATE_LIMITS", OrderedDict())
    monkeypatch.setenv("PHLO_PROJECT_PATH", str(tmp_path))
    monkeypatch.setenv(
        "PHLO_V1_ENVIRONMENTS",
        json.dumps({"dev": {"dagster_location": "phlo", "nessie_ref": "main"}}),
    )
    monkeypatch.setitem(
        security_test_support._ACTIONS_BY_PRINCIPAL,
        "admin",
        security_test_support._ADMIN_ACTIONS | {CanonicalAction.ASSET_MANAGE.value},
    )
    return tmp_path


def _helper(root: Path) -> None:
    state = store.HelperState(seen_at=datetime.now(UTC), version="1", process=1)
    store.write_private(root / store.RECORDS / "helper.json", state.model_dump_json())


def _write(client, **more):
    body = {"model": MODEL, "sql": AFTER, **more}
    answer = client.post("/api/v1/changes?env=dev", json=body)
    assert answer.status_code == 201, answer.text
    return answer.json()


def test_a_change_is_written_beside_the_model(root: Path) -> None:
    client = authenticated_client("operator")
    source = client.get(f"/api/v1/transform/models/{MODEL}/source?env=dev").json()
    assert (source["path"], source["sql"], source["fixed_because"]) == (FILE, BEFORE, None)

    # The lists show the engine's own name for a model too.
    by_name = client.get("/api/v1/transform/models/customer360.customer_dimension/source?env=dev")
    assert by_name.json() == source

    same = client.post("/api/v1/changes?env=dev", json={"model": MODEL, "sql": BEFORE})
    assert same.status_code == 422
    change = _write(client, note="Count refunds")
    assert (change["state"], change["added"], change["removed"]) == ("draft", 1, 1)
    assert (root / FILE).read_text() == BEFORE

    listed = client.get(f"/api/v1/changes?env=dev&model={MODEL}").json()
    assert [item["id"] for item in listed["items"]] == [change["id"]]
    assert client.get("/api/v1/changes?env=dev&model=other").json()["items"] == []
    viewer = authenticated_client("viewer")
    assert viewer.get(f"/api/v1/changes/{change['id']}?env=dev").status_code == 200
    refused = viewer.post("/api/v1/changes?env=dev", json={"model": MODEL, "sql": AFTER})
    assert refused.status_code == 403


def test_an_old_offer_of_the_chat_does_not_lose_newer_work(root: Path) -> None:
    client = authenticated_client("admin")
    file = {"path": FILE, "model": MODEL, "before": BEFORE, "content": AFTER}
    offer = {"kind": "models", "why": "It helps.", "files": [file | {"added": 1, "removed": 1}]}
    asks = AskStore(root)
    ask = asks.begin(
        env="dev",
        kind="chat",
        person="test:admin",
        role=None,
        chat="c1",
        given={"text": "Fix it"},
        provider="own",
        model="words",
    )
    asks.end(
        ask,
        "done",
        said="Here.",
        result={"offers": [offer | {"dismissed": False, "change": None, "job": None}]},
    )
    do = f"/api/v1/assistant/asks/{ask}/offers/0/do?env=dev"

    (root / FILE).write_text("select 3 as id\n")
    refused = client.post(do, json={"keep": True})
    assert refused.status_code == 409, refused.text
    assert "changed since this was written" in refused.text
    assert client.get("/api/v1/changes?env=dev").json()["items"] == []

    (root / FILE).write_text(BEFORE)
    kept = client.post(do, json={"keep": True})
    assert kept.status_code == 202, kept.text
    change = kept.json()["result"]["offers"][0]["change"]
    assert client.get(f"/api/v1/changes/{change}?env=dev").json()["contents"][0]["content"] == AFTER


def test_two_people_do_not_overwrite_each_other(root: Path) -> None:
    client = authenticated_client("operator")
    change = _write(client)
    url = f"/api/v1/changes/{change['id']}?env=dev"
    refused = client.put(url, json={"digest": "0" * 64, "note": "x"})
    assert refused.status_code == 409
    elsewhere = client.put(url, json={"digest": change["digest"], "contents": {"phlo.yaml": "x"}})
    assert elsewhere.status_code == 422

    (root / FILE).write_text("select 9 as id\n")
    assert client.get(url).json()["contents"][0]["moved"] is True
    taken = client.put(url, json={"digest": change["digest"], "take_live": True}).json()
    assert taken["contents"][0]["before"] == "select 9 as id\n"
    assert taken["contents"][0]["moved"] is False

    # Too large to keep: refused, and the change stays as it was.
    (root / FILE).write_text("-- " + "x" * records.MAX_FILE_BYTES)
    large = client.put(url, json={"digest": taken["digest"], "take_live": True})
    assert large.status_code in (409, 422), large.text
    assert client.get(url).json()["contents"][0]["before"] == "select 9 as id\n"


def test_a_change_cannot_be_edited_into_more_than_its_record_holds(
    root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    client = authenticated_client("operator")
    change = _write(client)
    url = f"/api/v1/changes/{change['id']}?env=dev"
    monkeypatch.setattr(records, "MAX_TEXT", 100)
    # Counted as it is stored, where these take three bytes each.
    much = {"digest": change["digest"], "contents": {FILE: "\u2026" * 40}}
    refused = client.put(url, json=much)
    assert refused.status_code == 422, refused.text
    assert client.get(url).json()["contents"][0]["content"] == AFTER

    # Nor by what the live file says now.
    (root / FILE).write_text("-- " + "x" * 100)
    live_text = {"digest": change["digest"], "take_live": True}
    assert client.put(url, json=live_text).status_code == 422
    assert client.get(url).json()["contents"][0]["before"] == BEFORE


def test_what_a_change_left_out_counts_towards_what_its_record_holds(
    root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _queries_become_models(monkeypatch)
    client = authenticated_client("operator")
    aside = {"name": "repeat", "sql": "select 3 -- " + "x" * 100}
    new = {"name": "weeks", "sql": "select 1 as id", "left_out": [aside]}
    monkeypatch.setattr(records, "MAX_TEXT", 100)
    refused = client.post("/api/v1/changes/new-model?env=dev", json=new)
    assert refused.status_code == 422, refused.text
    assert "too much for one change" in refused.text
    assert client.get("/api/v1/changes?env=dev").json()["items"] == []


def test_the_first_change_that_goes_live_drops_the_kept_lists(
    root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    client = authenticated_client("operator")
    change = _write(client)
    url = f"/api/v1/changes/{change['id']}?env=dev"
    dropped: list[int] = []
    monkeypatch.setattr(v1_changes, "forget_tables", lambda: dropped.append(1))
    client.get(url)
    assert dropped == []

    found = records.find(root, change["id"])
    assert found is not None
    live.put_live(root, found, by="mia")
    client.get(url)
    client.get(url)
    assert dropped == [1]


def test_someone_else_approves_exactly_what_they_saw(root: Path) -> None:
    author = authenticated_client("admin")
    change = _write(author)
    base = f"/api/v1/changes/{change['id']}"
    asked = author.post(f"{base}/ask?env=dev").json()
    assert asked["state"] == "review"
    assert asked["cannot_approve"]
    yes = {"approved": True, "digest": asked["digest"]}
    assert author.post(f"{base}/review?env=dev", json=yes).status_code == 409

    ben = {"x-test-subject": "ben"}
    approved = author.post(f"{base}/review?env=dev", json=yes, headers=ben).json()
    assert (approved["state"], approved["decision"]["by"]) == ("approved", "ben")
    said = author.post(f"{base}/comments?env=dev", json={"text": "Nice"}, headers=ben).json()
    assert said["comments"][0]["text"] == "Nice"
    edited = author.put(
        f"{base}?env=dev",
        json={"digest": said["digest"], "contents": {FILE: "select 3 as id\n"}},
    ).json()
    assert (edited["state"], edited["decision"]["outdated"]) == ("review", True)


def test_without_sign_in_nobody_waits_for_someone_else(root: Path) -> None:
    client = authenticated_client("admin")
    everyone = {"x-test-subject": NO_AUTH_EMAIL}
    body = {"model": MODEL, "sql": AFTER}
    change = client.post("/api/v1/changes?env=dev", json=body, headers=everyone).json()
    base = f"/api/v1/changes/{change['id']}"
    asked = client.post(f"{base}/ask?env=dev", headers=everyone).json()
    assert asked["cannot_approve"] is None
    yes = {"approved": True, "digest": asked["digest"]}
    approved = client.post(f"{base}/review?env=dev", json=yes, headers=everyone)
    assert approved.json()["state"] == "approved"


def test_the_host_is_asked_and_its_answer_shown(root: Path) -> None:
    client = authenticated_client("admin")
    change = _write(client)
    base = f"/api/v1/changes/{change['id']}"
    assert client.post(f"{base}/try?env=dev").status_code == 409
    _helper(root)
    asked = client.post(f"{base}/try?env=dev")
    assert asked.status_code == 202, asked.text
    assert asked.json()["details"] == {"change": change["id"]}
    assert client.get(f"{base}?env=dev").json()["job"]["state"] == "waiting"
    # One thing at a time for one change.
    assert client.post(f"{base}/live?env=dev").status_code == 409
    [(name, _)] = store.requests(root)
    store.discard(root, name)

    kept = records.get(root, change["id"])
    live.put_live(root, kept, by="ben")
    shown = client.get(f"{base}?env=dev").json()
    # The host is not at it, and never said that it was finished.
    assert (shown["state"], shown["live"]["build"]) == ("live", "failed")
    assert client.post(f"{base}/ask?env=dev").status_code == 409
    assert client.post(f"{base}/undo?env=dev").status_code == 202


def test_a_try_is_shown_with_its_change(
    root: Path, monkeypatch: pytest.MonkeyPatch, data_access
) -> None:
    client = authenticated_client("operator")
    change = _write(client)
    digest = records.get(root, change["id"]).digest
    record = TryRecord(
        name=reserve_name("customer_dimension"),
        model=MODEL,
        ref="try",
        base_ref="base",
        created_at=records.now(),
        status="success",
        comparisons=[TableComparison(table="gold.customers", rows_before=2, rows_after=3, added=1)],
        change=change["id"],
        digest=digest,
    )
    write_record(record)
    base = f"/api/v1/changes/{change['id']}"
    shown = client.get(f"{base}?env=dev").json()
    assert shown["tried"] == "success"
    assert shown["tries"][0]["tables"][0]["same"] is False

    rows = {"added": [{"id": 3}], "removed": [], "changed": []}
    monkeypatch.setattr(v1_changes, "sample_try", lambda *_, **__: {"gold.customers": rows})
    url = f"{base}/tries/{record.name}/rows?env=dev&table=gold.customers"
    assert client.get(url).json()["added"] == [{"id": 3}]
    other = _write(client)
    assert client.get(url.replace(change["id"], other["id"])).status_code == 404

    # Someone whose role is about other tables sees none of its rows, and that is on record.
    recorded: list[dict[str, Any]] = []
    emitter = SimpleNamespace(emit_authorization=lambda **what: recorded.append(what))
    monkeypatch.setattr(security_manifest, "audit_enabled", lambda: True)
    monkeypatch.setattr(EnforcementContext.get_instance(), "_audit_emitter", emitter)
    access = data_access(("analyst", "table.query", "raw.*"), env="dev")
    monkeypatch.setattr(v1_changes, "access_of", lambda _request, _env: access)
    assert client.get(url).status_code == 403
    assert [(item["decision"], item["reason_code"]) for item in recorded] == [
        ("deny", "table_query_denied")
    ]


def _queries_become_models(monkeypatch: pytest.MonkeyPatch) -> None:
    class Provider:
        def plan(self, project, *, origin, sql, model, catalog, dialect, about, columns):
            if "nonsense" in sql:
                raise ModelPromotionInvalid("That is not a query.")
            path = f"domains/customer360/transform/customer360/{model}.sql"
            return [PromotedFile(path=path, content=f"-- {origin}\n{sql}\n", exists=False)]

    engine = SimpleNamespace(display_name="Trino", sql_dialect="trino")
    monkeypatch.setattr(v1_changes, "query_engine", lambda env: ("trino", engine, "lake"))
    monkeypatch.setattr(v1_changes, "active_model_promotion", lambda root: Provider())


def test_a_query_becomes_a_new_model_in_a_change(
    root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = "domains/customer360/transform/customer360/top.sql"
    _queries_become_models(monkeypatch)
    client = authenticated_client("operator")
    url = "/api/v1/changes/new-model?env=dev"
    change = client.post(url, json={"name": "top", "sql": "select 1"}).json()
    assert change["new_model"] is True
    assert change["contents"][0]["before"] is None
    assert not (root / path).exists()


def test_one_change_holds_several_new_models_and_keeps_what_is_left_out(
    root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _queries_become_models(monkeypatch)
    client = authenticated_client("operator")
    url = "/api/v1/changes/new-model?env=dev"
    one = {"name": "weeks", "sql": "select 1", "note": "Sales by week"}
    two = {"name": "returns", "sql": "select returned_on from sales", "note": "What comes back"}
    three = {"name": "repeat", "sql": "select 3", "note": "Who comes back"}
    broken = {"name": "broken", "sql": "nonsense"}

    refused = client.post(url, json={**one, "also": [broken]})
    assert (refused.status_code, "broken: That is not a query." in refused.text) == (422, True)
    assert client.post(url, json={**one, "also": [one]}).status_code == 422
    made = client.post(url, json={**one, "also": [two], "left_out": [three, broken]})
    assert made.status_code == 201, made.text
    change = made.json()
    assert [(item["model"], item["new"]) for item in change["models"]] == [
        ("weeks", True),
        ("returns", True),
    ]
    assert change["note"] == "weeks: Sales by week\nreturns: What comes back"
    assert [(item["model"], item["note"]) for item in change["left_out"]] == [
        ("repeat", "Who comes back")
    ]
    for model in ("weeks", "returns"):
        assert client.get(f"/api/v1/changes?env=dev&model={model}").json()["total"] == 1
    assert client.get("/api/v1/changes?env=dev&model=repeat").json()["total"] == 0

    base = f"/api/v1/changes/{change['id']}"
    stale = {"model": "weeks", "digest": "0" * 64}
    assert client.post(f"{base}/leave-out?env=dev", json=stale).status_code == 409
    out = {"model": "weeks", "digest": change["digest"]}
    left = client.post(f"{base}/leave-out?env=dev", json=out).json()
    assert (left["model"], left["digest"] == change["digest"]) == ("returns", False)
    assert [item["model"] for item in left["left_out"]] == ["repeat", "weeks"]
    assert left["left_out"][1]["note"] == "Sales by week"
    assert left["note"] == "returns: What comes back"
    last = {"model": "returns", "digest": left["digest"]}
    assert client.post(f"{base}/leave-out?env=dev", json=last).status_code == 409

    back = client.post(f"{base}/left-out/weeks?env=dev").json()
    assert [item["model"] for item in back["models"]] == ["returns", "weeks"]
    assert back["digest"] == change["digest"]
    assert back["note"] == "returns: What comes back\nweeks: Sales by week"
    assert client.post(f"{base}/left-out/weeks?env=dev").status_code == 404

    # Another model joins the change that is there.
    four = {"name": "fourth", "sql": "select 4", "into": change["id"]}
    more = client.post(url, json=four).json()
    assert (more["id"], len(more["models"])) == (change["id"], 3)
    assert client.post(url, json=four).status_code == 409
    edited = client.post(
        "/api/v1/changes?env=dev", json={"model": MODEL, "sql": AFTER, "into": change["id"]}
    ).json()
    assert [(item["model"], item["new"]) for item in edited["models"]][-1] == (MODEL, False)


def test_what_a_live_change_left_out_starts_one_of_its_own(
    root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _queries_become_models(monkeypatch)
    client = authenticated_client("admin")
    body = {
        "name": "weeks",
        "sql": "select 1",
        "also": [{"name": "returns", "sql": "select 2"}],
        "left_out": [{"name": "repeat", "sql": "select 3"}, {"name": "other", "sql": "select 4"}],
    }
    change = client.post("/api/v1/changes/new-model?env=dev", json=body).json()
    base = f"/api/v1/changes/{change['id']}"
    live.put_live(root, records.get(root, change["id"]), by="ann")

    started = client.post(f"{base}/left-out/repeat?env=dev").json()
    assert (started["id"], started["state"]) == ("repeat-1", "draft")
    gone = client.delete(f"{base}/left-out/other?env=dev")
    assert (gone.status_code, gone.json()["left_out"]) == (200, [])

    _helper(root)
    assert client.post(f"{base}/undo?env=dev&model=other").status_code == 409
    asked = client.post(f"{base}/undo?env=dev&model=returns")
    assert asked.json()["details"] == {"change": change["id"], "model": "returns"}
    outcome = records.outcome(root, change["id"])
    assert outcome
    live.undo(root, outcome, by="ann", model="returns")
    shown = client.get(f"{base}?env=dev").json()
    assert shown["state"] == "live"
    assert [item["undone"] for item in shown["models"]] == [False, True]
    assert shown["undone_models"]["returns"]["by"] == "ann"


def test_a_failed_model_comes_with_the_line_that_fixes_it(
    root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _queries_become_models(monkeypatch)
    client = authenticated_client("operator")
    body = {"name": "returns", "sql": "select returned_on, returned_only from sales"}
    change = client.post("/api/v1/changes/new-model?env=dev", json=body).json()
    asset = {
        "key": "queries.returns",
        "status": "failed",
        "duration_seconds": 0.1,
        "error": "unknown column `returned_on`",
        "failed_checks": [],
        "instead": {"column": "returned_on", "use": "returned"},
    }
    record = TryRecord(
        name=reserve_name("returns"),
        model="queries.returns",
        ref="try",
        base_ref="base",
        created_at=records.now(),
        status="failed",
        assets=[asset],
        change=change["id"],
        digest=change["digest"],
    )
    write_record(record)
    url = f"/api/v1/changes/{change['id']}?env=dev"
    [tried] = client.get(url).json()["tries"][0]["assets"]
    assert tried["fix"]["content"] == "-- a query\nselect returned, returned_only from sales\n"
    contents = {tried["fix"]["path"]: tried["fix"]["content"]}
    fixed = client.put(url, json={"digest": change["digest"], "contents": contents}).json()
    assert fixed["tries"][0]["assets"][0]["fix"] is None
