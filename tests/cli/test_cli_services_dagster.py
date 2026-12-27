"""Tests for Dagster container lookup.

Lookup order is fixed: the name Compose gives first, then the legacy
webserver name, and finally a regex match that always excludes the daemon container. No candidate resolving raises instead of
returning a wrong container.
"""

from __future__ import annotations

import pytest
from phlo_dagster.containers import find_dagster_container

pytestmark = pytest.mark.usefixtures("installed_once")


def _install_container_runtime(
    monkeypatch: pytest.MonkeyPatch, *, running_containers: list[str]
) -> dict[str, object]:
    """Patch the runtime boundary so the real resolution chain executes."""
    recorded: dict[str, object] = {}

    def fake_list_running_containers(project_name: str) -> list[str]:
        recorded["list_project_name"] = project_name
        return list(running_containers)

    monkeypatch.setattr(
        "phlo.infrastructure.containers.list_running_containers",
        fake_list_running_containers,
    )
    return recorded


@pytest.mark.parametrize(
    ("running_containers", "expected"),
    [
        (
            ["myproj-postgres-1", "myproj-dagster-1", "myproj-dagster-webserver-1"],
            "myproj-dagster-1",
        ),
        (["myproj-postgres-1", "myproj-dagster-webserver-1"], "myproj-dagster-webserver-1"),
    ],
    ids=["new-name", "legacy-name"],
)
def test_find_dagster_container_falls_back(
    monkeypatch: pytest.MonkeyPatch, running_containers: list[str], expected: str
) -> None:
    _install_container_runtime(monkeypatch, running_containers=running_containers)

    assert find_dagster_container("myproj") == expected


def test_find_dagster_container_regex_fallback(monkeypatch: pytest.MonkeyPatch) -> None:
    recorded = _install_container_runtime(
        monkeypatch,
        running_containers=["myproj-weird-dagster-web-9f2e"],
    )

    assert find_dagster_container("myproj") == "myproj-weird-dagster-web-9f2e"
    assert recorded["list_project_name"] == "myproj"


def test_find_dagster_container_regex_excludes_daemon_but_finds_webserver(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Daemon containers match the include regex yet must never be candidates."""
    _install_container_runtime(
        monkeypatch,
        # The daemon name deliberately appears before the webserver-like candidate,
        # so a regex scan without exclusion would pick the daemon first.
        running_containers=[
            "myproj-dagster-daemon-9c1f",
            "myproj-fallback-dagster-webserver-77aa",
        ],
    )

    chosen = find_dagster_container("myproj")

    assert chosen == "myproj-fallback-dagster-webserver-77aa"
    assert "daemon" not in chosen


def test_find_dagster_container_raises_when_no_containers(monkeypatch: pytest.MonkeyPatch) -> None:
    _install_container_runtime(
        monkeypatch,
        # Only the daemon matches the include regex; excluding it must leave
        # nothing to choose instead of returning a wrong container.
        running_containers=["myproj-postgres-1", "myproj-dagster-daemon-9c1f"],
    )

    with pytest.raises(
        RuntimeError,
        match=r"Could not find running dagster container for project 'myproj'",
    ):
        find_dagster_container("myproj")


@pytest.mark.parametrize(
    ("ordered", "available", "expected"),
    [
        (["a", "b", "c"], ["c", "b"], "b"),
        (["a", "b"], ["x", "y"], None),
        (["", "b"], ["b"], "b"),
    ],
    ids=["first-match", "no-match", "skips-empty"],
)
def test_select_first_existing(ordered, available, expected) -> None:
    from phlo.infrastructure import select_first_existing

    assert select_first_existing(ordered, available) == expected
