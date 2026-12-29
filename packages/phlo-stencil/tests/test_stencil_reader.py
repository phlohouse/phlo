"""What Observatory reads and draws of a workbook, and the source that it writes."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

import pytest
from phlo.capabilities.workbook_readers import NoLayoutFits, WorkbookInvalid, WorkbookProblem

from phlo_stencil.authoring import CONTRIBUTION_ID, WorkbooksAuthoringProvider
from phlo_stencil.reader import StencilWorkbookReader

READER = StencilWorkbookReader()


def test_reads_a_workbook_with_the_layout_that_fits(
    project: Path, workbook: Callable[..., bytes]
) -> None:
    reading = READER.read(workbook(), root=project)

    assert (reading.layout, reading.version, reading.problems) == ("lab_report", "v1", [])
    results = next(table for table in reading.tables if table.name == "lab_report_results")
    assert results.columns == [("sample_id", "str"), ("analyte", "str"), ("value", "float")]
    assert results.rows == [["101", "glucose", 5.0], ["102", "sodium", 7.25]]
    # The names of the layout, by which its editor finds them.
    assert results.marks == [
        ("results", "Sample ID"),
        ("results", "analyte"),
        ("results", "value"),
    ]
    values = reading.tables[0]
    marks = dict(zip([name for name, _ in values.columns], values.marks, strict=True))
    assert marks["stencil_version"] is None
    assert (marks["batch_id"], marks["signed_on"]) == (("Batch ID", None), ("signedOn", None))
    assert reading.sheets == []


def test_draws_the_ranges_and_marks_the_wrong_one(
    project: Path, workbook: Callable[..., bytes]
) -> None:
    reading = READER.read(workbook({"B4": "a lot"}), root=project, layout="lab_report", draw=True)

    assert reading.tables == []
    assert reading.problems == [WorkbookProblem("dose", "B4", reading.problems[0].message)]
    (sheet,) = reading.sheets
    assert sheet.png.startswith(b"\x89PNG")
    wrong = [drawn.ref for drawn in sheet.ranges if drawn.problem]
    assert wrong == ["B4"]
    for drawn in sheet.ranges:
        assert 0 <= drawn.left < drawn.right <= sheet.width
        assert 0 <= drawn.top < drawn.bottom <= sheet.height


def test_only_the_wrong_cell_of_a_table_is_marked(
    project: Path, workbook: Callable[..., bytes]
) -> None:
    data = workbook(results=[[101, "glucose", 5], [102, "sodium", "high"]])

    reading = READER.read(data, root=project, draw=True)

    message = "value: 'high' is not a number"
    assert reading.problems == [WorkbookProblem("results", "C10", message)]
    table, cell = (drawn for drawn in reading.sheets[0].ranges if drawn.label == "results")
    assert (table.ref, table.problem) == ("A8:C", None)
    assert (cell.ref, cell.problem) == ("C10", message)
    assert table.left < cell.left < cell.right == table.right
    assert table.top < cell.top < cell.bottom == table.bottom


def test_an_edit_that_is_not_saved_yet_is_what_reads(
    project: Path, workbook: Callable[..., bytes], lab: str
) -> None:
    edited = lab.replace("Batch ID", "batch")

    reading = READER.read(workbook(), root=project, layout="lab_report", text=edited)

    assert "batch" in [name for name, _ in reading.tables[0].columns]
    assert (project / "stencils" / "lab_report.stencil.yaml").read_text() == lab


def test_a_broken_layout_is_listed_and_does_not_stop_the_others(
    project: Path, workbook: Callable[..., bytes]
) -> None:
    (project / "stencils" / "broken.stencil.yaml").write_text("versions: [")

    layouts = {layout.name: layout.problem for layout in READER.layouts(project)}

    assert layouts["lab_report"] is None
    assert layouts["broken"]
    assert READER.read(workbook(), root=project).layout == "lab_report"


def test_says_when_no_layout_is_for_the_workbook(
    project: Path, workbook: Callable[..., bytes]
) -> None:
    (project / "stencils" / "lab_report.stencil.yaml").write_text(
        "name: a\ndescription: b\ndiscriminator: {cells: [B1]}\n"
        "versions:\n  other:\n    fields: {a: {cell: C3, type: int}}\n"
    )
    with pytest.raises(NoLayoutFits, match="lab_report"):
        READER.read(workbook(), root=project)


def test_a_file_that_is_no_workbook_is_refused(project: Path) -> None:
    with pytest.raises(WorkbookInvalid, match="not an Excel workbook"):
        READER.read(b"no workbook", root=project, layout="lab_report")


def test_the_editor_is_a_page() -> None:
    assert (READER.editor / "index.html").is_file()


def test_writes_a_source_once_for_a_stencil_of_the_project(project: Path) -> None:
    provider = WorkbooksAuthoringProvider()
    request = {"contribution_id": CONTRIBUTION_ID, "table": "lab_report"}

    written = provider.create_workflow(project_root=project, request=request)

    assert written["files"] == ["workflows/ingestion/workbooks/lab_report.py"]
    module = (project / written["files"][0]).read_text()
    compile(module, "lab_report.py", "exec")
    assert '"stencil:lab_report"' in module
    assert 'location="inbox/lab_report"' in module
    with pytest.raises(FileExistsError):
        provider.create_workflow(project_root=project, request=request)


@pytest.mark.parametrize("name", ["", "../lab_report", "missing"])
def test_writes_no_source_without_a_stencil(project: Path, name: str) -> None:
    with pytest.raises(ValueError, match="does not have"):
        WorkbooksAuthoringProvider().create_workflow(project_root=project, request={"table": name})
