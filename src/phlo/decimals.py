"""Decimal numbers as text."""

from __future__ import annotations

from decimal import Decimal
from typing import Any


def plain_decimal(value: Any) -> Any:
    """Write a decimal with all its digits, and leave any other value alone.

    Python writes the zero of a ``DECIMAL(38, 9)`` column as ``0E-9``, which a spreadsheet
    or a person does not read as a zero.
    """
    return format(value, "f") if isinstance(value, Decimal) else value


__all__ = ["plain_decimal"]
