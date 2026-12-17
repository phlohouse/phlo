"""An orchestrator's services join the stack only while it is the active orchestrator."""

from __future__ import annotations

import pytest

from phlo.plugins.discovery._service_definition import ServiceDefinition


def _service(**fields):
    return ServiceDefinition.from_dict({"name": "svc", "default": True, **fields}, None)


@pytest.mark.parametrize(("active", "expected"), [("airflow", True), ("dagster", False)])
def test_orchestrator_service_is_default_only_on_its_orchestrator(monkeypatch, active, expected):
    monkeypatch.setattr(
        "phlo.orchestrators.selection.active_orchestrator_name", lambda name=None: active
    )
    service = _service(orchestrator="airflow")
    assert service.orchestrator == "airflow"
    assert service.default is expected


def test_other_services_keep_their_default(monkeypatch):
    monkeypatch.setattr(
        "phlo.orchestrators.selection.active_orchestrator_name", lambda name=None: "airflow"
    )
    assert _service().default is True
    assert ServiceDefinition.from_dict({"name": "x"}, None).default is False
