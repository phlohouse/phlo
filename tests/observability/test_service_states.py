"""Tests for judging whether a service works from its containers."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

import pytest

from phlo.infrastructure.container_activity import ContainerDetail
from phlo.infrastructure.service_states import container_state, service_states

NOW = datetime(2026, 12, 10, 14, 0, tzinfo=UTC)
JUST_NOW = "2026-12-10T13:59:50.000000000Z"
LONG_AGO = "2026-12-10T10:00:00.000000000Z"


def _detail(**changes: Any) -> ContainerDetail:
    values: dict[str, Any] = {
        "service": "charts",
        "name": "shop-charts-1",
        "container_id": "a" * 64,
        "hostname": "a" * 12,
        "status": "running",
        "started_at": LONG_AGO,
        "finished_at": "",
        "exit_code": 0,
        "out_of_memory": False,
        "restart_count": 0,
        "memory_limit": None,
    }
    return ContainerDetail(**{**values, **changes})


@pytest.mark.parametrize(
    ("changes", "state", "detail"),
    [
        ({}, "healthy", None),
        ({"health": "healthy"}, "healthy", None),
        ({"health": "starting"}, "starting", None),
        ({"health": "unhealthy"}, "unhealthy", "its health check fails"),
        ({"status": "created"}, "starting", None),
        # A crash loop is "running" whenever it is looked at between two crashes.
        (
            {"restart_count": 4, "exit_code": 3, "started_at": JUST_NOW},
            "restarting",
            "restarted 4 times, last exit code 3",
        ),
        (
            {"restart_count": 1, "started_at": JUST_NOW, "health": "starting"},
            "restarting",
            "restarted 1 time",
        ),
        ({"restart_count": 4, "exit_code": 3}, "healthy", None),
        (
            {"status": "restarting", "restart_count": 2, "out_of_memory": True},
            "restarting",
            "restarted 2 times, ran out of memory",
        ),
        ({"status": "exited"}, "completed", None),
        ({"status": "exited", "exit_code": 143}, "stopped", None),
        ({"status": "exited", "exit_code": 2}, "failed", "exited with code 2"),
        # The runtime starts it again after any other end, so someone stopped it.
        (
            {"status": "exited", "exit_code": 2, "restart_policy": "unless-stopped"},
            "stopped",
            None,
        ),
        ({"status": "exited", "restart_policy": "always"}, "stopped", None),
        (
            {
                "status": "exited",
                "exit_code": 127,
                "restart_policy": "unless-stopped",
                "start_error": "no such file",
            },
            "failed",
            "exited with code 127",
        ),
        (
            {"status": "exited", "exit_code": 2, "restart_policy": "on-failure"},
            "failed",
            "exited with code 2",
        ),
        (
            {"status": "exited", "exit_code": 137, "out_of_memory": True},
            "failed",
            "ran out of memory",
        ),
    ],
)
def test_one_container(changes: dict[str, Any], state: str, detail: str | None) -> None:
    found = container_state(_detail(**changes), now=NOW)
    assert (found.state, found.detail) == (state, detail)


def test_a_service_is_as_well_as_its_worst_container() -> None:
    found = service_states(
        [_detail(), _detail(health="unhealthy"), _detail(service="web"), _detail()], now=NOW
    )
    assert [(item.service, item.state) for item in found] == [
        ("charts", "unhealthy"),
        ("web", "healthy"),
    ]
