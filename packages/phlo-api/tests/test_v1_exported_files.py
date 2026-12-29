"""An exported file is an asset that is no table: what it says, and where it is not counted."""

from __future__ import annotations

import hashlib
import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest
import test_orchestrator_read_model_api as model_api
import test_v1_run_activity as activity_api
from phlo.capabilities.orchestrator_reads import OrchestratorAsset, OrchestratorMaterialization

from phlo_api import activity
from phlo_api.api.operation_controls import project_root
from phlo_api.errors import BadGatewayError
from phlo_api.exported_files import read_export

client = model_api.client
airflowish = model_api.airflowish
lakehouse = activity_api.lakehouse

RUN = "write-audit-publish"
HELD = Path(".phlo/wap-exports") / hashlib.sha256(RUN.encode()).hexdigest() / "sales_file.json"
SENT = {
    "destination": "finance_folder",
    "kind": "local",
    "url": "file:",
    "layout": "latest",
    "status": "delivered",
    "location": "file:///tmp/finance/sales_file",
    "items": ["sales.csv"],
}


def _declared(**more: Any) -> dict[str, Any]:
    return {
        "phlo/export_outputs": {"sales_file": "sales.csv"},
        "phlo/export_destination": str(project_root().resolve() / ".phlo/exports/sales_file"),
        "phlo/export_deliver_to": ["finance_folder"],
        "phlo/reads": {"gold.shop_0": ["shop_0"]},
        "phlo/table_export": "gold.shop_0",
        **more,
    }


def _wrote(**more: Any) -> dict[str, Any]:
    entry = {"uri": "/somewhere", "size_bytes": 7083, "metadata": {"name": "sales_file"}}
    return {"phlo/export_manifest": {"name": "sales_file", "artifacts": [entry]}, **more}


@pytest.fixture
def house(lakehouse, airflowish, monkeypatch):
    """The tables of ``lakehouse``, and a file that shop_0 is exported to."""
    http, lake = lakehouse
    _, model = airflowish
    list_tables = model.list_assets

    async def list_assets() -> list[OrchestratorAsset]:
        file = OrchestratorAsset(
            key=("sales_file",),
            group="exports",
            description="gold.shop_0 as sales.csv.",
            deps=(("shop_0",),),
            kinds=("file",),
            metadata=_declared(),
        )
        return [*await list_tables(), file]

    async def list_materializations(keys, *, limit_per_asset):
        run = model_api._run("SUCCESS", run_id="sent", assets=(("sales_file",),))
        file = OrchestratorMaterialization(
            asset_key=("sales_file",),
            run_id="sent",
            timestamp=datetime.now(UTC),
            run=run,
            partition=None,
            metadata=_wrote(**{"phlo/export_deliveries": [SENT]}),
        )
        return [file]

    monkeypatch.setattr(model, "list_assets", list_assets)
    monkeypatch.setattr(model, "list_materializations", list_materializations)
    activity.forget()
    return http, lake


_get = activity_api._get


def test_an_export_says_what_it_writes_from_what_and_where_it_went(house) -> None:
    http, _ = house

    found = _get(http, "assets/sales_file")

    assert found["exported"] == {
        "state": "delivered",
        "files": [{"name": "sales_file", "path": "sales.csv", "size_bytes": 7083}],
        "made_from": [{"relation": "gold.shop_0", "asset_id": "shop_0"}],
        "goes_to": [
            {
                "name": "finance_folder",
                "kind": "local",
                "location": "file:///tmp/finance/sales_file",
                "error": None,
            }
        ],
        "kept_in": ".phlo/exports/sales_file",
    }
    assert found["table_metadata_error"] is None
    assert _get(http, "assets/shop_0")["exported"] is None
    listed = {item["id"]: item for item in _get(http, "assets?limit=100")["items"]}
    assert listed["sales_file"]["table_metadata_error"] is None


def test_exports_are_found_but_not_counted_as_tables(house) -> None:
    http, lake = house
    page = _get(http, "tables")
    tables = page["total"]

    assert page["files"] == 1
    assert page["matched"] == tables + 1
    assert "exports" not in {row["domain"] for row in page["domains"]}
    assert [item["asset_id"] for item in _get(http, "tables?kind=file")["items"]] == ["sales_file"]
    assert _get(http, "tables?kind=table")["matched"] == tables
    found = _get(http, "tables?q=sales.csv")["items"]
    assert [(item["asset_id"], item["kind"]) for item in found] == [("sales_file", "file")]

    home = _get(http, "run-activity")["tables"]
    assert home["total"] == tables
    assert "sales_file" not in {
        item["asset_id"] for item in _get(http, "run-activity/tables")["items"]
    }
    drawn = _get(http, "tables/map?table=shop_0")
    assert drawn["total"] == tables
    assert [(item["asset_id"], item["kind"]) for item in drawn["direct"]["tables"]] == [
        ("sales_file", "file")
    ]
    # Nobody looks at the numbers of a file here, so no domain would show old ones.
    assert (drawn["files"], drawn["domains"], drawn["first_to_notice"]) == (1, [], None)


def test_an_export_that_fails_is_a_problem_with_a_file(house) -> None:
    http, lake = house
    lake.ran("bad", "sales_file", 5, failed="ConnectionError: sftp.example.com did not answer")

    found = _get(http, "run-activity")

    [reason] = found["reasons"]
    assert reason["stopped_count"] == 1
    assert reason["domains"] == [
        {"domain": "Shop", "count": 1, "files": 1, "names": ["sales_file"]}
    ]
    assert found["tables"]["stopped"] == 0
    [stopped] = _get(http, f"run-activity/reasons/{reason['id']}")["tables"]
    assert (stopped["asset_id"], stopped["kind"]) == ("sales_file", "file")
    story = _get(http, "runs/bad/story")
    assert story["run"]["file_count"] == story["run"]["table_count"] == 1
    assert [table["kind"] for table in story["tables"]] == ["file"]


def test_a_table_that_fails_says_which_files_are_made_from_it(house) -> None:
    http, lake = house
    lake.ran("bad", "shop_0", 5, failed=activity_api.DOWN.format("orders"))

    [reason] = _get(http, "run-activity")["reasons"]
    detail = _get(http, f"run-activity/reasons/{reason['id']}")

    assert (detail["downstream_count"], detail["downstream_files"]) == (0, 1)


def _read(wrote: dict[str, Any] | None, root: Path, **declared: Any) -> Any:
    return read_export(
        _declared(**declared),
        wrote,
        reads={"gold.shop_0": ["shop_0"]},
        dependencies=["shop_0", "prices"],
        root=root,
    )


def test_an_export_that_never_ran_still_says_where_it_goes(tmp_path) -> None:
    found = _read(None, tmp_path)

    assert found.state == "never"
    assert [(to.name, to.location) for to in found.goes_to] == [("finance_folder", None)]
    # An asset that no table is named for is a source as well, and each only once.
    assert [(item.relation, item.asset_id) for item in found.made_from] == [
        ("gold.shop_0", "shop_0"),
        (None, "prices"),
    ]


def test_an_export_without_a_destination_is_only_written(tmp_path) -> None:
    found = _read(_wrote(), tmp_path, **{"phlo/export_deliver_to": []})
    assert (found.state, found.goes_to) == ("written", [])


def test_a_destination_that_took_nothing_is_not_said_to_have_it(tmp_path) -> None:
    # finance_folder was named after the last time that the file was written.
    assert _read(_wrote(), tmp_path).state == "written"

    sent = _wrote(**{"phlo/export_deliveries": [SENT]})
    both = {"phlo/export_deliver_to": ["finance_folder", "partner"]}
    found = _read(sent, tmp_path, **both)
    assert found.state == "written"
    assert [to.location for to in found.goes_to] == ["file:///tmp/finance/sales_file", None]


def test_an_export_of_a_checked_run_waits_until_the_run_is_published(tmp_path) -> None:
    # The run wrote its record where the project has another path.
    wrote = _wrote(**{"phlo/export_held_until_published": f"/opt/dagster/app/{HELD}"})
    assert _read(wrote, tmp_path).state == "unknown"

    record = tmp_path / HELD
    record.parent.mkdir(parents=True)
    record.write_text(json.dumps({"name": "sales_file"}))
    assert _read(wrote, tmp_path).state == "waiting"

    record.write_text(json.dumps({"released": True, "deliveries": [SENT]}))
    found = _read(wrote, tmp_path)
    assert found.state == "delivered"
    assert found.goes_to[0].location == "file:///tmp/finance/sales_file"


def test_an_export_of_a_published_run_that_did_not_go_out_does_not_wait(tmp_path) -> None:
    wrote = _wrote(**{"phlo/export_held_until_published": f"/opt/dagster/app/{HELD}"})
    record = tmp_path / HELD
    record.parent.mkdir(parents=True)
    failed = {"destination": "finance_folder", "status": "failed", "error": "disk is full"}
    record.write_text(json.dumps({"name": "sales_file", "deliveries": [failed]}))

    found = _read(wrote, tmp_path)

    assert (found.state, found.goes_to[0].error) == ("failed", "disk is full")


def test_a_record_outside_the_project_is_not_read(tmp_path) -> None:
    (tmp_path / "secret.json").write_text(json.dumps({"released": True}))
    wrote = _wrote(**{"phlo/export_held_until_published": "../../secret.json"})
    assert _read(wrote, tmp_path / "project").state == "unknown"


def test_a_table_is_no_export(tmp_path) -> None:
    assert read_export({}, None, reads={}, dependencies=[], root=tmp_path) is None
    with pytest.raises(BadGatewayError):
        read_export(
            {"phlo/export_outputs": ["sales.csv"]}, None, reads={}, dependencies=[], root=tmp_path
        )
