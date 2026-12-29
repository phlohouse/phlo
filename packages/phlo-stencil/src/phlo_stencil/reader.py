"""Reads and draws workbooks for Observatory, with the project's stencils."""

from __future__ import annotations

from importlib.resources import files
from pathlib import Path

from phlo.capabilities.workbook_readers import (
    DrawnRange,
    DrawnSheet,
    NoLayoutFits,
    WorkbookInvalid,
    WorkbookLayout,
    WorkbookProblem,
    WorkbookReading,
    WorkbookTable,
)
from phlo.exceptions import PhloConfigError
from sheetmap import Preview, SheetmapError
from sheetmap import draw as draw_sheets
from stencilpy.errors import StencilError
from stencilpy.inspection import Inspection
from stencilpy.mapping import sheet_map
from stencilpy.schema import StencilSchema

from phlo_stencil.stencils import (
    FitsNone,
    NotAWorkbook,
    StencilInvalid,
    inspect,
    parse_stencil,
    schema_name,
    stencil_path,
    stencil_paths,
)
from phlo_stencil.tables import column_words, marks_of, rows_of, tables_of

# Enough of a long sheet to see what the ranges are, and sharp on every screen.
_PREVIEW = Preview(rows=200, columns=60)
_SCALE = 2


class StencilWorkbookReader:
    """The ``workbook_reader`` that keeps its layouts in ``stencils/``."""

    @property
    def editor(self) -> Path:
        """Return the folder of stencil's own editor, which runs inside another page."""
        return Path(str(files("stencilpy") / "ui_dist"))

    def layouts(self, root: Path) -> list[WorkbookLayout]:
        """Return the project's stencils, with what is wrong with those that cannot be used."""
        return [self._layout(path) for path in stencil_paths(root)]

    def _layout(self, path: Path) -> WorkbookLayout:
        name = path.name.split(".")[0]
        try:
            schema = parse_stencil(path, path.read_text(encoding="utf-8"))
            _tables(schema)
        except (OSError, UnicodeDecodeError, StencilInvalid, WorkbookInvalid) as exc:
            return WorkbookLayout(name, "", path, problem=str(exc))
        return WorkbookLayout(name, schema.description, path)

    def layout_path(self, root: Path, name: str) -> Path:
        """Return the file of a stencil."""
        return stencil_path(root, name)

    def tables(self, name: str, text: str) -> list[str]:
        """Return the tables that a stencil fills, or say why it cannot fill any."""
        return list(_tables(_parsed(stencil_path(Path(), name), text)))

    def read(
        self,
        workbook: bytes,
        *,
        root: Path,
        layout: str | None = None,
        text: str | None = None,
        draw: bool = False,
    ) -> WorkbookReading:
        """Read a workbook, and say what is wrong with it and where."""
        found = self._inspected(workbook, root, layout, text)
        tables = _tables(found.schema)
        # A computed value can still be of the wrong type, which only its table knows.
        problems = [WorkbookProblem(p.field, p.ref, p.message) for p in found.problems]
        rows: dict[str, list[dict]] = {}
        if not problems:
            try:
                rows = rows_of(found)
            except ValueError as exc:
                problems = [WorkbookProblem(schema_name(found.schema), None, str(exc))]
        marks = marks_of(found)
        return WorkbookReading(
            layout=schema_name(found.schema),
            version=found.version.version_key,
            problems=problems,
            tables=[
                WorkbookTable(
                    name,
                    tables[name],
                    [[row.get(column) for column, _ in tables[name]] for row in of],
                    [marks[name].get(column) for column, _ in tables[name]],
                )
                for name, of in rows.items()
            ],
            sheets=_drawn(found, workbook) if draw else [],
        )

    def _inspected(
        self, workbook: bytes, root: Path, layout: str | None, text: str | None
    ) -> Inspection:
        if layout is not None:
            path = stencil_path(root, layout)
            if text is None:
                text = _text(path)
            schemas = [_parsed(path, text)]
        else:
            usable = [found.path for found in self.layouts(root) if found.problem is None]
            schemas = [_parsed(path, _text(path)) for path in usable]
            if not schemas:
                raise NoLayoutFits("The project has no stencil that can be used")
        try:
            return inspect(schemas, workbook)
        except FitsNone as exc:
            raise NoLayoutFits(str(exc)) from exc
        except (NotAWorkbook, StencilError) as exc:
            raise WorkbookInvalid(str(exc)) from exc


def _text(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8")
    except FileNotFoundError as exc:
        raise WorkbookInvalid(f"The project has no {path.name}") from exc
    except (OSError, UnicodeDecodeError) as exc:
        raise WorkbookInvalid(f"{path.name} cannot be read: {exc}") from exc


def _parsed(path: Path, text: str) -> StencilSchema:
    try:
        return parse_stencil(path, text)
    except StencilInvalid as exc:
        raise WorkbookInvalid(str(exc)) from exc


def _tables(schema: StencilSchema) -> dict[str, list[tuple[str, str]]]:
    try:
        return {table.name: column_words(table.schema) for table in tables_of(schema)}
    except PhloConfigError as exc:
        raise WorkbookInvalid(". ".join([exc.message, *exc.suggestions])) from exc


def _drawn(found: Inspection, workbook: bytes) -> list[DrawnSheet]:
    drawing = sheet_map(
        found.schema, found.version.version_key, workbook, problems=found.problems, strict=False
    )
    try:
        sheets = draw_sheets(drawing, preview=_PREVIEW, scale=_SCALE)
    except SheetmapError as exc:
        raise WorkbookInvalid(str(exc)) from exc
    return [
        DrawnSheet(
            name=sheet.sheet,
            png=sheet.png,
            width=sheet.width,
            height=sheet.height,
            cut=sheet.cut,
            ranges=[
                DrawnRange(region.label, at.ref, at.problem, at.left, at.top, at.right, at.bottom)
                for region in sheet.regions
                for at in (region, *region.problem_cells)
            ],
        )
        for sheet in sheets
    ]
