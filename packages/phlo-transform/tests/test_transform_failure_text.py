"""A model that the engine never built says what the engine refused."""

from __future__ import annotations

from phlo_transform.assets import _failure_text
from phlo_transform.workspace import reported_errors

REFUSED = "gold.orders: needs a full rebuild. Run it with --full-refresh"


def test_a_refused_build_gives_the_engines_reason() -> None:
    payload = {
        "diagnostics": [
            {"severity": "warning", "path": "gold.orders", "message": "slow"},
            {
                "severity": "error",
                "path": "gold.orders",
                "message": "needs a full rebuild. Run it with --full-refresh",
            },
        ]
    }

    assert _failure_text("missing", {}, [], reported_errors(payload)) == {"error": REFUSED}


def test_a_models_own_failure_comes_first() -> None:
    report = {"failure": {"message": "column city is missing"}}

    assert _failure_text("failed", report, [], [REFUSED]) == {"error": "column city is missing"}
