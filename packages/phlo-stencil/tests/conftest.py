"""A project with a lab report's stencil, and workbooks that fit it."""

from __future__ import annotations

import datetime as dt
import io
from typing import TYPE_CHECKING, Any

import pytest
from openpyxl import Workbook

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

LAB = """\
name: lab_report
description: Results from the lab, one workbook for each batch.
discriminator: {cells: [B1]}
versions:
  v1:
    fields:
      Batch ID: {cell: B2}
      signedOn: {cell: B3, type: date}
      dose: {cell: B4, type: float}
      double: {computed: "{dose} * 2", type: int}
      note: {cell: B5}
      readings: {range: "G2:G4", type: "list[int]"}
      conditions: {range: "I2:J3", type: "dict[str, str]"}
      results:
        range: A8:C
        type: table
        columns: {A: Sample ID, B: analyte, C: {name: value, type: float}}
    validation:
      note: {required: false}
  v2:
    extends: v1
    fields:
      analyst: {cell: B6}
"""


def _workbook(cells: dict[str, Any] | None = None, results: list[list[Any]] | None = None) -> bytes:
    """Return a workbook that fits version v1, but for the cells given."""
    book = Workbook()
    sheet = book.active
    values = {
        "B1": "v1",
        "B2": "B-1",
        "B3": dt.date(2026, 12, 1),
        "B4": 1.5,
        "G2": 5,
        "G3": 6,
        "G4": 7,
        "I2": "room",
        "J2": "cold",
        "I3": "light",
        "J3": "off",
        **dict(zip(("A8", "B8", "C8"), ("Sample ID", "Analyte", "Value"), strict=True)),
        **(cells or {}),
    }
    for cell, value in values.items():
        sheet[cell] = value
    rows = [[101, "glucose", 5], [102, "sodium", 7.25]] if results is None else results
    for number, row in enumerate(rows, start=9):
        for column, value in enumerate(row, start=1):
            sheet.cell(number, column, value)
    out = io.BytesIO()
    book.save(out)
    return out.getvalue()


@pytest.fixture
def project(tmp_path: Path) -> Path:
    """A project folder with the lab stencil and an empty inbox."""
    (tmp_path / "stencils").mkdir()
    (tmp_path / "stencils" / "lab_report.stencil.yaml").write_text(LAB)
    (tmp_path / "inbox").mkdir()
    (tmp_path / ".phlo").mkdir()
    return tmp_path


@pytest.fixture
def lab() -> str:
    """The text of the lab stencil."""
    return LAB


@pytest.fixture
def workbook() -> Callable[..., bytes]:
    """Makes a workbook that fits version v1, but for the cells given."""
    return _workbook
