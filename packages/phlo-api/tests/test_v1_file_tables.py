"""A CSV file becomes a table, with checks, a schedule, a way to fix a bad row and a way back."""

import asyncio
import os
from collections import OrderedDict
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
import security_test_support
from phlo.capabilities import OrchestratorUnavailable, TableRemovalStore
from phlo.rbac.models import CanonicalAction
from phlo_dlt.csv_table import author_csv_table
from security_test_support import authenticated_client

from phlo_api import engine_columns
from phlo_api.api import operation_controls, v1_assets
from phlo_api.api import v1_file_tables as file_tables
from phlo_api.errors import BackendUnavailableError

ENV = "?env=sandbox"
CSV = b"id,country,day,note\n1,GB,03/12/2026,\n2,US,04/12/2026,\n"


class Store:
    """A table store that can remove tables."""

    def __init__(self):
        self.dropped = []

    def drop_table(self, *, table_name, override_ref=None):
        self.dropped.append((table_name, override_ref))
        return True


# The fixture stands in for it.
_RELOAD = file_tables.reload_project


@pytest.fixture
def lake(monkeypatch, tmp_path):
    monkeypatch.setattr(operation_controls, "_RATE_LIMITS", OrderedDict())
    actions = security_test_support._ACTIONS_BY_PRINCIPAL
    monkeypatch.setitem(
        actions, "operator", {*actions["operator"], CanonicalAction.ASSET_MANAGE.value}
    )
    monkeypatch.setenv("PHLO_PROJECT_PATH", str(tmp_path))
    monkeypatch.setenv(
        "PHLO_V1_ENVIRONMENTS",
        '{"sandbox":{"dagster_location":"sandbox_jobs","nessie_ref":"main"}}',
    )
    store, reload = Store(), AsyncMock()
    monkeypatch.setattr(
        file_tables,
        "source_kind_for_flow",
        lambda flow: {"id": "dlt.csv-table", "provider": "dlt"},
    )
    monkeypatch.setattr(
        file_tables,
        "create_pipeline_with_provider",
        lambda **kwargs: author_csv_table(kwargs["project_root"], kwargs["values"]),
    )
    monkeypatch.setattr(file_tables, "reload_project", reload)
    monkeypatch.setattr(file_tables, "_removal_store", lambda: store)
    monkeypatch.setattr(engine_columns, "read_columns", AsyncMock(return_value={}))
    monkeypatch.setattr(v1_assets, "_assets", AsyncMock(return_value=[]))
    return SimpleNamespace(
        client=authenticated_client("operator"), root=tmp_path, store=store, reload=reload
    )


def _upload(lake, data=CSV, name="orders.csv"):
    answer = lake.client.post(
        f"/api/v1/uploads/csv{ENV}", content=data, headers={"X-Phlo-Upload-Name": name}
    )
    assert answer.status_code == 201, answer.text
    return answer.json()


def _columns(upload, **changes):
    return [
        {
            "source": item["column"],
            "name": item["name"],
            "type": item["type"],
            "dates": item["date_format"] if item["type"] == "date" else None,
            "left_out": item["column"] == "note",
            **changes.get(item["column"], {}),
        }
        for item in upload["columns"]
    ]


def _create(lake, table="orders", data=CSV, **changes):
    upload = _upload(lake, data)
    changes = {"day": {"type": "date", "dates": "day_first"}, **changes}
    return lake.client.post(
        f"/api/v1/file-tables{ENV}",
        json={
            "upload_id": upload["upload_id"],
            "table": table,
            "columns": _columns(upload, **changes),
        },
    )


def _url(rest=""):
    return f"/api/v1/file-tables/orders{rest}{ENV}"


def test_an_upload_says_what_only_a_person_can_know(lake):
    upload = _upload(lake)
    assert [(item["kind"], item["column"]) for item in upload["questions"]] == [
        ("date_order", "day"),
        ("empty_column", "note"),
    ]
    assert upload["questions"][0]["day_first"] == "2026-12-03"
    assert upload["questions"][0]["month_first"] == "2026-03-12"


def test_a_file_becomes_a_table_with_its_files_in_the_project(lake):
    created = _create(lake)
    assert created.status_code == 201, created.text
    view = created.json()
    assert (view["asset_id"], view["folder"], view["row_count"]) == (
        "dlt_orders",
        "inbox/orders",
        2,
    )
    assert view["left_out"] == ["note"]
    assert (lake.root / "inbox/orders/orders.csv").read_bytes() == CSV
    assert all((lake.root / name).is_file() for name in view["written"])
    lake.reload.assert_awaited_once_with("sandbox_jobs")
    day = next(column for column in view["columns"] if column["name"] == "day")
    assert (day["different"], day["lowest"], day["highest"]) == (2, "2026-12-03", "2026-12-04")
    listed = lake.client.get(f"/api/v1/file-tables{ENV}").json()["items"]
    assert listed == [{"table": "orders", "asset_id": "dlt_orders"}]


def test_a_name_is_used_once(lake, monkeypatch):
    assert _create(lake).status_code == 201
    again = _create(lake)
    assert again.status_code == 409 and "already a table called orders" in again.text
    monkeypatch.setattr(engine_columns, "read_columns", AsyncMock(return_value={"raw.by_hand": {}}))
    by_hand = _create(lake, table="by_hand")
    assert by_hand.status_code == 409
    assert not (lake.root / "inbox/by_hand").exists()


def test_the_name_of_a_dropped_table_is_free_at_once(lake, monkeypatch):
    """The list of tables is kept for minutes, so it can still name one that is gone."""
    listed = {"raw.orders": {}}
    monkeypatch.setattr(engine_columns, "read_columns", AsyncMock(side_effect=lambda *_: listed))
    monkeypatch.setattr(engine_columns, "forget", lambda: listed.clear())
    assert _create(lake).status_code == 201


@pytest.mark.parametrize("trouble", ["type", "reload"])
def test_nothing_half_made_is_left_in_the_project(lake, trouble):
    if trouble == "type":
        answer = _create(lake, country={"type": "integer"})
        assert answer.status_code == 422 and "country" in answer.text
    else:
        lake.reload.side_effect = file_tables.BackendUnavailableError("It is away.")
        assert _create(lake).status_code == 503
    assert not list(lake.root.glob("inbox/orders/*"))
    assert not list(lake.root.glob("domains/files/ingest/orders.*"))
    lake.reload.side_effect = None
    assert _create(lake).status_code == 201


def test_every_column_needs_an_answer(lake):
    upload = _upload(lake)
    answer = lake.client.post(
        f"/api/v1/file-tables{ENV}",
        json={
            "upload_id": upload["upload_id"],
            "table": "orders",
            "columns": _columns(upload)[:2],
        },
    )
    assert answer.status_code == 422 and "every column" in answer.text


def test_checks_can_be_tried_before_they_are_kept(lake):
    _create(lake)
    contract = lake.root / "domains/files/ingest/orders.yml"
    before = contract.read_text()
    checks = [{"column": "country", "rule": "one_of", "value": ["GB"]}]
    tried = lake.client.put(_url("/checks"), json={"checks": checks, "try_it": True}).json()
    assert tried["bad_row_count"] == 1 and "one_of" in tried["description"]
    assert contract.read_text() == before
    checks = [{"column": "country", "rule": "required"}, {"column": "id", "rule": "unique"}]
    kept = lake.client.put(_url("/checks"), json={"checks": checks}).json()
    assert {(item["column"], item["rule"]) for item in kept["checks"]} == {
        ("country", "required"),
        ("id", "unique"),
    }
    assert contract.read_text() != before


@pytest.mark.parametrize(
    "check",
    [
        {"column": "nobody", "rule": "required"},
        {"column": "country", "rule": "minimum", "value": 3},
        {"column": "id", "rule": "minimum"},
    ],
)
def test_a_check_that_does_not_fit_is_refused(lake, check):
    _create(lake)
    assert lake.client.put(_url("/checks"), json={"checks": [check]}).status_code == 422


def test_a_schedule_is_a_time_and_goes_back_when_the_project_cannot_be_read(lake):
    _create(lake)
    assert lake.client.put(_url("/schedule"), json={"schedule": "tomorrow"}).status_code == 422
    saved = lake.client.put(_url("/schedule"), json={"schedule": "0 7 * * *"}).json()
    assert saved["schedule"] == "0 7 * * *"
    lake.reload.side_effect = file_tables.BackendUnavailableError("It is away.")
    assert lake.client.put(_url("/schedule"), json={"schedule": None}).status_code == 503
    assert lake.client.get(_url()).json()["schedule"] == "0 7 * * *"


def test_a_new_file_is_expected_and_the_page_says_when_it_is_late(lake, monkeypatch):
    _create(lake)
    before = lake.client.get(_url()).json()
    assert (before["expect_within_hours"], before["files_late"]) == (None, False)
    for hours in (0, 10**6):
        refused = lake.client.put(_url("/expectation"), json={"within_hours": hours})
        assert refused.status_code == 422
    saved = lake.client.put(_url("/expectation"), json={"within_hours": 24}).json()
    assert (saved["expect_within_hours"], saved["files_late"]) == (24, False)
    [file] = (lake.root / saved["folder"]).glob("*.csv")
    os.utime(file, (0, 0))
    assert lake.client.get(_url()).json()["files_late"] is True
    off = SimpleNamespace(id="dlt_orders", turned_off=True)
    monkeypatch.setattr(v1_assets, "_assets", AsyncMock(return_value=[off]))
    assert lake.client.get(_url()).json()["files_late"] is False
    away = AsyncMock(side_effect=BackendUnavailableError("The orchestrator is away."))
    monkeypatch.setattr(v1_assets, "_assets", away)
    assert lake.client.get(_url()).json()["files_late"] is True
    lake.client.put(_url("/expectation"), json={"within_hours": None})
    assert lake.client.get(_url()).json()["files_late"] is False


def _add(lake, name, data, more=""):
    return lake.client.post(
        _url("/files") + more, content=data, headers={"X-Phlo-Upload-Name": name}
    )


def test_a_bad_row_is_shown_and_can_wait_or_be_corrected(lake):
    _create(lake)
    lake.client.put(_url("/checks"), json={"checks": [{"column": "country", "rule": "required"}]})
    bad = b"id,country,day,note\n3,,05/12/2026,\n4,FR,05/12/2026,\n"
    added = _add(lake, "next.csv", bad)
    assert added.status_code == 201, added.text
    (problem,) = added.json()["problems"]
    assert (problem["file"], problem["row"], problem["column"]) == ("next.csv", 2, "country")
    assert problem["values"]["id"] == "3"

    aside = lake.client.post(_url("/set-aside"), json={}).json()
    assert (aside["problem_count"], aside["set_aside_count"], aside["row_count"]) == (0, 1, 3)

    assert _add(lake, "next.csv", bad).status_code == 409
    corrected = _add(lake, "next.csv", bad.replace(b"3,,", b"3,DE,"), "&replace=true").json()
    # The row is not the one that was set aside any more.
    assert (corrected["set_aside_count"], corrected["row_count"]) == (0, 4)


def test_a_file_without_the_columns_never_reaches_the_folder(lake):
    _create(lake)
    answer = _add(lake, "other.csv", b"a,b\n1,2\n")
    assert answer.status_code == 422 and "no column called id" in answer.text
    assert not (lake.root / "inbox/orders/other.csv").exists()
    assert _add(lake, "../other.csv", CSV).status_code == 422


def test_the_sample_has_one_mistake_to_practise_on(lake):
    upload = lake.client.post(f"/api/v1/uploads/samples/orders{ENV}").json()
    again = lake.client.post(f"/api/v1/uploads/samples/orders{ENV}").json()
    assert upload["row_count"] == 200 and upload["upload_id"] == again["upload_id"]
    created = lake.client.post(
        f"/api/v1/file-tables{ENV}",
        json={
            "upload_id": upload["upload_id"],
            "table": "orders",
            "columns": _columns(upload, coupon={"left_out": True}),
        },
    ).json()
    assert created["is_sample"] and created["can_practise"]
    practice = lake.client.post(_url("/practice")).json()
    assert [item["message"] for item in practice["problems"]] == ["country is empty."]
    assert practice["can_practise"] is False
    assert lake.client.post(_url("/practice")).status_code == 409


def test_a_change_is_saved_only_by_who_may_and_one_at_a_time(lake, monkeypatch):
    saved, save = [], file_tables._save

    def alone(spec):
        assert file_tables._LOCK.locked()
        saved.append(spec)
        save(spec)

    _create(lake)
    monkeypatch.setattr(file_tables, "_save", alone)
    changes = [
        ("PUT", "/checks", {"checks": [{"column": "country", "rule": "required"}]}),
        ("PUT", "/schedule", {"schedule": "0 7 * * *"}),
        ("PUT", "/expectation", {"within_hours": 24}),
        ("POST", "/set-aside", {"rows": [{"file": "orders.csv", "row": 2}]}),
    ]
    viewer = authenticated_client("viewer")
    for method, rest, body in changes:
        assert viewer.request(method, _url(rest), json=body).status_code == 403
    assert viewer.post(_url("/practice")).status_code == 403
    assert saved == []
    for number, (method, rest, body) in enumerate(changes, start=1):
        answer = lake.client.request(method, _url(rest), json=body)
        assert answer.status_code == 200, answer.text
        assert len(saved) == number


def _asset(name, dependencies=(), relation=None):
    return SimpleNamespace(id=name, dependencies=[list(dependencies)], relation=relation)


def test_a_load_waits_until_the_orchestrator_knows_the_table(lake, monkeypatch):
    _create(lake)
    waiting = lake.client.post(_url("/load")).json()
    assert waiting == {"state": "getting_ready", "run_id": None}
    monkeypatch.setattr(v1_assets, "_assets", AsyncMock(return_value=[_asset("dlt_orders")]))
    monkeypatch.setattr(v1_assets, "_action_context", AsyncMock(return_value=(None, None, ["job"])))
    start = AsyncMock(return_value=SimpleNamespace(result={"run_id": "r1"}))
    monkeypatch.setattr(v1_assets, "v1_asset_run", start)
    assert lake.client.post(_url("/load")).json() == {"state": "started", "run_id": "r1"}


def test_taking_a_table_back_keeps_its_files(lake, monkeypatch):
    _create(lake)
    assets = [_asset("dlt_orders", relation="iceberg.raw.orders"), _asset("sales", ["dlt_orders"])]
    monkeypatch.setattr(v1_assets, "_assets", AsyncMock(return_value=assets))
    held = lake.client.delete(_url())
    assert held.status_code == 409 and "sales is built from orders" in held.text
    assets.pop()
    back = lake.client.delete(_url()).json()
    assert back["table_removed"] is True and lake.store.dropped == [("raw.orders", "main")]
    (kept,) = back["files_kept"]
    assert (lake.root / kept).read_bytes() == CSV
    assert not list(lake.root.glob("domains/files/ingest/orders.*"))
    assert lake.client.get(_url()).status_code == 404
    assert isinstance(lake.store, TableRemovalStore)


def test_someone_who_may_only_look_sees_no_rows(lake, monkeypatch):
    _create(lake)
    _add(lake, "next.csv", b"id,country,day,note\nx,FR,05/12/2026,\n")
    monkeypatch.setattr(operation_controls, "get_authorization_mode", lambda: "required")
    viewer = authenticated_client("viewer")
    seen = viewer.get(_url())
    assert seen.status_code == 200, seen.text
    view = seen.json()
    assert view["problem_count"] == 1 and view["problems"] == [] and view["suggested"] == []
    assert all(column["lowest"] is None for column in view["columns"])
    assert viewer.delete(_url()).status_code == 403


@pytest.mark.parametrize("may_query", [True, False])
def test_the_rules_say_who_sees_rows_and_no_scope_is_asked_for(monkeypatch, may_query):
    asked = []
    monkeypatch.setattr(file_tables, "get_authorization_backend", object)
    monkeypatch.setattr(
        file_tables, "is_allowed", lambda _request, *what: asked.append(what) or may_query
    )
    monkeypatch.setattr(file_tables, "require_scope", lambda *_: pytest.fail("asked for a scope"))
    assert file_tables._may_read_rows(SimpleNamespace(), "sandbox") is may_query
    assert asked == [("sandbox", "table.query", "project")]


def test_the_next_page_waits_until_the_orchestrator_noticed(monkeypatch):
    listed = [[SimpleNamespace(key=("dlt_orders",))], [SimpleNamespace(key=("dlt_other",))]]
    model = SimpleNamespace(list_assets=AsyncMock(side_effect=listed))
    forgotten = []
    monkeypatch.setattr(file_tables, "active_read_model", lambda: model)
    monkeypatch.setattr(file_tables.asyncio, "sleep", AsyncMock())
    monkeypatch.setattr(v1_assets, "forget_assets", lambda: forgotten.append(len(listed)))

    asyncio.run(_RELOAD("sandbox_jobs", gone="dlt_orders"))

    assert model.list_assets.await_count == 2
    assert forgotten == [2]


def test_a_new_file_waits_until_its_table_is_known(monkeypatch):
    def table(name):
        return SimpleNamespace(key=(name,))

    listed = [[table("orders")], [table("orders")], [table("orders"), table("cities")]]
    model = SimpleNamespace(list_assets=AsyncMock(side_effect=listed))
    monkeypatch.setattr(file_tables, "active_read_model", lambda: model)
    monkeypatch.setattr(file_tables.asyncio, "sleep", AsyncMock())

    async def written():
        await _RELOAD("sandbox_jobs", before=await file_tables.tables_of_project())

    asyncio.run(written())
    assert model.list_assets.await_count == 3


def test_a_changed_file_waits_until_the_project_was_read_again(monkeypatch):
    written = datetime(2025, 3, 9, 12, tzinfo=UTC)
    moments = [None, written - timedelta(seconds=9), written + timedelta(seconds=1)]
    model = SimpleNamespace(project_read_at=AsyncMock(side_effect=moments))
    monkeypatch.setattr(file_tables, "active_read_model", lambda: model)
    monkeypatch.setattr(file_tables.asyncio, "sleep", AsyncMock())
    # Which tables there are does not matter: the file may only change one.
    assert asyncio.run(_RELOAD("sandbox_jobs", written=written, before=frozenset()))
    assert model.project_read_at.await_count == 3

    model.project_read_at = AsyncMock(return_value=None)
    monkeypatch.setattr(file_tables, "_NOTICED_WITHIN", 0.0)
    assert not asyncio.run(_RELOAD("sandbox_jobs", written=written))
    model.project_read_at.side_effect = OrchestratorUnavailable("It is away.")
    with pytest.raises(BackendUnavailableError, match="It is away"):
        asyncio.run(_RELOAD("sandbox_jobs", written=written))


def test_someone_from_whom_a_column_is_hidden_sees_no_rows_of_the_files(lake, monkeypatch):
    _create(lake)
    _add(lake, "next.csv", b"id,country,day,note\nx,FR,05/12/2026,\n")
    assert lake.client.get(_url()).json()["problems"]
    monkeypatch.setattr(file_tables, "hidden_from", lambda _reader, table: table == "orders")
    view = lake.client.get(_url()).json()
    assert view["problem_count"] == 1 and view["problems"] == [] and view["suggested"] == []
    assert all(column["lowest"] is None for column in view["columns"])
