"""Tests for the wait until Dagster's container can run commands."""

from __future__ import annotations

from subprocess import CompletedProcess

import click
import pytest
from phlo.infrastructure.container_activity import ContainerDetail, ContainerLine

from phlo_dagster import startup_wait
from phlo_dagster.startup_wait import wait_for_dagster_runtime


class Backend:
    """A runtime with one Dagster container, in the given state."""

    name = "podman"

    def __init__(self, status: str = "running", restarts: int = 0) -> None:
        self.status = status
        self.restarts = restarts

    def container_exec_cmd(self, *, container_name, command, **_options):
        return ["podman", "exec", container_name, *command]

    def project_events(self, project_name, *, since, until):
        return []

    def project_container_details(self, project_name):
        return [
            ContainerDetail(
                service="dagster",
                name="shop-dagster-1",
                container_id="c1",
                hostname="c1",
                status=self.status,
                started_at="",
                finished_at="",
                exit_code=1,
                out_of_memory=False,
                restart_count=self.restarts,
                memory_limit=None,
            )
        ]

    def container_output(self, container, *, since, until, limit):
        return [ContainerLine(at="", text="invalid peer certificate")]

    def watch_events_command(self):
        return []


@pytest.fixture
def clock(monkeypatch):
    """Time that only passes in the pauses between two looks."""
    now = [0.0]
    monkeypatch.setattr(startup_wait, "_monotonic", lambda: now[0])
    monkeypatch.setattr(
        startup_wait, "_sleep", lambda seconds: now.__setitem__(0, now[0] + seconds)
    )
    monkeypatch.setattr(startup_wait, "get_project_name", lambda: "shop")
    return now


def _answers(monkeypatch, ready_after: int | None) -> list[list[str]]:
    calls: list[list[str]] = []

    def run(cmd, **_options):
        calls.append(cmd)
        done = ready_after is not None and len(calls) > ready_after
        return CompletedProcess(cmd, 0 if done else 1)

    monkeypatch.setattr(startup_wait.subprocess, "run", run)
    return calls


def test_a_container_that_is_ready_is_asked_once(monkeypatch, clock, capsys) -> None:
    calls = _answers(monkeypatch, ready_after=0)

    wait_for_dagster_runtime("shop-dagster-1", backend=Backend())

    assert [call[:3] for call in calls] == [["podman", "exec", "shop-dagster-1"]]
    assert "test -f /tmp/phlo-dagster-ready" in calls[0][-1]
    assert "phlo_dagster.framework.definitions" in calls[0][-1]
    assert capsys.readouterr() == ("", "")


def test_a_slow_start_says_once_what_the_command_waits_for(monkeypatch, clock, capsys) -> None:
    _answers(monkeypatch, ready_after=30)

    wait_for_dagster_runtime("shop-dagster-1", backend=Backend(restarts=4))

    said = capsys.readouterr()
    assert said.err == "Waiting for Dagster to finish starting...\n"
    # The result of --json stays alone on stdout.
    assert said.out == ""


@pytest.mark.parametrize(
    ("status", "restarts", "why"),
    [
        ("restarting", 7, "Dagster keeps stopping while it starts (7 times so far)."),
        ("exited", 0, "Dagster stopped while it was starting."),
    ],
)
def test_a_container_that_cannot_start_ends_the_wait(
    monkeypatch, clock, status, restarts, why
) -> None:
    calls = _answers(monkeypatch, ready_after=None)

    with pytest.raises(click.ClickException) as failed:
        wait_for_dagster_runtime("shop-dagster-1", backend=Backend(status, restarts))

    assert len(calls) == 1
    assert why in failed.value.message
    assert "invalid peer certificate" in failed.value.message
    assert "phlo services logs --tail 120 dagster" in failed.value.message


def test_one_restart_is_waited_for(monkeypatch, clock) -> None:
    _answers(monkeypatch, ready_after=3)

    wait_for_dagster_runtime("shop-dagster-1", backend=Backend("restarting", 1))


def test_a_start_that_never_ends_is_given_up(monkeypatch, clock) -> None:
    _answers(monkeypatch, ready_after=None)

    with pytest.raises(click.ClickException, match="did not finish starting in 20 seconds"):
        wait_for_dagster_runtime("shop-dagster-1", timeout_seconds=20, backend=Backend())
