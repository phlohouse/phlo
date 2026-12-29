"""Workbooks that share a layout: looked at, loaded from a folder, corrected and taken back."""

import base64
import errno
import io
import os
from collections import OrderedDict
from datetime import date
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
import security_test_support
from fastapi import HTTPException
from openpyxl import Workbook
from phlo.capabilities import WorkbookReaderSpec
from phlo.rbac.models import CanonicalAction
from phlo_stencil.authoring import WorkbooksAuthoringProvider
from phlo_stencil.reader import StencilWorkbookReader
from security_test_support import authenticated_client

from phlo_api import engine_columns
from phlo_api.api import operation_controls, v1_assets, v1_workbooks
from phlo_api.api import v1_file_tables as file_tables

ENV = "?env=sandbox"
VISITS = """\
name: visits
description: One form for each visit.
discriminator: {cells: [A1]}
versions:
  Visit form:
    fields:
      visitor: {cell: B2}
      seen_on: {cell: B3, type: date}
      readings:
        range: A6:B
        type: table
        columns: {A: what, B: {name: value, type: float}}
"""


def form(visitor="Ana", value=3.5, title="Visit form") -> bytes:
    book = Workbook()
    sheet = book.active
    for cell, said in {
        "A1": title,
        "A2": "Visitor",
        "B2": visitor,
        "A3": "Seen on",
        "B3": date(2026, 12, 1),
        "A6": "What",
        "B6": "Value",
        "A7": "pulse",
        "B7": value,
    }.items():
        sheet[cell] = said
    out = io.BytesIO()
    book.save(out)
    return out.getvalue()


def sent(data: bytes | None = None, filename="ana.xlsx", **more):
    content = base64.b64encode(form() if data is None else data).decode()
    return {"filename": filename, "content": content, **more}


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
    reader = WorkbookReaderSpec(name="stencil", provider=StencilWorkbookReader())
    monkeypatch.setattr(v1_workbooks, "list_capabilities", lambda family: [reader])
    monkeypatch.setattr(v1_workbooks, "resolve_capability", lambda family: reader)
    monkeypatch.setattr(
        v1_workbooks,
        "source_kind_for_flow",
        lambda flow: {"id": "stencil.workbooks", "provider": "stencil"},
    )
    monkeypatch.setattr(
        v1_workbooks,
        "create_workflow_with_provider",
        lambda **asked: WorkbooksAuthoringProvider().create_workflow(
            project_root=asked["project_root"], request=asked
        ),
    )
    dropped = []
    store = SimpleNamespace(drop_table=lambda **which: dropped.append(which["table_name"]) or True)
    monkeypatch.setattr(file_tables, "_removal_store", lambda: store)
    reload = AsyncMock()
    monkeypatch.setattr(file_tables, "reload_project", reload)
    monkeypatch.setattr(file_tables, "tables_of_project", AsyncMock(return_value=frozenset()))
    monkeypatch.setattr(engine_columns, "read_columns", AsyncMock(return_value={}))
    assets = AsyncMock(return_value=[])
    monkeypatch.setattr(v1_assets, "_assets", assets)
    return SimpleNamespace(
        client=authenticated_client("operator"),
        root=tmp_path,
        dropped=dropped,
        reload=reload,
        assets=assets,
    )


def ask(lake, method: str, path: str, status=200, **body):
    answer = lake.client.request(method, f"/api/v1/workbooks{path}{ENV}", json=body or None)
    assert answer.status_code == status, answer.text
    return answer.json()


@pytest.fixture
def visits(lake):
    ask(lake, "POST", "/visits", 201, text=VISITS, workbook=sent())
    return lake


def test_a_workbook_that_no_layout_fits_says_so_and_nothing_is_kept(lake):
    look = ask(lake, "POST", "/look", **sent())
    assert look["layout"] is None and "no stencil" in look["reason"]
    assert list(lake.root.rglob("*.xlsx")) == []


def test_a_layout_being_written_shows_its_rows_and_its_picture(lake):
    look = ask(lake, "POST", "/look", **sent(layout="visits", text=VISITS))
    main, readings = look["tables"]
    assert main["rows"] == [["Visit form", "Ana", "2026-12-01"]]
    assert (readings["table"], readings["rows"], readings["row_count"]) == (
        "visits_readings",
        [["pulse", 3.5]],
        1,
    )
    [sheet] = look["sheets"]
    assert sheet["picture"].startswith("data:image/png;base64,iVBOR")
    assert [drawn["label"] for drawn in sheet["ranges"]] == ["visitor", "seen_on", "readings"]


def test_a_layout_with_a_mistake_says_which(lake):
    broken = VISITS.replace("columns:", "fieldz:")
    said = ask(lake, "POST", "/look", 422, **sent(layout="visits", text=broken))
    assert "readings does not name its columns" in said["error"]["message"]


def test_a_new_layout_writes_the_source_and_keeps_the_workbook(visits):
    view = ask(visits, "GET", "/visits")
    assert view["written"] == [
        "stencils/visits.stencil.yaml",
        "workflows/ingestion/workbooks/visits.py",
    ]
    assert [table["asset_id"] for table in view["tables"]] == [
        "files_visits",
        "files_visits_readings",
    ]
    assert [(file["name"], file["problems"]) for file in view["files"]] == [("ana.xlsx", [])]
    module = (visits.root / view["written"][1]).read_text()
    assert 'location="inbox/visits"' in module and '"*.xlsx": "stencil:visits"' in module
    compile(module, "visits.py", "exec")
    assert ask(visits, "GET", "")["items"][0]["workbook_count"] == 1


def test_a_first_workbook_that_does_not_fit_keeps_nothing(lake):
    said = ask(
        lake, "POST", "/visits", 422, text=VISITS, workbook=sent(form(visitor=None, value="low"))
    )
    assert (
        "visitor (B2): no value" in said["error"]["message"] and "'low'" in said["error"]["message"]
    )
    assert not (lake.root / "stencils").exists() and not (lake.root / "inbox").exists()


def test_a_table_that_is_there_already_is_not_filled_by_workbooks(lake):
    engine_columns.read_columns.return_value = {"marts.visits_readings": []}
    ask(lake, "POST", "/visits", 409, text=VISITS, workbook=sent())
    assert not (lake.root / "stencils" / "visits.stencil.yaml").exists()
    assert list(lake.root.rglob("*.xlsx")) == []


def test_a_source_that_cannot_be_loaded_leaves_nothing_behind(lake):
    lake.reload.side_effect = RuntimeError("no")
    with pytest.raises(RuntimeError):
        ask(lake, "POST", "/visits", 201, text=VISITS, workbook=sent())
    assert [
        path for path in lake.root.rglob("*") if path.is_file() and ".phlo" not in str(path)
    ] == []


def test_a_workbook_is_added_only_when_it_fits(visits):
    ask(visits, "POST", "/visits/files", 201, **sent(form("Bo"), "bo.xlsx"))
    ask(visits, "POST", "/visits/files", 409, **sent(form("Cy"), "bo.xlsx"))
    ask(visits, "POST", "/visits/files", 422, **sent(form(visitor=None), "cy.xlsx"))
    ask(visits, "POST", "/visits/files", 422, **sent(form(), "../cy.xlsx"))
    ask(visits, "POST", "/visits/files", 422, **sent(form(), "cy.xls"))
    ask(visits, "POST", "/visits/files", 422, **sent(b"not a workbook", "cy.xlsx"))
    assert [file["name"] for file in ask(visits, "GET", "/visits")["files"]] == [
        "ana.xlsx",
        "bo.xlsx",
    ]


def test_a_wrong_workbook_in_the_folder_is_shown_and_can_be_moved_out(visits):
    folder = visits.root / "inbox" / "visits"
    (folder / "bad.xlsx").write_bytes(form(visitor=None))
    (folder / "~$ana.xlsx").write_bytes(b"open in Excel")
    view = ask(visits, "GET", "/visits")
    assert [(file["name"], len(file["problems"])) for file in view["files"]] == [
        ("ana.xlsx", 0),
        ("bad.xlsx", 1),
    ]
    look = ask(visits, "GET", "/visits/files/bad.xlsx")
    assert look["problems"] == [{"field": "visitor", "ref": "B2", "message": "no value"}]
    assert look["tables"] == []
    [visitor, *_] = look["sheets"][0]["ranges"]
    assert visitor["problem"] == "no value"
    after = ask(visits, "POST", "/visits/files/bad.xlsx/set-aside")
    assert [file["name"] for file in after["files"]] == ["ana.xlsx"]
    assert [path.name for path in (visits.root / "inbox" / "taken-back").rglob("*.xlsx")] == [
        "bad.xlsx"
    ]


def files_of(view):
    return [(file["name"], file["left_out"]) for file in view["files"]]


def test_the_workbooks_that_do_not_fit_can_be_left_out_until_they_are_corrected(visits):
    folder = visits.root / "inbox" / "visits"
    (folder / "bad.xlsx").write_bytes(form(visitor=None))
    ask(visits, "POST", "/visits/leave-out", 422, files=["ana.xlsx"])
    ask(visits, "POST", "/visits/leave-out", 422, files=["ana.xlsx", "bad.xlsx"])
    ask(visits, "POST", "/visits/leave-out", 404, files=["bad.xlsx", "other.xlsx"])
    ask(visits, "POST", "/visits/leave-out", 404, files=["../../stencils/x.xlsx"])
    assert (folder / "bad.xlsx").is_file()

    view = ask(visits, "POST", "/visits/leave-out", files=["bad.xlsx"])
    assert files_of(view) == [("ana.xlsx", False), ("bad.xlsx", True)]
    assert view["files"][1]["problems"][0]["ref"] == "B2"
    # A source also reads the folders within its own.
    assert [path.name for path in folder.rglob("*.xlsx")] == ["ana.xlsx"]
    assert ask(visits, "GET", "/visits/files/bad.xlsx")["problems"]

    view = ask(visits, "POST", "/visits/files", 201, **sent(form("Bo"), "bad.xlsx"))
    assert files_of(view) == [("ana.xlsx", False), ("bad.xlsx", False)]
    assert not list((visits.root / "inbox" / "left-out").rglob("*.xlsx"))
    assert len(list((visits.root / "inbox" / "taken-back").rglob("bad.xlsx"))) == 1


def test_a_left_out_workbook_that_was_replaced_in_the_folder_does_not_come_back(visits):
    corrected = visits.root / "inbox" / "visits" / "bad.xlsx"
    corrected.write_bytes(form(visitor=None))
    ask(visits, "POST", "/visits/leave-out", files=["bad.xlsx"])
    corrected.write_bytes(form("Bo"))

    view = ask(visits, "POST", "/visits/files/bad.xlsx/set-aside")

    assert files_of(view) == [("ana.xlsx", False)]
    # Both are kept, also within the same second.
    assert len(list((visits.root / "inbox" / "taken-back").rglob("bad.xlsx"))) == 2


def test_a_layout_that_fits_a_left_out_workbook_takes_it_in_again(visits):
    (visits.root / "inbox" / "visits" / "bad.xlsx").write_bytes(form(value="high"))
    ask(visits, "POST", "/visits/leave-out", files=["bad.xlsx"])
    view = ask(visits, "PUT", "/visits", text=VISITS.replace("type: float", "type: str"))
    assert files_of(view) == [("ana.xlsx", False), ("bad.xlsx", False)]


def test_a_workbook_that_is_left_out_is_kept_when_all_is_taken_back(visits):
    (visits.root / "inbox" / "visits" / "bad.xlsx").write_bytes(form(visitor=None))
    ask(visits, "POST", "/visits/leave-out", files=["bad.xlsx"])
    kept = ask(visits, "DELETE", "/visits")["files_kept"]
    assert [path.rsplit("/", 1)[1] for path in kept][:2] == ["ana.xlsx", "bad.xlsx"]


def test_a_changed_layout_is_read_against_every_workbook(visits):
    moved = VISITS.replace("cell: B2", "cell: D9")
    view = ask(visits, "PUT", "/visits", text=moved)
    assert view["text"] == moved
    assert view["files"][0]["problems"][0]["ref"] == "D9"
    ask(visits, "PUT", "/visits", 422, text="versions: [")
    assert ask(visits, "GET", "/visits")["text"] == moved


def test_a_changed_layout_takes_no_table_that_something_else_fills(visits):
    more = VISITS.replace("readings:", "doses:")
    engine_columns.read_columns.return_value = {"raw.visits_doses": {}, "raw.visits": {}}
    ask(visits, "PUT", "/visits", 409, text=more)
    engine_columns.read_columns.return_value = {}
    other = SimpleNamespace(id="files_visits_doses", dependencies=[])
    visits.assets.return_value = [other]
    ask(visits, "PUT", "/visits", 409, text=more)
    assert ask(visits, "GET", "/visits")["text"] == VISITS
    other.dependencies = [["files_visits_workbooks"]]
    assert ask(visits, "PUT", "/visits", text=more)["text"] == more


def test_a_layout_that_was_broken_by_hand_can_be_repaired(visits):
    path = visits.root / "stencils" / "visits.stencil.yaml"
    path.write_bytes(b"\xff\xfe")
    assert "cannot be read" in ask(visits, "GET", "/visits", 422)["error"]["message"]
    engine_columns.read_columns.return_value = {"raw.visits": {}}
    assert ask(visits, "PUT", "/visits", text=VISITS)["text"] == VISITS


def test_a_layout_that_is_not_there_is_said(lake):
    said = ask(lake, "POST", "/look", 422, **sent(layout="visits"))
    assert "no visits.stencil.yaml" in said["error"]["message"]


def test_only_somebody_who_may_make_a_source_adds_the_first_workbook(lake, monkeypatch):
    (lake.root / "stencils").mkdir()
    (lake.root / "stencils" / "visits.stencil.yaml").write_text(VISITS)

    def refused(_request, scope):
        assert scope == "lakehouse:operate"
        raise HTTPException(403)

    monkeypatch.setattr(v1_workbooks, "require_scope", refused)
    ask(lake, "POST", "/visits/files", 403, **sent())
    assert not (lake.root / "inbox").exists()


def test_the_workbook_itself_can_be_had_again(visits):
    answer = visits.client.get(f"/api/v1/workbooks/visits/files/ana.xlsx/content{ENV}")
    assert answer.content == (visits.root / "inbox" / "visits" / "ana.xlsx").read_bytes()


def test_taking_it_back_drops_the_tables_and_keeps_the_workbooks(visits, monkeypatch):
    rename = os.rename

    def between_mounts(source, target, **options):
        """In a container, stencils/ and inbox/ are mounts of their own."""
        if "stencils" in str(source):
            raise OSError(errno.EXDEV, "Invalid cross-device link")
        rename(source, target, **options)

    monkeypatch.setattr(os, "rename", between_mounts)
    visits.assets.return_value = [
        SimpleNamespace(
            id="files_visits_workbooks", relation="lake.raw.visits_workbooks_files", dependencies=[]
        ),
        SimpleNamespace(id="files_visits", relation="lake.raw.visits", dependencies=[]),
        SimpleNamespace(
            id="files_visits_readings", relation="lake.raw.visits_readings", dependencies=[]
        ),
        SimpleNamespace(id="marts", relation="lake.gold.m", dependencies=[["files_visits"]]),
    ]
    assert "marts is built" in ask(visits, "DELETE", "/visits", 409)["error"]["message"]
    visits.assets.return_value.pop()
    result = ask(visits, "DELETE", "/visits")
    assert result["tables_removed"] == visits.dropped
    assert visits.dropped == ["raw.visits_workbooks_files", "raw.visits", "raw.visits_readings"]
    assert [path.rsplit("/", 1)[1] for path in result["files_kept"]] == [
        "ana.xlsx",
        "visits.stencil.yaml",
    ]
    ask(visits, "GET", "/visits", 404)
    visits.assets.return_value = []
    ask(visits, "POST", "/visits", 201, text=VISITS, workbook=sent())


def test_somebody_who_only_reads_sees_no_workbook(visits):
    reader = SimpleNamespace(client=authenticated_client("viewer"))
    (visits.root / "inbox" / "visits" / "bad.xlsx").write_bytes(form(value="secret"))
    assert "secret" in ask(visits, "GET", "/visits")["files"][1]["problems"][0]["message"]
    # What is wrong with a workbook quotes it, so only where it is wrong is told.
    [problem] = ask(reader, "GET", "/visits")["files"][1]["problems"]
    assert problem == {"field": "readings", "ref": "B7", "message": "does not fit the form"}
    for path in ("/visits/files/ana.xlsx", "/visits/files/ana.xlsx/content"):
        ask(reader, "GET", path, 403)
    ask(reader, "POST", "/look", 403, **sent())


def test_the_editor_hands_over_only_its_own_files(lake):
    page = lake.client.get("/api/v1/workbook-editor/index.html")
    assert page.status_code == 200 and page.headers["content-type"].startswith("text/html")
    assert lake.client.get("/api/v1/workbook-editor/%2e%2e/schema.py").status_code == 404
    assert lake.client.get("/api/v1/workbook-editor/nothing.js").status_code == 404
