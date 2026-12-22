"""Service health alerts from the read-only alerts Docker proxy."""

from __future__ import annotations

import socket

import pytest
import requests

from phlo_alerting import service_health
from phlo_alerting.service_health import ContainerHealthSource


def _container(service: str, state: str, status: str, project: str = "demo", cid: str = "c"):
    return {
        "Id": f"{cid}{service}",
        "State": state,
        "Status": status,
        "Labels": {
            "com.docker.compose.project": project,
            "com.docker.compose.service": service,
        },
    }


@pytest.fixture()
def docker(monkeypatch):
    listing: list[dict] = []
    monkeypatch.setattr(socket, "gethostname", lambda: "selfid")
    monkeypatch.setattr(service_health, "runs_in_container", lambda: True)

    class Response:
        def raise_for_status(self):
            if listing and listing[0] == "down":
                raise requests.ConnectionError("no proxy")

        def json(self):
            return listing

    def get(url, params, timeout):
        assert url == "http://alerts-docker:2375/containers/json"
        return Response()

    monkeypatch.setattr(service_health.requests, "get", get)
    return listing


def _me() -> dict:
    return {
        "Id": "selfid123",
        "State": "running",
        "Status": "Up",
        "Labels": {
            "com.docker.compose.project": "demo",
            "com.docker.compose.service": "dagster-code",
        },
    }


def test_transitions_alert_once_and_recover(docker) -> None:
    source = ContainerHealthSource()
    docker[:] = [
        _me(),
        _container("trino", "running", "Up 2 minutes (unhealthy)"),
        _container("minio-setup", "exited", "Exited (0) 1 minute ago"),
        _container("nessie", "restarting", "Restarting (1) 3 seconds ago"),
        _container("postgres", "running", "Up (unhealthy)", project="other-stack"),
    ]
    events, state = source.collect({})
    assert [(e.kind, e.subject) for e in events] == [
        ("service_unhealthy", "nessie"),
        ("service_unhealthy", "trino"),
    ]
    assert "health check is failing" in events[1].message

    again, state = source.collect(state)
    assert again == []

    docker[:] = [_me(), _container("trino", "running", "Up (healthy)")]
    recovered, state = source.collect(state)
    assert [(e.kind, e.subject) for e in recovered] == [
        ("service_recovered", "nessie"),
        ("service_recovered", "trino"),
    ]
    assert state == {"unhealthy": {}}


def test_non_zero_exit_is_unhealthy(docker) -> None:
    docker[:] = [_me(), _container("dbt-setup", "exited", "Exited (2) 5 seconds ago")]
    events, _ = ContainerHealthSource().collect({})
    assert events[0].subject == "dbt-setup" and "code 2" in events[0].message


def test_unreachable_proxy_is_reported_not_silent(docker) -> None:
    docker[:] = ["down"]
    events, state = ContainerHealthSource().collect({"unhealthy": {"trino": "x"}})
    assert [e.title for e in events] == ["Service health cannot be checked"]
    assert set(state["unhealthy"]) == {"service-health", "trino"}


def test_a_project_without_a_stack_has_no_services_to_watch(docker, monkeypatch) -> None:
    monkeypatch.setattr(service_health, "runs_in_container", lambda: False)
    docker[:] = ["down"]
    assert ContainerHealthSource().collect({}) == ([], {})
