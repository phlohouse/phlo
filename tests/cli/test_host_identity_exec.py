"""CLI execs into the Dagster services run as the host user, not root (#1542)."""

from __future__ import annotations

import pytest

from phlo.cli.infrastructure.compose import host_identity_exec_args


@pytest.fixture
def linux_host(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        "phlo.infrastructure.container_backend.project_container_host_identity",
        lambda **_kwargs: (1000, 1001),
    )


@pytest.mark.parametrize("service", ["dagster", "dagster-daemon", "dagster-code"])
def test_dagster_services_exec_as_the_host_user(linux_host: None, service: str) -> None:
    assert host_identity_exec_args(service) == [
        "--user",
        "1000:1001",
        "-e",
        "HOME=/var/lib/phlo-runtime",
    ]


def test_other_services_keep_their_own_user(linux_host: None) -> None:
    assert host_identity_exec_args("trino") == []


def test_off_linux_nothing_changes(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        "phlo.infrastructure.container_backend.project_container_host_identity",
        lambda **_kwargs: None,
    )
    assert host_identity_exec_args("dagster") == []


def test_dbt_compile_hook_execs_as_the_host_user(monkeypatch: pytest.MonkeyPatch) -> None:
    from phlo_dbt import hooks

    monkeypatch.setattr(hooks.platform, "system", lambda: "Linux")
    monkeypatch.setattr(
        "phlo.infrastructure.container_backend.container_host_identity", lambda _name: (1000, 1000)
    )
    command = hooks._dagster_exec("demo-dagster-1", "dbt compile")
    assert command[command.index("--user") + 1] == "1000:1000"
    assert "HOME=/var/lib/phlo-runtime" in command
    assert "demo-dagster-1" in command
