"""The ``stencil`` file parser: ``parsers={"*.xlsx": "stencil"}`` on a files source.

``stencil`` tries every stencil of the project, and ``stencil:lab_report`` only
that one. A workbook has to fit completely: one that matches no version, or has an
empty range or a value of the wrong type, is an error that says everything that is
wrong with it, and no table changes until it is corrected or taken away.
"""

from __future__ import annotations

import hashlib
from functools import cached_property
from typing import TYPE_CHECKING

from phlo.config.env import resolve_project_root
from phlo_files import FileInfo, FilledTable, Parsed
from phlo_files.parsing import ParserError

from phlo_stencil.stencils import (
    FOLDER,
    SUFFIX,
    StencilInvalid,
    inspect,
    parse_stencil,
    schema_name,
    stencil_path,
    stencil_paths,
)
from phlo_stencil.tables import rows_of, tables_of

if TYPE_CHECKING:
    from pathlib import Path

    from stencilpy.inspection import Inspection
    from stencilpy.schema import StencilSchema

# Changes when the same stencil and workbook would give other rows.
_READING = "1"
_SAID_AT_MOST = 10


class WorkbookDoesNotFit(ValueError):
    """A workbook that its stencil cannot read, with everything that is wrong with it."""


def said(inspection: Inspection) -> str:
    """Say what is wrong with a workbook, in one line."""
    problems = [
        f"{problem.field} ({problem.ref}): {problem.message}"
        if problem.ref
        else f"{problem.field}: {problem.message}"
        for problem in inspection.problems
    ]
    more = len(problems) - _SAID_AT_MOST
    return "; ".join(problems[:_SAID_AT_MOST]) + (f"; and {more} more" if more > 0 else "")


class StencilParser:
    """Reads workbooks with the stencils of the project as they were when it was made."""

    # Never chosen by itself: a source says that its workbooks are read with stencils.
    extensions: frozenset[str] = frozenset()
    media_types: frozenset[str] = frozenset()
    priority = 0

    def __init__(self, only: str | None = None, root: Path | None = None) -> None:
        self._only = only
        self._root = root
        self.name = f"stencil:{only}" if only else "stencil"

    def choose(self, stencil: str) -> StencilParser:
        """Return the parser that reads with one stencil."""
        return StencilParser(stencil, self._root)

    @cached_property
    def _texts(self) -> dict[Path, str]:
        root = self._root or resolve_project_root()
        paths = [stencil_path(root, self._only)] if self._only else stencil_paths(root)
        return {path: path.read_text(encoding="utf-8") for path in paths if path.is_file()}

    @cached_property
    def version(self) -> str:
        """Name what the stencils say, so that an edited one reads its workbooks again."""
        digest = hashlib.sha256(_READING.encode())
        for path, text in self._texts.items():
            digest.update(f"\0{path.name}\0{text}".encode())
        return digest.hexdigest()[:12]

    @cached_property
    def _schemas(self) -> list[StencilSchema]:
        if not self._texts:
            what = f"{FOLDER}/{self._only}{SUFFIX}" if self._only else f"a stencil in {FOLDER}/"
            raise ParserError(f"The project does not have {what}")
        try:
            return [parse_stencil(path, text) for path, text in self._texts.items()]
        except StencilInvalid as exc:
            raise ParserError(str(exc)) from exc

    @cached_property
    def tables(self) -> tuple[FilledTable, ...]:
        """Return the tables that these stencils fill."""
        return tuple(table for schema in self._schemas for table in tables_of(schema))

    def parse(self, data: bytes, file: FileInfo) -> Parsed:
        """Read one workbook, or raise with everything that keeps it from being loaded."""
        found = inspect(self._schemas, data)
        name = schema_name(found.schema)
        if found.problems:
            raise WorkbookDoesNotFit(
                f"It does not fit {name} {found.version.version_key}: {said(found)}"
            )
        rows = rows_of(found)
        return Parsed(
            metadata={
                "stencil": name,
                "stencil_version": found.version.version_key,
                "rows": {table: len(of) for table, of in rows.items() if table != name},
            },
            tables=rows,
        )
