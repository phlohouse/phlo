"""Tests for publishing the stack's web UIs through the sign-in gateway."""

from __future__ import annotations

import dataclasses

import pytest
import yaml

from phlo.plugins.compose.gateway import (
    INGRESS_MIDDLEWARES,
    ROUTES_CONFIG,
    apply_sign_in_gateway,
    callback_urls,
)
from tests.support import _service


def _ui(name: str, *ports: int):
    return dataclasses.replace(_service(name), sign_in=list(ports))


def _stack() -> dict:
    return {
        "services": {
            "oauth2-proxy": {"image": "oauth2-proxy"},
            "dex": {"image": "dex", "environment": {"PHLO_SIGN_IN_REDIRECT_URIS": ""}},
            "gateway": {"image": "traefik", "command": ["--ping=true"]},
            "phlo-api": {
                "ports": ["${PHLO_API_PORT:-4000}:4000"],
                "depends_on": {"postgres": {"condition": "service_healthy"}},
            },
            "observatory": {"ports": ["${OBSERVATORY_PORT:-3001}:3000"]},
            "dagster-code": {"env_file": ["overrides/.env"], "depends_on": ["postgres"]},
            "minio": {"ports": ["${MINIO_PORT:-10001}:9000", "${MINIO_CONSOLE_PORT:-10002}:9001"]},
            "postgres": {"ports": ["${POSTGRES_PORT:-10000}:5432"]},
        }
    }


SERVICES = [
    _ui("phlo-api", 4000),
    _ui("observatory", 3000),
    _ui("minio", 9001),
    _service("postgres"),
]


def test_gateway_takes_over_every_declared_ui_port() -> None:
    """Verify declared UI ports move to the gateway, loopback-only, and nothing else does."""
    compose = _stack()
    apply_sign_in_gateway(compose, SERVICES)
    services = compose["services"]

    assert "ports" not in services["phlo-api"]
    assert "ports" not in services["observatory"]
    # The S3 API and the database are for programs, not browsers.
    assert services["minio"]["ports"] == ["${MINIO_PORT:-10001}:9000"]
    assert services["postgres"]["ports"] == ["${POSTGRES_PORT:-10000}:5432"]
    gateway = services["gateway"]
    assert gateway["ports"] == [
        "127.0.0.1:${PHLO_API_PORT:-4000}:4000",
        "127.0.0.1:${OBSERVATORY_PORT:-3001}:3001",
        "127.0.0.1:${MINIO_CONSOLE_PORT:-10002}:10002",
    ]
    assert "--entrypoints.observatory-3000.address=:3001" in gateway["command"]
    assert gateway["labels"]["phlo.gateway-routes"]
    assert gateway["configs"][0]["source"] == ROUTES_CONFIG


def test_every_gateway_route_requires_sign_in() -> None:
    """Verify no route reaches a service without passing oauth2-proxy first."""
    compose = _stack()
    apply_sign_in_gateway(compose, SERVICES)
    routes = yaml.safe_load(compose["configs"][ROUTES_CONFIG]["content"])["http"]

    for name, router in routes["routers"].items():
        if name == "sign-in":
            assert router["service"] == "oauth2-proxy"
            assert router["rule"] == "PathPrefix(`/oauth2/`)"
            continue
        assert router["middlewares"][-1] == "sign-in"
        assert router["entryPoints"] == [name.removesuffix("-browser")]
    browser = routes["routers"]["observatory-3000-browser"]
    assert browser["middlewares"] == ["sign-in-redirect", "sign-in"]
    assert "HeaderRegexp(`Accept`, `text/html`)" in browser["rule"]
    assert routes["routers"]["observatory-3000"]["middlewares"] == ["sign-in"]
    forward = routes["middlewares"]["sign-in"]["forwardAuth"]
    assert forward["address"] == "http://oauth2-proxy:4180/oauth2/auth"
    assert forward["trustForwardHeader"] is False
    redirect = routes["middlewares"]["sign-in-redirect"]["errors"]
    assert redirect["status"] == ["401"]
    assert redirect["query"].startswith("/oauth2/sign_in?rd=")


def test_local_identity_provider_accepts_each_published_callback() -> None:
    """Verify Dex accepts the callback of every published port and the API and Dagster wait for it."""
    compose = _stack()
    apply_sign_in_gateway(compose, SERVICES)
    services = compose["services"]

    redirects = services["dex"]["environment"]["PHLO_SIGN_IN_REDIRECT_URIS"].split(",")
    assert "http://localhost:${OBSERVATORY_PORT:-3001}/oauth2/callback" in redirects
    assert "http://127.0.0.1:${PHLO_API_PORT:-4000}/oauth2/callback" in redirects
    assert len(redirects) == 6
    assert services["phlo-api"]["depends_on"] == {
        "postgres": {"condition": "service_healthy"},
        "dex": {"condition": "service_healthy"},
    }
    # Dagster reads the same sign-in settings and loads the same keys at start.
    assert services["dagster-code"]["depends_on"] == {
        "postgres": {"condition": "service_started"},
        "dex": {"condition": "service_healthy"},
    }
    assert "depends_on" not in services["observatory"]


def test_gateway_keeps_an_explicit_bind_address_and_can_publish_on_all_interfaces() -> None:
    """Verify an operator's bind address is kept and hardening can open the gateway up."""
    compose = _stack()
    compose["services"]["observatory"]["ports"] = ["0.0.0.0:${OBSERVATORY_PORT:-3001}:3000"]
    apply_sign_in_gateway(compose, SERVICES)
    assert "0.0.0.0:${OBSERVATORY_PORT:-3001}:3001" in compose["services"]["gateway"]["ports"]

    compose = _stack()
    apply_sign_in_gateway(compose, SERVICES, publish_all_interfaces=True)
    assert "${OBSERVATORY_PORT:-3001}:3001" in compose["services"]["gateway"]["ports"]


def test_gateway_listen_ports_never_collide() -> None:
    """Verify two services with the same default host port get separate entrypoints."""
    compose = _stack()
    compose["services"]["grafana"] = {"ports": ["${GRAFANA_PORT:-3001}:3000"]}
    apply_sign_in_gateway(compose, [*SERVICES, _ui("grafana", 3000)])
    command = compose["services"]["gateway"]["command"]
    assert "--entrypoints.observatory-3000.address=:3001" in command
    assert "--entrypoints.grafana-3000.address=:3002" in command
    assert "127.0.0.1:${GRAFANA_PORT:-3001}:3002" in compose["services"]["gateway"]["ports"]


def test_gateway_refuses_two_uis_on_the_same_host_port() -> None:
    """Verify UIs that can never get different host ports are refused, not half-published."""
    compose = _stack()
    compose["services"]["grafana"] = {"ports": ["${OBSERVATORY_PORT:-3001}:3000"]}
    with pytest.raises(ValueError, match="grafana and observatory both publish host port"):
        apply_sign_in_gateway(compose, [*SERVICES, _ui("grafana", 3000)])


def test_gateway_fails_closed_without_sign_in_or_anything_to_publish() -> None:
    """Verify the gateway is never generated without oauth2-proxy or with no UI."""
    compose = _stack()
    del compose["services"]["oauth2-proxy"]
    with pytest.raises(ValueError, match="requires the oauth2-proxy"):
        apply_sign_in_gateway(compose, SERVICES)

    compose = _stack()
    with pytest.raises(ValueError, match="no web UI"):
        apply_sign_in_gateway(compose, [_service("postgres")])


def test_stack_without_gateway_is_unchanged() -> None:
    """Verify nothing moves when the gateway is not in the stack."""
    compose = _stack()
    del compose["services"]["gateway"]
    before = yaml.safe_dump(compose)
    apply_sign_in_gateway(compose, SERVICES)
    assert yaml.safe_dump(compose) == before


def test_traefik_ingress_routes_get_the_sign_in_middlewares() -> None:
    """Verify every label-defined ingress router requires sign-in too."""
    compose = _stack()
    del compose["services"]["gateway"]
    compose["services"]["front-door"] = {"image": "traefik"}
    compose["services"]["grafana"] = {
        "labels": {
            "traefik.http.routers.grafana.rule": "Host(`grafana.phlo.localhost`)",
            "traefik.http.routers.grafana.middlewares": "compress@docker",
        }
    }
    compose["services"]["phlo-api"]["labels"] = {
        "traefik.http.routers.api.rule": "Host(`api.phlo.localhost`)",
        "traefik.http.routers.api.middlewares": ",".join(INGRESS_MIDDLEWARES),
    }
    ingress = dataclasses.replace(_service("front-door"), provides={"ingress": {}})
    apply_sign_in_gateway(compose, [*SERVICES, ingress])
    grafana = compose["services"]["grafana"]["labels"]["traefik.http.routers.grafana.middlewares"]
    assert grafana == ",".join([*INGRESS_MIDDLEWARES, "compress@docker"])
    api = compose["services"]["phlo-api"]["labels"]["traefik.http.routers.api.middlewares"]
    assert api == ",".join(INGRESS_MIDDLEWARES)


def test_callback_urls_cover_both_loopback_names() -> None:
    """Verify a browser may use either localhost or 127.0.0.1."""
    urls = callback_urls([{"host": "${OBSERVATORY_PORT:-3001}"}])
    assert urls == [
        "http://localhost:${OBSERVATORY_PORT:-3001}/oauth2/callback",
        "http://127.0.0.1:${OBSERVATORY_PORT:-3001}/oauth2/callback",
    ]
