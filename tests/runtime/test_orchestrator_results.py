"""What orchestrators store about a result is always plain JSON."""

from __future__ import annotations

import json
from datetime import date

import pytest

from phlo.orchestrators.results import json_safe

pytestmark = pytest.mark.core_regression


class _Record(tuple):
    """A tool's own tuple that refuses to be looked into."""

    def __iter__(self):
        raise TypeError("not iterable")

    def __repr__(self) -> str:
        return "record"


def test_anything_becomes_json() -> None:
    value = {1: float("nan"), "day": date(2026, 1, 2), "seen": (1, {"a"}), "tool": _Record((1,))}
    assert json.loads(json.dumps(json_safe(value), allow_nan=False)) == {
        "1": "nan",
        "day": "2026-01-02",
        "seen": [1, ["a"]],
        "tool": "record",
    }
