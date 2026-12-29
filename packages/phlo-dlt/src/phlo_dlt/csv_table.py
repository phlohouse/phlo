"""Load a table from the CSV files in one folder (:mod:`phlo.operations.csv_table`)."""

from __future__ import annotations

from datetime import date
from pathlib import Path
from typing import Any

from phlo.operations.csv_table import (
    ROW_KEY,
    CsvTable,
    contract_path,
    contract_text,
    read_contract,
    rows_to_load,
)

_PYTHON = {"string": str, "integer": int, "number": float, "boolean": bool, "date": date}
_DLT = {
    "string": "text",
    "integer": "bigint",
    "number": "double",
    "boolean": "bool",
    "date": "date",
}


def author_csv_table(project_root: Path, values: dict[str, Any]) -> dict[str, Any]:
    """Write a new table's description and the module that loads it."""
    spec = CsvTable.model_validate(values["csv_table"])
    contract = contract_path(spec.table)
    pipeline = contract.with_suffix(".py")
    source = (
        f'"""{spec.table}: every CSV file in {spec.folder}. {contract.name} says how."""\n\n'
        "from phlo_dlt.csv_table import csv_table\n\n"
        "csv_table(__file__)\n"
    )
    for relative in (contract, pipeline):
        if (project_root / relative).exists():
            raise FileExistsError(f"{relative} is already there.")
    (project_root / contract).parent.mkdir(parents=True, exist_ok=True)
    # The module comes last: it is what the orchestrator loads, and it reads the other.
    (project_root / contract).write_text(contract_text(spec), encoding="utf-8")
    (project_root / pipeline).write_text(source, encoding="utf-8")
    return {
        "pipeline_type": "ingestion",
        "provider": "dlt",
        "domain": "files",
        "table": spec.table,
        "files": [str(contract), str(pipeline)],
        "next_steps": [],
        "metadata": {"asset_id": f"dlt_{spec.table}"},
    }


def csv_table(module: str) -> None:
    """Register the table described by the ``.yml`` file next to ``module``.

    The file is read again on every load, so a changed check or a row set aside
    counts from the next load. Only the columns and the schedule are fixed when
    the project is loaded.
    """
    import dlt
    import pandera.pandas as pa

    from phlo_dlt.decorator import phlo_ingestion

    path = Path(module).with_suffix(".yml").resolve()
    root = path.parents[3]  # domains/files/ingest/<name>.yml
    spec = read_contract(path)
    annotations: dict[str, Any] = {ROW_KEY: str}
    fields: dict[str, Any] = {"__annotations__": annotations}
    for column in spec.columns:
        annotations[column.name] = _PYTHON[column.type]
        # Whether a value may be missing is one of the checks, which can change.
        fields[column.name] = pa.Field(nullable=True)
    schema = type("CsvTableSchema", (pa.DataFrameModel,), fields)

    def load(partition_date: str = "") -> Any:
        now = read_contract(path)
        columns: dict[str, Any] = {
            column.name: {"data_type": _DLT[column.type], "nullable": True}
            for column in now.columns
        }
        columns[ROW_KEY] = {"data_type": "text", "nullable": False}
        return dlt.resource(rows_to_load(root, now), name=now.table, columns=columns)

    # Where the table comes from, on its page and in its history.
    load.__name__ = spec.folder
    load.__doc__ = f"The CSV files in {spec.folder}."
    phlo_ingestion(
        table_name=spec.table,
        unique_key=ROW_KEY,
        group="files",
        validation_schema=schema,
        layer="bronze",
        partitioned=False,
        cron=spec.schedule,
        # The table is what the files say, so a corrected or removed file leaves nothing behind.
        merge_strategy="replace",
        owner=spec.owner,
        # A bad row is still bad a minute later.
        max_retries=0,
    )(load)
