"""Live test: Traefik routes service hostnames in a fresh lakehouse.

A project without sign-in gets an open ingress, like the web UIs it routes
to; a project created with ``--auth`` gets an ingress that sends every
route to sign-in first. Both run the real Traefik against real containers.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

import pytest
import requests
from phlo_testing.live import LiveProject, free_port, live_project, wait_until

if TYPE_CHECKING:
    from collections.abc import Iterator

pytestmark = [pytest.mark.integration, pytest.mark.live]


def _get(project: LiveProject, hostname: str, path: str = "/") -> requests.Response:
    return requests.get(
        project.url("traefik", path),
        headers={"Host": f"{hostname}.phlo.localhost"},
        allow_redirects=False,
        timeout=10,
    )


def _publish_on_a_free_port(config: dict[str, Any]) -> None:
    """Move the ingress off port 80, which shared machines often have taken."""
    config.setdefault("env", {})["TRAEFIK_HTTP_PORT"] = free_port()


@pytest.fixture
def open_project() -> Iterator[LiveProject]:
    with live_project("traefik", configure=_publish_on_a_free_port) as project:
        project.add("traefik")
        project.start("traefik", "minio")
        yield project


@pytest.fixture
def signed_in_project() -> Iterator[LiveProject]:
    with live_project(
        "traefik-auth", init_args=["--auth"], configure=_publish_on_a_free_port
    ) as project:
        project.add("traefik")
        project.start("traefik", "minio")
        yield project


def test_ingress_routes_a_service_by_hostname_without_sign_in(open_project: LiveProject) -> None:
    def routed() -> bool:
        return _get(open_project, "minio-api", "/minio/health/live").status_code == 200

    wait_until(routed, describe="Traefik to route minio-api.phlo.localhost")
    assert _get(open_project, "no-such-service").status_code == 404
    running = {entry["service"] for entry in open_project.phlo_json("services", "status")}
    assert "oauth2-proxy" not in running


def test_ingress_sends_every_route_to_sign_in_when_the_project_has_it(
    signed_in_project: LiveProject,
) -> None:
    def redirected() -> requests.Response | None:
        response = _get(signed_in_project, "minio-api", "/minio/health/live")
        return response if response.status_code == 302 else None

    response = wait_until(redirected, describe="Traefik to require sign-in")
    assert "/dex/auth" in response.headers["Location"]
    assert "client_id=phlo" in response.headers["Location"]
    dashboard = _get(signed_in_project, "traefik", "/dashboard/")
    assert dashboard.status_code == 302
