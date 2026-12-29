"""Workbook readers: what turns spreadsheets that share a layout into typed rows.

A *layout* is a file of the project that says which cells and ranges of a workbook
hold what. An installed ``workbook_reader`` knows the format of that file. It reads
workbooks with it, draws them for people, and brings the page that makes a layout.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Protocol, runtime_checkable


class WorkbookInvalid(ValueError):
    """The workbook or the layout cannot be read. The message says what to change."""


class NoLayoutFits(WorkbookInvalid):
    """The workbook can be read, and no layout of the project is for workbooks like it."""


@dataclass(frozen=True, slots=True)
class WorkbookLayout:
    """One layout of the project. ``problem`` says why it cannot be used."""

    name: str
    description: str
    path: Path
    problem: str | None = None


@dataclass(frozen=True, slots=True)
class WorkbookProblem:
    """One thing in a workbook that keeps it from being loaded, and the cells it is about.

    ``ref`` is the one cell that is wrong, or all that the field reads when that is what is wrong.
    """

    field: str
    ref: str | None
    message: str


@dataclass(frozen=True, slots=True)
class WorkbookTable:
    """The rows that a workbook gives one table."""

    name: str
    columns: Sequence[tuple[str, str]]
    rows: Sequence[Sequence[Any]]
    # What the layout calls the value or table behind each column, and the column of that table.
    # None for a column that the reader fills in itself.
    marks: Sequence[tuple[str, str | None] | None] = ()


@dataclass(frozen=True, slots=True)
class DrawnRange:
    """A range on a drawn sheet, in pixels from the top left.

    A wrong cell inside a range is a range of its own, after the one that it is in and with
    the same label.
    """

    label: str
    ref: str
    problem: str | None
    left: int
    top: int
    right: int
    bottom: int


@dataclass(frozen=True, slots=True)
class DrawnSheet:
    """A picture of one sheet, to be shown at ``width`` by ``height``."""

    name: str
    png: bytes
    width: int
    height: int
    # Whether some of the sheet is left out.
    cut: bool
    ranges: Sequence[DrawnRange] = field(default=())


@dataclass(frozen=True, slots=True)
class WorkbookReading:
    """What a layout reads from a workbook, and everything that is wrong with it."""

    layout: str
    version: str
    problems: Sequence[WorkbookProblem]
    # Empty while there is a problem.
    tables: Sequence[WorkbookTable]
    sheets: Sequence[DrawnSheet] = field(default=())


@runtime_checkable
class WorkbookReader(Protocol):
    """Reads one layout format."""

    @property
    def editor(self) -> Path:
        """The folder of the page that makes a layout, with its ``index.html``."""
        ...

    def layouts(self, root: Path) -> list[WorkbookLayout]:
        """Return the project's layouts, those that cannot be used among them."""
        ...

    def layout_path(self, root: Path, name: str) -> Path:
        """Return the file of the layout called ``name``, which need not be there yet."""
        ...

    def tables(self, name: str, text: str) -> list[str]:
        """Return the tables that a layout fills. Raises WorkbookInvalid when it cannot."""
        ...

    def read(
        self,
        workbook: bytes,
        *,
        root: Path,
        layout: str | None = None,
        text: str | None = None,
        draw: bool = False,
    ) -> WorkbookReading:
        """Read a workbook with one layout, or with whichever of the project fits.

        ``text`` is read in place of the file of ``layout``, for one that is being
        written. ``draw`` adds a picture of each sheet with the ranges on it.
        """
        ...
