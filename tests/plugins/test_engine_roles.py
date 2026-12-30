"""Roles whose provider follows from the query engine that the project picked."""

from __future__ import annotations

from dataclasses import replace
from typing import TYPE_CHECKING

import pytest

from phlo.plugins.discovery.engine_roles import bind_engine_roles
from phlo.plugins.discovery.service_roles import RoleBinder, ServiceRoleError
from tests.support import _service as service_definition

if TYPE_CHECKING:
    from pathlib import Path


@pytest.fixture
def services(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("PHLO_PROJECT_PATH", str(tmp_path))
    charts = replace(
        service_definition("charts", depends_on=["postgres"]),
        requires=["sql_endpoint", "object_store"],
        compose={"environment": {"DRIVER": "{{sql_endpoint.driver?}}"}, "ports": [8088]},
        hooks={"post_start": [{"environment": {"URI": "{{ sql_endpoint.uri }}"}}]},
        client_settings={
            "sql_endpoint": {"secret_env": {"READER": "x"}},
            "sign_in": {"environment": {}},
        },
    )
    fast = replace(
        service_definition("fast"),
        provides={"sql_endpoint": {"query_engine": "fast", "uri": "fast://", "driver": "f==1"}},
    )
    api = replace(
        service_definition("api"),
        provides={"sql_endpoint": {"query_engine": "*", "uri": "api://"}},
        client_of=["sql_endpoint"],
    )

    def bound(engine: str, *installed: str):
        (tmp_path / "phlo.yaml").write_text(
            f"name: shop\ncapabilities: {{defaults: {{query_engine: {engine}}}}}\n"
        )
        every = {"charts": charts, "fast": fast, "api": api}
        return bind_engine_roles({name: every[name] for name in ("charts", *installed)})

    return bound


def test_a_tool_asks_the_provider_for_the_projects_engine(services) -> None:
    charts = services("fast", "fast", "api")["charts"]
    assert charts.depends_on == ["postgres", "fast"]
    assert charts.requires == ["object_store"]
    assert charts.compose == {"environment": {"DRIVER": "f==1"}, "ports": [8088]}
    assert charts.hooks["post_start"][0]["environment"] == {"URI": "fast://"}
    # The engine takes no token, so nothing is handed to it.
    assert set(charts.client_settings) == {"sign_in"}


def test_the_provider_for_every_other_engine_answers_for_the_rest(services) -> None:
    charts = services("small", "fast", "api")["charts"]
    assert charts.depends_on == ["postgres", "api"]
    assert charts.compose["environment"] == {"DRIVER": ""}
    assert charts.hooks["post_start"][0]["environment"] == {"URI": "api://"}
    assert "sql_endpoint" in charts.client_settings


def test_a_role_that_nothing_answers_for_is_named_when_the_stack_is_made(services) -> None:
    unbound = services("small", "fast")
    assert unbound["charts"].requires == ["sql_endpoint", "object_store"]
    with pytest.raises(ServiceRoleError, match="uv add phlo-api"):
        RoleBinder(list(unbound.values()), list(unbound.values())).provider(
            "sql_endpoint", "charts"
        )
