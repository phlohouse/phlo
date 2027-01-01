"""Behavioral tests for multi-lakehouse port allocation, proxy-only routing, and preflight.

Covers ``PortsConfig`` validation, ``apply_port_defaults`` (offset, auto-ports,
persistence across rebuilds on a running lake, stopped-lake port registry under
``XDG_STATE_HOME/phlo/ports``, project-scoped ingress domain, observer endpoint,
and API CORS propagation), ``ComposeGenerator(..., proxy_only=True)`` keeping
data/API services reachable from host commands, intra-project duplicate port
preflight, containerized ``ports.shared_names``, and Traefik label coverage.
"""

from __future__ import annotations

from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from threading import Thread
from types import SimpleNamespace

import click
import httpx
import pytest
from click.testing import CliRunner
from pydantic import ValidationError

from phlo.cli.commands.services import preflight
from phlo.cli.commands.services.init import _apply_init_port_defaults, init_cmd
from phlo.cli.commands.services.ports import PortMapping, _detect_conflicts, behind_proxy
from phlo.cli.commands.services.start import StartPreflightPlan, _preflight_requested_host_ports
from phlo.config.project_file import read_project_document
from phlo.config_schema import ProjectConfig
from phlo.hostjobs import names
from phlo.plugins.compose.gateway import INGRESS_ROLE
from phlo.plugins.compose.generator import ComposeGenerator
from phlo.plugins.compose.ports import (
    apply_port_defaults,
    collect_effective_host_ports,
    ports_proxy_only,
    record_project_ports,
)
from phlo.plugins.discovery._service_definition import ServiceDefinition
from phlo.plugins.discovery.services import ServiceDiscovery
from phlo.plugins.discovery.web_page import WebPage
from phlo.yaml_reader import load_yaml
from phlo.yaml_writer import dump_yaml


@pytest.fixture(autouse=True)
def _isolated_port_registry(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "xdg-state"))


def _service(
    name: str,
    *,
    ports: list[str] | None = None,
    labels: dict[str, str] | None = None,
    web_page_port: int | None = None,
    browser_only: bool = False,
    internal: bool = False,
    profile: str | None = None,
    provides: dict[str, dict[str, str]] | None = None,
) -> ServiceDefinition:
    compose: dict[str, object] = {"image": f"example/{name}:latest"}
    if ports:
        compose["ports"] = ports
    if labels:
        compose["labels"] = labels
    web_page = (
        WebPage(title=name.title(), port=web_page_port, browser_only=browser_only)
        if web_page_port
        else None
    )
    return ServiceDefinition(
        name=name,
        description=name,
        compose=compose,
        web_page=web_page,
        internal=internal,
        profile=profile,
        provides=provides or {},
    )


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
    allocated: dict[str, str] = {}
    result = apply_port_defaults(
        services,
        {},
        auto_ports=True,
        is_port_available=lambda port: port not in taken,
        allocated_ports_out=allocated,
    )
    assert result["OBSERVATORY_PORT"] == "3003"
    assert result["POSTGREST_PORT"] == "3004"
    assert allocated == {"OBSERVATORY_PORT": "3003", "POSTGREST_PORT": "3004"}


def test_auto_ports_persists_choices_so_rebuild_on_running_lake_keeps_ports(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    project_root = tmp_path / "lake-running"
    project_root.mkdir()
    config_file = project_root / "phlo.yaml"
    config_file.write_text("name: lake-running\nports:\n  auto: true\n", encoding="utf-8")

    initial_services = [
        _service("observatory", ports=["${OBSERVATORY_PORT:-3001}:3000"]),
        _service("phlo-api", ports=["${PHLO_API_PORT:-4000}:4000"]),
    ]
    monkeypatch.setattr(
        "phlo.plugins.compose.ports.is_host_port_available",
        lambda _port: True,
    )
    first = _apply_init_port_defaults(
        initial_services,
        {},
        read_project_document(project_root),
        config_file=config_file,
        profiles=(),
        project_name="lake-running",
        port_offset=None,
        auto_ports=True,
        shared_names=False,
    )
    assert first["OBSERVATORY_PORT"] == "3001"
    assert first["PHLO_API_PORT"] == "4000"

    saved_doc = read_project_document(project_root)
    assert saved_doc["env"]["OBSERVATORY_PORT"] == 3001
    assert saved_doc["env"]["PHLO_API_PORT"] == 4000

    # Simulate a lake now running (3001 and 4000 bound on the host) and a new service added.
    in_use = {3001, 4000}
    monkeypatch.setattr(
        "phlo.plugins.compose.ports.is_host_port_available",
        lambda port: port not in in_use,
    )
    rebuilt_services = [
        *initial_services,
        _service("grafana", ports=["${GRAFANA_PORT:-3003}:3000"]),
    ]
    rebuilt = _apply_init_port_defaults(
        rebuilt_services,
        {k: str(v) for k, v in saved_doc["env"].items()},
        saved_doc,
        config_file=config_file,
        profiles=(),
        project_name="lake-running",
        port_offset=None,
        auto_ports=True,
        shared_names=False,
    )
    assert rebuilt["OBSERVATORY_PORT"] == "3001"
    assert rebuilt["PHLO_API_PORT"] == "4000"
    assert rebuilt["GRAFANA_PORT"] == "3003"


def test_auto_ports_avoids_ports_claimed_by_stopped_lake(tmp_path: Path) -> None:
    lake_a = tmp_path / "lake-a"
    lake_b = tmp_path / "lake-b"
    lake_a.mkdir()
    lake_b.mkdir()

    services = [
        _service("observatory", ports=["${OBSERVATORY_PORT:-3001}:3000"]),
        _service("phlo-api", ports=["${PHLO_API_PORT:-4000}:4000"]),
    ]
    # Lake A was initialized earlier and is currently stopped (all host sockets appear free).
    record_project_ports(lake_a, collect_effective_host_ports(services, {}))

    allocated_b: dict[str, str] = {}
    result_b = apply_port_defaults(
        services,
        {},
        project_root=lake_b,
        auto_ports=True,
        is_port_available=lambda _port: True,
        allocated_ports_out=allocated_b,
    )
    assert result_b["OBSERVATORY_PORT"] == "3002"
    assert result_b["PHLO_API_PORT"] == "4001"
    assert allocated_b == {"OBSERVATORY_PORT": "3002", "PHLO_API_PORT": "4001"}


def test_apply_port_defaults_scopes_ingress_domain_and_extends_cors() -> None:
    services = [
        _service(
            "ingress-proxy",
            ports=["${TRAEFIK_HTTP_PORT:-80}:80"],
            provides={INGRESS_ROLE: {}},
        ),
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


def test_auto_ports_does_not_save_unused_profile_services(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    project_root = tmp_path / "lake-minimal"
    project_root.mkdir()
    config_file = project_root / "phlo.yaml"
    config_file.write_text(
        "name: lake-minimal\nports:\n  auto: true\nservices:\n  enabled:\n    - pgweb\n",
        encoding="utf-8",
    )
    services = [
        _service("postgres", ports=["${POSTGRES_PORT:-10000}:5432"]),
        _service("pgweb", ports=["${PGWEB_PORT:-8081}:8081"], profile="tools"),
        _service("grafana", ports=["${GRAFANA_PORT:-3003}:3000"], profile="observability"),
        _service("hasura", ports=["${HASURA_PORT:-8082}:8080"], profile="api"),
        _service("loki", ports=["${LOKI_PORT:-3100}:3100"], profile="observability"),
    ]
    monkeypatch.setattr("phlo.plugins.compose.ports.is_host_port_available", lambda _port: True)
    _apply_init_port_defaults(
        services,
        {},
        read_project_document(project_root),
        config_file=config_file,
        profiles=(),
        project_name="lake-minimal",
        port_offset=None,
        auto_ports=True,
        shared_names=False,
    )
    saved_env = read_project_document(project_root).get("env") or {}
    assert set(saved_env) == {"POSTGRES_PORT", "PGWEB_PORT"}
    assert "GRAFANA_PORT" not in saved_env
    assert "HASURA_PORT" not in saved_env
    assert "LOKI_PORT" not in saved_env


def test_compose_generator_proxy_only_strips_web_pages_and_keeps_data_ports(
    tmp_path: Path,
) -> None:
    services = [
        _service(
            "ingress-proxy",
            ports=["${TRAEFIK_HTTP_PORT:-80}:80"],
            provides={INGRESS_ROLE: {}},
            labels={
                "traefik.enable": "true",
                "traefik.http.routers.traefik.rule": "Host(`traefik.phlo.localhost`)",
                "traefik.http.routers.traefik.service": "api@internal",
            },
        ),
        _service(
            "dashboard",
            ports=["${GRAFANA_PORT:-3003}:3000"],
            web_page_port=3000,
            browser_only=True,
            labels={
                "traefik.enable": "true",
                "traefik.http.routers.grafana.rule": "Host(`grafana.phlo.localhost`)",
                "traefik.http.services.grafana.loadbalancer.server.port": "3000",
            },
        ),
        _service(
            "orchestrator",
            ports=["${DAGSTER_PORT:-10006}:3000"],
            web_page_port=3000,
            browser_only=False,
            labels={
                "traefik.enable": "true",
                "traefik.http.routers.dagster.rule": "Host(`dagster.phlo.localhost`)",
                "traefik.http.services.dagster.loadbalancer.server.port": "3000",
            },
        ),
        _service(
            "query-engine",
            ports=["${TRINO_PORT:-10005}:8080"],
            web_page_port=8080,
            internal=True,
            labels={
                "traefik.enable": "true",
                "traefik.http.routers.trino.rule": "Host(`trino.phlo.localhost`)",
                "traefik.http.services.trino.loadbalancer.server.port": "8080",
            },
        ),
        _service(
            "mixed-ui-and-data",
            ports=[
                "${CLICKSTACK_PORT:-18080}:8080",
                "${CLICKSTACK_HTTP_PORT:-18123}:8123",
            ],
            web_page_port=8080,
            browser_only=True,
            labels={
                "traefik.enable": "true",
                "traefik.http.routers.clickstack.rule": "Host(`clickstack.phlo.localhost`)",
                "traefik.http.services.clickstack.loadbalancer.server.port": "8080",
            },
        ),
        _service("postgres", ports=["${POSTGRES_PORT:-10000}:5432"], internal=True),
    ]
    discovery = ServiceDiscovery()
    generator = ComposeGenerator(discovery)

    rendered = load_yaml(generator.generate_compose(services, tmp_path / ".phlo", proxy_only=True))
    assert rendered["services"]["ingress-proxy"]["ports"] == [
        "127.0.0.1:${TRAEFIK_HTTP_PORT:-80}:80"
    ]
    assert "ports" not in rendered["services"]["dashboard"]
    # Orchestrators and other host-called web tools keep direct host ports.
    assert rendered["services"]["orchestrator"]["ports"] == [
        "127.0.0.1:${DAGSTER_PORT:-10006}:3000"
    ]
    # Internal data/query services keep direct host ports for host commands (dbt, phlo connect).
    assert rendered["services"]["query-engine"]["ports"] == ["127.0.0.1:${TRINO_PORT:-10005}:8080"]
    # Services with both a browser-only web page and data endpoints only strip the web page port.
    assert rendered["services"]["mixed-ui-and-data"]["ports"] == [
        "127.0.0.1:${CLICKSTACK_HTTP_PORT:-18123}:8123"
    ]
    assert rendered["services"]["postgres"]["ports"] == ["127.0.0.1:${POSTGRES_PORT:-10000}:5432"]


@pytest.mark.parametrize(
    ("services", "strips"),
    [
        ({}, False),
        ({"enabled": ["ingress-proxy"]}, True),
        ({"ingress-proxy": {"enabled": True}}, True),
        ({"enabled": ["ingress-proxy"], "disabled": ["ingress-proxy"]}, False),
    ],
)
def test_proxy_only_waits_for_an_ingress_that_runs(services: dict, strips: bool) -> None:
    """A stack's file holds every optional service, so the ingress being in it says nothing."""
    ingress = _service(
        "ingress-proxy", ports=["80:80"], profile="proxy", provides={INGRESS_ROLE: {}}
    )
    config = {"ports": {"proxy_only": True}, "services": services}
    assert ports_proxy_only(config, [ingress]) is strips
    assert ports_proxy_only({"services": services}, [ingress]) is False


def test_proxy_only_with_discovered_services_keeps_host_tool_ports(tmp_path: Path) -> None:
    discovery = ServiceDiscovery()
    discovered = discovery.discover(refresh=True)
    needed = [
        "traefik",
        "trino",
        "nessie",
        "minio",
        "clickhouse",
        "dagster",
        "airflow",
        "superset",
        "openmetadata",
        "observatory",
        "grafana",
        "pgweb",
    ]
    if not all(name in discovered for name in needed):
        pytest.skip("required services not installed")  # reason: optional workspace packages

    generator = ComposeGenerator(discovery)
    selected = [discovered[name] for name in needed]
    rendered = load_yaml(generator.generate_compose(selected, tmp_path / ".phlo", proxy_only=True))

    # Browser-only UIs are routed only through the ingress proxy.
    assert "ports" not in rendered["services"]["observatory"]
    assert "ports" not in rendered["services"]["grafana"]
    assert "ports" not in rendered["services"]["pgweb"]
    # Host-called orchestrators, BI/metadata APIs, and data services keep direct host ports.
    for service_name in (
        "dagster",
        "airflow",
        "superset",
        "openmetadata",
        "trino",
        "nessie",
        "minio",
        "clickhouse",
    ):
        assert rendered["services"][service_name]["ports"], f"{service_name} lost its host port"


def test_preflight_rejects_duplicate_host_ports_within_same_project(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    phlo_dir = tmp_path / ".phlo"
    phlo_dir.mkdir()
    compose_file = phlo_dir / "docker-compose.yml"
    compose_file.write_text(
        dump_yaml(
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


def test_preflight_allows_duplicate_ephemeral_host_port_zero(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    phlo_dir = tmp_path / ".phlo"
    phlo_dir.mkdir()
    compose_file = phlo_dir / "docker-compose.yml"
    compose_file.write_text(
        dump_yaml(
            {
                "services": {
                    "gateway": {
                        "ports": [
                            "127.0.0.1:${MINIO_CONSOLE_PORT:-10002}:10002",
                            "127.0.0.1:${DAGSTER_PORT:-10006}:10006",
                        ]
                    }
                }
            }
        ),
        encoding="utf-8",
    )
    (tmp_path / "phlo.yaml").write_text(
        "name: ephemeral-test\nenv:\n  MINIO_CONSOLE_PORT: 0\n  DAGSTER_PORT: 0\n",
        encoding="utf-8",
    )
    fake_backend = SimpleNamespace(list_project_containers=lambda _project: [])
    monkeypatch.setattr(
        "phlo.cli.commands.services.start.select_project_container_backend",
        lambda cli_backend=None: fake_backend,
    )
    monkeypatch.setattr(
        "phlo.cli.commands.services.start._is_host_port_available",
        lambda port: (_ for _ in ()).throw(AssertionError(f"should not probe port {port}")),
    )
    plan = StartPreflightPlan(
        project_root=tmp_path,
        phlo_dir=phlo_dir,
        compose_file=compose_file,
        project_name="ephemeral-test",
        service_names=["gateway"],
        backend_name=None,
    )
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


def _rendered_by_ingress() -> dict:
    """Observatory and the ingress as ``docker compose config`` gives them."""
    definitions = ServiceDiscovery().discover()
    labels = definitions["observatory"].compose["labels"]
    bound = {"host_ip": "127.0.0.1", "published": "8081", "target": 80}
    return {
        "phlo-api": {"ports": [{"host_ip": "127.0.0.1", "published": "4000", "target": 4000}]},
        "observatory": {"labels": labels},
        "traefik": {"ports": [bound]},
    }


def test_start_finds_observatory_at_the_ingress_when_it_has_no_port() -> None:
    services = _rendered_by_ingress()
    urls, exposed = preflight.published_observatory_urls(services)
    assert urls == ["http://127.0.0.1:4000", "http://observatory.phlo.localhost:8081"]
    assert exposed == []
    services["traefik"]["ports"][0]["host_ip"] = "0.0.0.0"
    assert preflight.published_observatory_urls(services)[1] == ["observatory"]
    del services["traefik"]
    with pytest.raises(click.ClickException, match="must be published"):
        preflight.published_observatory_urls(services)


def test_start_asks_for_a_name_at_this_computer_only() -> None:
    """The request can hold a token, and some systems do not know names in .localhost."""

    class Answer(BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            self.send_response(200)
            self.end_headers()
            self.wfile.write(self.headers["Host"].encode())

        def log_message(self, *_: object) -> None:
            """Keep the test's output clean."""

    with HTTPServer(("127.0.0.1", 0), Answer) as server:
        Thread(target=server.handle_request, daemon=True).start()
        host = f"observatory.unknown.example:{server.server_port}"
        with httpx.Client(transport=preflight._ThisComputer(), trust_env=False) as client:
            assert client.get(f"http://{host}/").text == host


def test_ports_gives_a_page_without_a_port_the_port_and_name_of_the_ingress(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(tmp_path)
    (tmp_path / ".phlo").mkdir()
    (tmp_path / ".phlo" / "docker-compose.yml").write_text(
        dump_yaml({"services": _rendered_by_ingress()})
    )
    given = [
        PortMapping("observatory", 3001, 3000, "env", "Running", "OBSERVATORY_PORT"),
        PortMapping("traefik", 8081, 80, "runtime", "Running"),
    ]
    page, ingress = behind_proxy(given, ServiceDiscovery().discover())
    assert (page.host_port, page.source, page.env_var) == (8081, "proxy", None)
    assert page.url == "http://observatory.phlo.localhost:8081"
    assert ingress is given[1]
    assert _detect_conflicts([page, ingress]) == []


def test_auto_ports_cover_what_an_enabled_service_needs() -> None:
    web = _service("web", ports=["${WEB_PORT:-3001}:3000"], profile="api")
    web.depends_on = ["api"]
    api = _service("api", ports=["${API_PORT:-4000}:4000"], profile="api")
    api.depends_on = ["database", "elsewhere"]
    unused = _service("unused", ports=["${UNUSED_PORT:-5000}:5000"], profile="api")
    services = [web, api, _service("database", profile="data"), unused]
    allocated: dict[str, str] = {}
    apply_port_defaults(
        services,
        {},
        auto_ports=True,
        enabled_services={"web"},
        is_port_available=lambda port: port != 4000,
        allocated_ports_out=allocated,
    )
    assert allocated == {"WEB_PORT": "3001", "API_PORT": "4001"}
    assert collect_effective_host_ports(services, {}, enabled_services={"web"}) == {3001, 4000}


def test_host_names_allowed_by_the_api_are_the_ones_that_are_served() -> None:
    services = [
        _service("phlo-api", ports=["${PHLO_API_PORT:-4000}:4000"]),
        _service("ingress-proxy", ports=["80:80"], provides={INGRESS_ROLE: {}}),
    ]
    result = apply_port_defaults(
        services, {}, project_name="my_lake", port_offset=1, shared_names=True
    )
    assert result["TRAEFIK_DOMAIN"] == "my-lake.phlo.localhost"
    assert "http://observatory.my-lake.phlo.localhost" in result["PHLO_API_CORS_ORIGINS"]
    assert "my_lake" not in result["PHLO_API_CORS_ORIGINS"]


@pytest.mark.parametrize(
    "option", [["--port-offset", "5"], ["--auto-ports"], ["--proxy-only"], ["--shared-names"]]
)
def test_a_project_without_containers_refuses_the_port_options(
    option: list[str], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr("phlo.cli.commands.services.init.runs_without_containers", lambda _: True)
    result = CliRunner().invoke(init_cmd, option)
    assert result.exit_code == 2
    assert f"{option[0]} needs containers" in result.output


def test_openmetadata_listens_where_its_port_mapping_and_route_lead() -> None:
    service = ServiceDiscovery().discover()["openmetadata"]
    assert service.compose["environment"]["SERVER_PORT"] == "8585"
    assert service.compose["ports"] == ["${OPENMETADATA_PORT:-8585}:8585"]
