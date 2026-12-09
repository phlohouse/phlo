"""Contract tests for the Traefik ingress and its read-only Docker metadata proxy.

Traefik never touches the Docker socket itself. It reads container labels
through ``traefik-docker``, an HAProxy that allows only GET and HEAD on the
metadata paths Traefik's Docker provider needs. These tests load the
manifests through service discovery, the same path ``phlo services`` uses, and
replay the HAProxy access rules against real Docker API paths.
"""

from __future__ import annotations

import re
from importlib import resources

import pytest
import yaml

from phlo.plugins.discovery.services import ServiceDiscovery
from phlo_traefik import settings


@pytest.fixture(scope="module")
def services():
    return ServiceDiscovery().discover(refresh=True)


def _proxy_rules() -> tuple[set[str], re.Pattern[str]]:
    """Read the allowed methods and the metadata path pattern from the shipped config."""
    config = resources.files("phlo_traefik").joinpath("docker-proxy.cfg").read_text("utf-8")
    methods = re.search(r"acl read_method method (.+)", config)
    paths = re.search(r"acl metadata path_reg (\S+)", config)
    assert methods and paths, "docker-proxy.cfg lost its read_method or metadata ACL"
    assert "http-request deny unless read_method" in config
    assert "http-request deny unless metadata" in config
    return set(methods.group(1).split()), re.compile(paths.group(1))


def _allowed(method: str, path: str) -> bool:
    methods, pattern = _proxy_rules()
    return method in methods and pattern.search(path) is not None


def test_discovery_finds_traefik_and_its_docker_proxy_in_the_proxy_profile(services) -> None:
    traefik, proxy = services["traefik"], services["traefik-docker"]

    assert (traefik.profile, proxy.profile) == ("proxy", "proxy")
    assert traefik.default is False and proxy.default is False
    assert proxy.files == [{"source": "docker-proxy.cfg", "dest": "traefik/docker-proxy.cfg"}]


def test_traefik_never_runs_without_sign_in(services) -> None:
    """Every route sits behind oauth2-proxy, so the ingress depends on it."""
    assert set(services["traefik"].depends_on) == {"traefik-docker", "oauth2-proxy"}


def test_traefik_reads_docker_only_through_the_proxy(services) -> None:
    compose = services["traefik"].compose
    command = compose["command"]

    assert "--providers.docker.endpoint=tcp://traefik-docker:2375" in command
    assert "--providers.docker.exposedbydefault=false" in command
    assert not any("docker.sock" in str(volume) for volume in compose.get("volumes", []))
    assert compose["user"] == "65532:65532"


def test_docker_proxy_is_internal_and_mounts_the_socket_read_only(services) -> None:
    proxy = services["traefik-docker"]
    compose = proxy.compose

    assert proxy.networks == {"traefik-docker": {"internal": True}}
    assert compose["networks"] == ["traefik-docker"]
    assert "ports" not in compose
    assert compose["read_only"] is True
    assert compose["cap_drop"] == ["ALL"]
    assert "no-new-privileges:true" in compose["security_opt"]
    socket = next(volume for volume in compose["volumes"] if "docker.sock" in volume)
    assert socket.endswith(":/var/run/docker.sock:ro")


@pytest.mark.parametrize(
    "path",
    [
        "/_ping",
        "/version",
        "/events",
        "/networks",
        "/networks/0123abcd",
        "/containers/json",
        "/containers/0123abcd/json",
        "/v1.47/containers/json",
        "/v1.47/events",
    ],
)
@pytest.mark.parametrize("method", ["GET", "HEAD"])
def test_docker_proxy_allows_metadata_reads(method: str, path: str) -> None:
    assert _allowed(method, path)


@pytest.mark.parametrize("method", ["POST", "PUT", "DELETE", "PATCH"])
def test_docker_proxy_refuses_every_write(method: str) -> None:
    assert not _allowed(method, "/containers/json")


@pytest.mark.parametrize(
    "path",
    [
        "/containers/create",
        "/containers/0123abcd/exec",
        "/containers/0123abcd/archive",
        "/containers/0123abcd/logs",
        "/images/json",
        "/volumes",
        "/secrets",
        "/info",
        "/containers/json/../exec",
        "/v1.47/swarm",
    ],
)
def test_docker_proxy_refuses_paths_outside_container_metadata(path: str) -> None:
    assert not _allowed("GET", path)


def test_settings_defaults_match_the_service_manifest() -> None:
    raw = resources.files("phlo_traefik").joinpath("service.yaml").read_text("utf-8")
    env_vars = yaml.safe_load(raw)["env_vars"]

    assert env_vars["TRAEFIK_HTTP_PORT"]["default"] == settings.TRAEFIK_HTTP_PORT_DEFAULT
    assert env_vars["TRAEFIK_DOMAIN"]["default"] == settings.TRAEFIK_DOMAIN_DEFAULT


def test_images_are_pinned_by_digest(services) -> None:
    for name in ("traefik", "traefik-docker"):
        assert re.search(r"@sha256:[0-9a-f]{64}$", services[name].image), name
