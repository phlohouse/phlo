"""Load Excel workbooks into typed tables, laid out as the project's stencils say.

A stencil (``stencils/<name>.stencil.yaml``) says which cells and ranges of a
workbook hold what. A files source that names the ``stencil`` parser loads every
workbook that fits one: see :mod:`phlo_stencil.parser`.
"""

from __future__ import annotations

from phlo_stencil.parser import StencilParser

__all__ = ["StencilParser"]
