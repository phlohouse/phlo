"""Values of an answer in forms that JSON and CSV have too."""

from __future__ import annotations

import json
import math
from typing import Any

from phlo.decimals import plain_decimal


def finite(value: Any) -> Any:
    """Write infinity and NaN in ``value``, also in lists, as words, and decimals as text.

    JSON has no such numbers, and would round a long decimal. It has no bytes either, so
    those become hexadecimal digits.
    """
    if isinstance(value, (bytes, bytearray, memoryview)):
        return bytes(value).hex()
    if isinstance(value, float) and not math.isfinite(value):
        return "NaN" if math.isnan(value) else "Infinity" if value > 0 else "-Infinity"
    if isinstance(value, dict):
        return {key: finite(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [finite(item) for item in value]
    return plain_decimal(value)


def csv_cell(value: Any) -> Any:
    """Write ``value`` as a file shows it: true and false, and lists and structs as JSON."""
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, (dict, list, tuple)):
        return json.dumps(value, default=str, ensure_ascii=False)
    return value


__all__ = ["csv_cell", "finite"]
