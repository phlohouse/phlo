"""Behavioral tests for multi-lakehouse port allocation, proxy-only routing, and preflight.

Covers ``PortsConfig`` validation, ``apply_port_defaults`` (offset, auto-ports,
project-scoped Traefik domain, observer endpoint, and API CORS propagation),
``ComposeGenerator(..., proxy_only=True)``, intra-project duplicate port
preflight, containerized ``ports.shared_names``, and Traefik label coverage.
"""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import click
import pytest
import yaml
from pydantic import ValidationError

from phlo.cli.commands.services.start import StartPreflightPlan, _preflight_requested_host_ports
from phlo.config_schema import ProjectConfig
from phlo.hostjobs import names
from phlo.plugins.compose.generator import ComposeGenerator
from phlo.plugins.compose.ports import apply_port_defaults
from phlo.plugins.discovery._service_definition import ServiceDefinition
from phlo.plugins.discovery.services import ServiceDiscovery


def _service(
    name: str,
    *,
    ports: list[str] | None = None,
    labels: dict[str, str] | None = None,
) -> ServiceDefinition:
    compose: dict[str, object] = {"image": f"example/{name}:latest"}
    if ports:
        compose["ports"] = ports
    if labels:
        compose["labels"] = labels
    return ServiceDefinition(name=name, description=name, compose=compose)


def test_ports_config_schema_defaults_and_validation() -> None:
    default_cfg = ProjectConfig.model_validate({"name": "lake-a"})
    assert default_cfg.ports.offset == 0
    assert default_cfg.ports.auto is False
    assert default_cfg.ports.proxy_only is False
    assert default_cfg.ports.shared_names is False

    custom_cfg = ProjectConfig.model_validate(
        {
            "name": "lake-b",
            "ports": {"offset": 200, "auto": True, "proxy_only": True, "shared_names": True},
        }
    )
    assert (
        custom_cfg.ports.offset,
        custom_cfg.ports.auto,
        custom_cfg.ports.proxy_only,
        custom_cfg.ports.shared_names,
    ) == (200, True, True, True)

    with pytest.raises(ValidationError):
        ProjectConfig.model_validate({"name": "bad", "ports": {"offset": -1}})
    with pytest.raises(ValidationError):
        ProjectConfig.model_validate({"name": "bad", "ports": {"unknown": True}})


def test_apply_port_defaults_shifts_ports_and_preserves_explicit_overrides() -> None:
    services = [
        _service("postgres", ports=["${POSTGRES_PORT:-10000}:5432"]),
        _service("observatory", ports=["${OBSERVATORY_PORT:-3001}:3000"]),
        _service("phlo-api", ports=["${PHLO_API_PORT:-4000}:4000"]),
        _service("phlo-observer", ports=["${PHLO_OBSERVER_PORT:-10010}:8080"]),
    ]
    result = apply_port_defaults(
        services,
        {"POSTGRES_PORT": "15432"},
        port_offset=100,
        project_name="Analytics Lake",
        observer_enabled=True,
    )
    assert result["POSTGRES_PORT"] == "15432"
    assert result["OBSERVATORY_PORT"] == "3101"
    assert result["PHLO_API_PORT"] == "4100"
    assert result["PHLO_OBSERVER_PORT"] == "10110"
    assert result["OBSERVE_HTTP_ENDPOINT"] == "http://localhost:10110/v1/events"
    cors = result["PHLO_API_CORS_ORIGINS"].split(",")
    assert "http://localhost:3101" in cors
    assert "http://127.0.0.1:3101" in cors
    assert "http://localhost:4100" in cors


def test_apply_port_defaults_auto_ports_skips_taken_ports_and_avoids_collisions() -> None:
    services = [
        _service("observatory", ports=["${OBSERVATORY_PORT:-3001}:3000"]),
        _service("postgrest", ports=["${POSTGREST_PORT:-3002}:3000"]),
    ]
    taken = {3001, 3002}
    result = apply_port_defaults(
        services,
        {},
        auto_ports=True,
        is_port_available=lambda port: port not in taken,
    )
    assert result["OBSERVATORY_PORT"] == "3003"
    assert result["POSTGREST_PORT"] == "3004"


def test_apply_port_defaults_scopes_traefik_domain_and_extends_cors() -> None:
    services = [
        _service("traefik", ports=["${TRAEFIK_HTTP_PORT:-80}:80"]),
        _service("phlo-api", ports=["${PHLO_API_PORT:-4000}:4000"]),
        _service("observatory", ports=["${OBSERVATORY_PORT:-3001}:3000"]),
    ]
    result = apply_port_defaults(
        services,
        {},
        port_offset=100,
        project_name="Warehouse Two",
        shared_names=True,
    )
    assert result["TRAEFIK_HTTP_PORT"] == "180"
    assert result["TRAEFIK_DOMAIN"] == "warehouse-two.phlo.localhost"
    cors = result["PHLO_API_CORS_ORIGINS"].split(",")
    assert "http://observatory.warehouse-two.phlo.localhost:180" in cors
    assert "http://api.warehouse-two.phlo.localhost:180" in cors
    assert "http://observatory.warehouse-two.phlo.localhost" in cors
    assert "http://observatory.warehouse-two.phlo.localhost:8880" in cors


def test_apply_port_defaults_rejects_port_overflow() -> None:
    services = [_service("clickstack", ports=["${CLICKSTACK_NATIVE_PORT:-19002}:9000"])]
    with pytest.raises(ValueError, match="exceeds 65535"):
        apply_port_defaults(services, {}, port_offset=50000)


def test_compose_generator_proxy_only_strips_traefik_routed_http_ports(tmp_path: Path) -> None:
    services = [
        _service(
            "traefik",
            ports=["${TRAEFIK_HTTP_PORT:-80}:80"],
            labels={
                "traefik.enable": "true",
                "traefik.http.routers.traefik.rule": "Host(`traefik.phlo.localhost`)",
                "traefik.http.routers.traefik.service": "api@internal",
            },
        ),
        _service(
            "grafana",
            ports=["${GRAFANA_PORT:-3003}:3000"],
            labels={
                "traefik.enable": "true",
                "traefik.http.routers.grafana.rule": "Host(`grafana.phlo.localhost`)",
                "traefik.http.services.grafana.loadbalancer.server.port": "3000",
            },
        ),
        _service(
            "clickhouse",
            ports=[
                "${CLICKHOUSE_HTTP_PORT:-8123}:8123",
                "${CLICKHOUSE_NATIVE_PORT:-19000}:9000",
            ],
            labels={
                "traefik.enable": "true",
                "traefik.http.routers.clickhouse.rule": "Host(`clickhouse.phlo.localhost`)",
                "traefik.http.services.clickhouse.loadbalancer.server.port": "8123",
            },
        ),
        _service("postgres", ports=["${POSTGRES_PORT:-10000}:5432"]),
    ]
    discovery = ServiceDiscovery()
    generator = ComposeGenerator(discovery)

    rendered = yaml.safe_load(
        generator.generate_compose(services, tmp_path / ".phlo", proxy_only=True)
    )
    assert rendered["services"]["traefik"]["ports"] == ["127.0.0.1:${TRAEFIK_HTTP_PORT:-80}:80"]
    assert "ports" not in rendered["services"]["grafana"]
    assert rendered["services"]["clickhouse"]["ports"] == [
        "127.0.0.1:${CLICKHOUSE_NATIVE_PORT:-19000}:9000"
    ]
    assert rendered["services"]["postgres"]["ports"] == ["127.0.0.1:${POSTGRES_PORT:-10000}:5432"]


def test_preflight_rejects_duplicate_host_ports_within_same_project(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    phlo_dir = tmp_path / ".phlo"
    phlo_dir.mkdir()
    compose_file = phlo_dir / "docker-compose.yml"
    compose_file.write_text(
        yaml.safe_dump(
            {
                "services": {
                    "observatory": {"ports": ["127.0.0.1:${OBSERVATORY_PORT:-3001}:3000"]},
                    "postgrest": {"ports": ["127.0.0.1:${POSTGREST_PORT:-3002}:3000"]},
                }
            }
        ),
        encoding="utf-8",
    )
    (tmp_path / "phlo.yaml").write_text(
        "name: dup-test\nenv:\n  OBSERVATORY_PORT: 14500\n  POSTGREST_PORT: 14500\n",
        encoding="utf-8",
    )
    fake_backend = SimpleNamespace(list_project_containers=lambda _project: [])
    monkeypatch.setattr(
        "phlo.cli.commands.services.start.select_project_container_backend",
        lambda cli_backend=None: fake_backend,
    )
    monkeypatch.setattr(
        "phlo.cli.commands.services.start._is_host_port_available",
        lambda _port: True,
    )
    plan = StartPreflightPlan(
        project_root=tmp_path,
        phlo_dir=phlo_dir,
        compose_file=compose_file,
        project_name="dup-test",
        service_names=("observatory", "postgrest"),
        backend_name=None,
    )
    with pytest.raises(
        click.ClickException, match="multiple services configured for the same host port"
    ):
        _preflight_requested_host_ports(plan=plan)


def test_containerized_project_opts_into_shared_names(tmp_path: Path) -> None:
    (tmp_path / "phlo.yaml").write_text(
        "name: lake-one\nports:\n  shared_names: true\n",
        encoding="utf-8",
    )
    assert names.are_on(tmp_path) is True

    (tmp_path / "phlo.yaml").write_text(
        "name: lake-one\nnames: false\nports:\n  shared_names: true\n",
        encoding="utf-8",
    )
    assert names.are_on(tmp_path) is False


def test_http_services_declare_traefik_labels_and_postgrest_proxy_uri() -> None:
    discovered = ServiceDiscovery().discover(refresh=True)
    expected = {
        "grafana": "3000",
        "prometheus": "9090",
        "loki": "3100",
        "pgweb": "8081",
        "hasura": "8080",
        "postgrest": "3000",
        "polaris": "8181",
        "rustfs": "9001",
        "seaweedfs": "8333",
        "clickstack": "8080",
        "openmetadata": "8585",
        "catalog": "8085",
        "phlo-observer": "8080",
    }
    for service_name, expected_port in expected.items():
        if service_name not in discovered:
            continue
        labels = discovered[service_name].compose.get("labels") or {}
        assert labels.get("traefik.enable") == "true", f"{service_name} missing traefik.enable"
        port_values = [
            str(value)
            for key, value in labels.items()
            if str(key).endswith(".loadbalancer.server.port")
        ]
        assert expected_port in port_values, f"{service_name} missing Traefik port {expected_port}"

    if "postgrest" in discovered:
        env = discovered["postgrest"].compose.get("environment") or {}
        assert (
            env.get("PGRST_OPENAPI_SERVER_PROXY_URI") == "http://localhost:${POSTGREST_PORT:-3002}"
        )
