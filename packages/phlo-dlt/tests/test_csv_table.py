"""A folder of CSV files loads as one table that always matches the files."""

from __future__ import annotations

import importlib.util

import pytest
from phlo.operations.csv_table import CsvTableError

from phlo_dlt.csv_table import author_csv_table
from phlo_dlt.decorator import clear_ingestion_assets, get_ingestion_assets

SPEC = {
    "table": "orders",
    "folder": "inbox/orders",
    "owner": "sam",
    "schedule": "0 7 * * *",
    "columns": [
        {"name": "id", "from": "id", "type": "integer", "unique": True},
        {"name": "country", "from": "country", "type": "string", "required": True},
    ],
}


@pytest.fixture
def project(tmp_path):
    clear_ingestion_assets()
    (tmp_path / "inbox/orders").mkdir(parents=True)
    (tmp_path / "inbox/orders/a.csv").write_text("id,country\n1,GB\n2,US\n")
    yield tmp_path
    clear_ingestion_assets()


def _load_module(root):
    path = root / "domains/files/ingest/orders.py"
    module_spec = importlib.util.spec_from_file_location("orders_from_files", path)
    module = importlib.util.module_from_spec(module_spec)
    module_spec.loader.exec_module(module)


def test_authoring_writes_two_short_files_and_never_over_others(project) -> None:
    result = author_csv_table(project, {"csv_table": SPEC})
    assert result["files"] == ["domains/files/ingest/orders.yml", "domains/files/ingest/orders.py"]
    assert result["metadata"] == {"asset_id": "dlt_orders"}
    with pytest.raises(FileExistsError):
        author_csv_table(project, {"csv_table": SPEC})


def test_the_module_registers_an_asset_that_replaces_the_table(project) -> None:
    author_csv_table(project, {"csv_table": SPEC})
    _load_module(project)
    (asset,) = get_ingestion_assets()
    assert asset.key == "dlt_orders"
    assert asset.metadata["write_mode"] == "replace"
    assert asset.metadata["owner"] == "sam"
    assert (asset.run.cron, asset.run.max_retries) == ("0 7 * * *", 0)


def test_checks_changed_after_the_project_was_loaded_count(project, monkeypatch) -> None:
    import phlo_dlt.decorator as decorator

    loads = []
    monkeypatch.setattr(
        decorator, "phlo_ingestion", lambda **options: lambda func: loads.append(func)
    )
    author_csv_table(project, {"csv_table": SPEC})
    _load_module(project)
    assert [row["id"] for row in loads[0]("")] == [1, 2]

    contract = project / "domains/files/ingest/orders.yml"
    (project / "inbox/orders/b.csv").write_text("id,country\n3,\n")
    with pytest.raises(CsvTableError, match=r"b\.csv, row 2: country is empty"):
        loads[0]("")
    contract.write_text(contract.read_text().replace("  required: true\n", ""))
    assert [row["id"] for row in loads[0]("")] == [1, 2, 3]
