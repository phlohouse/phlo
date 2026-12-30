"""The ``stencil`` parser turns workbooks into the rows of typed tables."""

from __future__ import annotations

import datetime as dt
from typing import TYPE_CHECKING

import pyarrow as pa
import pytest
from phlo.exceptions import PhloConfigError
from phlo_files import FileInfo
from phlo_files.parsing import ParserError, ParserRegistry
from phlo_files.source import FilesSource, FilesSourceConfig

from phlo_stencil.parser import StencilParser, WorkbookDoesNotFit
from phlo_stencil.stencils import FitsNone

if TYPE_CHECKING:
    from pathlib import Path

FILE = FileInfo("b1.xlsx", "b1.xlsx", "application/octet-stream")


def write(project: Path, name: str, text: str) -> None:
    (project / "stencils" / f"{name}.stencil.yaml").write_text(text)


def one_field(name: str, field: str) -> str:
    return (
        f"name: {name}\ndiscriminator: {{cells: [A1]}}\nversions:\n  {name}1:\n"
        f"    fields:\n      {field}\n"
    )


def test_a_stencil_fills_one_table_and_one_for_each_group_of_values(project):
    tables = {table.name: table for table in StencilParser(root=project).tables}
    assert {name: table.schema.names for name, table in tables.items()} == {
        "lab_report": [
            "stencil_version",
            "batch_id",
            "signed_on",
            "dose",
            "double",
            "note",
            "analyst",
        ],
        "lab_report_readings": ["value"],
        "lab_report_conditions": ["name", "value"],
        "lab_report_results": ["sample_id", "analyte", "value"],
    }
    lab = tables["lab_report"]
    assert lab.description == "Results from the lab, one workbook for each batch."
    assert lab.schema.field("signed_on").type == pa.date32()
    assert lab.schema.field("double").type == pa.int64()
    assert tables["lab_report_results"].schema.types == [pa.string(), pa.string(), pa.float64()]


def test_a_workbook_gives_typed_rows_that_fit_their_tables(project, workbook):
    parser = StencilParser(root=project)
    parsed = parser.parse(workbook(), FILE)
    assert parsed.tables["lab_report"] == [
        {
            "stencil_version": "v1",
            "batch_id": "B-1",
            "signed_on": dt.date(2026, 12, 1),
            "dose": 1.5,
            "double": 3,
            "note": None,
        }
    ]
    assert parsed.tables["lab_report_readings"] == [{"value": 5}, {"value": 6}, {"value": 7}]
    assert parsed.tables["lab_report_conditions"] == [
        {"name": "room", "value": "cold"},
        {"name": "light", "value": "off"},
    ]
    # A sample number that Excel holds as a number is still text.
    assert parsed.tables["lab_report_results"] == [
        {"sample_id": "101", "analyte": "glucose", "value": 5.0},
        {"sample_id": "102", "analyte": "sodium", "value": 7.25},
    ]
    assert parsed.metadata["stencil"] == "lab_report"
    for table in parser.tables:
        pa.Table.from_pylist(list(parsed.tables[table.name]), schema=table.schema)


def test_a_later_version_adds_its_columns(project, workbook):
    parsed = StencilParser(root=project).parse(workbook({"B1": "v2", "B6": "ana"}), FILE)
    [row] = parsed.tables["lab_report"]
    assert (row["stencil_version"], row["analyst"]) == ("v2", "ana")


def test_a_workbook_that_does_not_fit_says_everything_that_is_wrong(project, workbook):
    data = workbook({"B2": None, "B4": "high"}, [[1, "glucose", "lots"]])
    with pytest.raises(WorkbookDoesNotFit) as error:
        StencilParser(root=project).parse(data, FILE)
    message = str(error.value)
    assert "lab_report v1" in message
    assert "Batch ID (B2)" in message
    assert "'high' is not a number" in message
    assert "(C9): value: 'lots' is not a number" in message


def test_a_computed_value_of_another_type_is_an_error(project, workbook, lab):
    write(project, "lab_report", lab.replace("{dose} * 2", "{dose} * 1.5"))
    with pytest.raises(ValueError, match="2.25 is not int"):
        StencilParser(root=project).parse(workbook(), FILE)


def test_a_workbook_of_no_stencil_is_an_error(project, workbook):
    write(project, "lab_report", one_field("lab_report", "a: {cell: C3, type: int}"))
    with pytest.raises(FitsNone, match="fits none of the stencils: lab_report"):
        StencilParser(root=project).parse(workbook(), FILE)


def test_every_stencil_is_tried_or_only_the_one_named(project, workbook):
    write(project, "invoice", one_field("invoice", "total: {cell: B4, type: float}"))
    registry = ParserRegistry([StencilParser(root=project)])
    both, one = registry.get("stencil"), registry.get("stencil:invoice")
    assert {table.name for table in one.tables} == {"invoice"}
    assert {"invoice", "lab_report"} < {table.name for table in both.tables}
    assert both.parse(workbook({"A1": "invoice1"}), FILE).metadata["stencil"] == "invoice"
    assert both.parse(workbook({"A1": "Batch"}), FILE).metadata["stencil"] == "lab_report"


def test_an_edited_stencil_reads_its_workbooks_again(project, lab):
    before = StencilParser(root=project)
    first = before.version
    write(project, "lab_report", lab + "\n")
    assert before.version == first  # What it read is what it goes by.
    assert StencilParser(root=project).version != first


def test_the_stencil_parser_is_never_chosen_by_itself(project):
    registry = ParserRegistry([StencilParser(root=project)])
    assert registry.choose(FILE) is None


@pytest.mark.parametrize(
    ("name", "text", "error", "message"),
    [
        ("Lab", one_field("Lab", "a: {cell: B2}"), PhloConfigError, "cannot name a table"),
        ("a", one_field("a", "rows: {range: 'A2:B', type: table}"), PhloConfigError, "not name"),
        ("a", one_field("a", "x: {cell: B2, type: any}"), PhloConfigError, "has the type any"),
        ("a", "versions: [", ParserError, "a.stencil.yaml"),
        (
            "a",
            one_field("a", "t: {range: 'A2:B', type: table, columns: {A: x y, B: x-y}}"),
            PhloConfigError,
            "two columns called x_y",
        ),
        (
            "a",
            one_field("a", "x: {cell: B2}")
            + "  a2:\n    fields:\n      x: {cell: B2, type: int}\n",
            PhloConfigError,
            "x of a is int in one version and str in another",
        ),
        (
            "a",
            one_field("a", "x: {cell: B2}")
            + "  a2:\n    fields:\n      x: {range: 'B2:B4', type: 'list[int]'}\n",
            PhloConfigError,
            "one value in one version and several in another",
        ),
    ],
)
def test_a_stencil_that_cannot_fill_tables_is_refused(project, name, text, error, message):
    write(project, name, text)
    with pytest.raises(error, match=message):
        _ = StencilParser(name, root=project).tables


def test_a_project_without_that_stencil_says_so(project):
    with pytest.raises(ParserError, match="stencils/other.stencil.yaml"):
        _ = StencilParser("other", root=project).tables


def test_the_files_source_loads_a_folder_of_workbooks(project, workbook):
    (project / "inbox" / "b1.xlsx").write_bytes(workbook())
    (project / "inbox" / "b2.xlsx").write_bytes(workbook({"B2": "B-2"}, [[1, "zinc", 2]]))
    config = FilesSourceConfig(name="lab", location="inbox", parsers={"*.xlsx": "stencil"})
    source = FilesSource(
        config, registry=ParserRegistry([StencilParser(root=project)]), root=project
    )
    assert {row["status"] for row in source.catalogue_rows()} == {"parsed"}
    source.commit("catalogue")
    results = list(source.table_rows("stencil", "lab_report_results"))
    assert [(r["file_path"], r["file_row"], r["analyte"]) for r in results] == [
        ("b1.xlsx", 1, "glucose"),
        ("b1.xlsx", 2, "sodium"),
        ("b2.xlsx", 1, "zinc"),
    ]
