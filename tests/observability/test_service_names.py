"""Each service that runs Phlo reports itself by its own name."""

from __future__ import annotations

from typing import cast

import pytest
import yaml

from phlo.config.settings import Settings
from phlo.plugins.compose.generator import ComposeGenerator
from phlo.plugins.discovery import ServiceDefinition, ServiceDiscovery


class _Discovery:
    def resolve_dependencies(self, services):
        return services


def _service(name: str, *, phlo_dev: bool, environment: object = None) -> ServiceDefinition:
    compose: dict[str, object] = {"image": "example:1", "entrypoint": ["/entrypoint.sh"]}
    if environment is not None:
        compose["environment"] = environment
    return ServiceDefinition(
        name=name,
        description=name,
        category="core",
        default=True,
        phlo_dev=phlo_dev,
        compose=compose,
        secret_env={"variables": {"POSTGRES_PASSWORD": "${POSTGRES_PASSWORD:?x}"}}
        if phlo_dev
        else {},
    )


def test_services_that_run_phlo_are_named_after_themselves(tmp_path) -> None:
    (tmp_path / ".gitignore").write_text("# Phlo shared layout v1\n")
    services = [
        _service("dagster-daemon", phlo_dev=True),
        _service("phlo-api", phlo_dev=True, environment=["A=1"]),
        _service("custom", phlo_dev=True, environment={"PHLO_SERVICE_NAME": "mine"}),
        _service("postgres", phlo_dev=False),
    ]
    generator = ComposeGenerator(cast(ServiceDiscovery, _Discovery()))

    rendered = yaml.safe_load(generator.generate_compose(services, tmp_path))["services"]

    assert rendered["dagster-daemon"]["environment"]["PHLO_SERVICE_NAME"] == "dagster-daemon"
    assert "PHLO_SERVICE_NAME=phlo-api" in rendered["phlo-api"]["environment"]
    assert rendered["custom"]["environment"]["PHLO_SERVICE_NAME"] == "mine"
    assert "PHLO_SERVICE_NAME" not in (rendered["postgres"].get("environment") or {})


@pytest.mark.parametrize(
    ("environment", "expected"),
    [
        ({}, "phlo"),
        ({"PHLO_LOG_SERVICE_NAME": "legacy"}, "legacy"),
        ({"OTEL_SERVICE_NAME": "otel", "PHLO_LOG_SERVICE_NAME": "legacy"}, "otel"),
        ({"PHLO_SERVICE_NAME": "dagster", "OTEL_SERVICE_NAME": "otel"}, "dagster"),
    ],
)
def test_service_name_setting_precedence(
    monkeypatch: pytest.MonkeyPatch, tmp_path, environment: dict[str, str], expected: str
) -> None:
    for name in ("PHLO_SERVICE_NAME", "OTEL_SERVICE_NAME", "PHLO_LOG_SERVICE_NAME"):
        monkeypatch.delenv(name, raising=False)
    for name, value in environment.items():
        monkeypatch.setenv(name, value)

    assert Settings(_project_root=tmp_path).phlo_log_service_name == expected


def test_telemetry_reports_the_configured_service_name(monkeypatch: pytest.MonkeyPatch) -> None:
    from phlo import telemetry

    class _Settings:
        phlo_log_service_name = "dagster-code"

    import importlib

    settings_module = importlib.import_module("phlo.config.settings")
    monkeypatch.setattr(settings_module, "get_settings", lambda: _Settings())

    assert telemetry._service_name() == "dagster-code"
