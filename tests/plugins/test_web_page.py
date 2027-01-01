"""Every service that has a web page says where it is, and links to it come out right."""

from __future__ import annotations

from collections.abc import Mapping
from pathlib import Path
from typing import Any

import pytest

from phlo.connect.context import ConnectContext
from phlo.connect.ingress import public_url_settings
from phlo.connect.web_pages import web_addresses
from phlo.plugins.compose.gateway import INGRESS_ROLE, apply_sign_in_gateway
from phlo.plugins.discovery.services import ServiceDefinition
from phlo.yaml_writer import dump_yaml

TOOL = {"title": "Charts", "does": "Draw.", "group": "look", "opens": "8088", "first": "Sign in."}


def _service(name: str = "charts", **manifest: Any) -> ServiceDefinition:
    return ServiceDefinition.from_dict({"name": name, **manifest}, None)


def _context(services: Mapping[str, Any], **given: Any) -> ConnectContext:
    return ConnectContext(project_root=Path("/shop"), services=services, **given)


def test_a_tool_says_its_title_port_and_first_step_once() -> None:
    page = _service(tool=TOOL, web_page={"password": "CHARTS_PASSWORD"}).web_page
    assert page
    assert (page.title, page.port, page.first) == ("Charts", 8088, "Sign in.")
    assert (page.password, page.inside) == ("CHARTS_PASSWORD", False)
    with pytest.raises(ValueError, match="tool already says web_page.port"):
        _service(tool=TOOL, web_page={"port": 1})


def test_a_service_without_a_page_has_none() -> None:
    assert _service().web_page is None
    # It is a page of Observatory, which has a place in the menu already.
    assert _service(tool={**TOOL, "opens": "/extensions/catalog"}).web_page is None


@pytest.mark.parametrize(
    ("block", "says"),
    [
        ({"port": 80}, "lacks title"),
        ({"title": "A", "port": "80"}, "container port"),
        ({"title": "A", "port": 80, "inside": "yes"}, "true or false"),
        ({"title": "A", "port": 80, "path": "ui"}, "starts with /"),
        ({"title": " ", "port": 80}, "is a text"),
        ({"title": "A", "port": 80, "url": "x"}, "takes only"),
    ],
)
def test_a_wrong_block_is_refused(block: dict[str, Any], says: str) -> None:
    with pytest.raises(ValueError, match=says):
        _service(web_page=block)


def test_the_address_is_the_port_that_the_project_chose() -> None:
    known = {"charts": _service(tool=TOOL, web_page={"public_url": "CHARTS_PUBLIC_URL"})}
    services = {"charts": {"ports": ["127.0.0.1:${CHARTS_PORT:-10007}:8088"]}}

    plain = web_addresses(_context(services), known)["charts"]
    assert (plain.port, plain.scheme, plain.open_to_others) == (10007, "http", False)
    assert plain.public_url is None

    env = {"CHARTS_PORT": "9000", "CHARTS_PUBLIC_URL": "https://charts.shop.example"}
    chosen = web_addresses(_context(services, env=env), known)["charts"]
    assert (chosen.port, chosen.public_url) == (9000, "https://charts.shop.example")

    # What someone wrote there can only be a web address.
    env["CHARTS_PUBLIC_URL"] = "javascript:alert(1)"
    assert web_addresses(_context(services, env=env), known)["charts"].public_url is None


def test_a_port_that_is_not_published_has_no_address() -> None:
    known = {"charts": _service(tool=TOOL)}
    assert web_addresses(_context({"charts": {}}), known) == {}
    assert web_addresses(_context({}), known) == {}


def test_a_process_has_the_port_of_its_container_and_these_pages_are_no_other_tool() -> None:
    known = {
        "charts": _service(
            tool=TOOL, compose={"ports": ["${CHARTS_PORT:-10007}:8088"]}, carries_pages=True
        )
    }
    context = _context({}, env={"CHARTS_PORT": "9000"})
    address = web_addresses(context, known, ["charts", "worker"])["charts"]
    assert (address.port, address.open_to_others, address.own) == (9000, False, True)


def test_others_can_open_a_port_that_listens_to_them() -> None:
    known = {"charts": _service(tool=TOOL)}
    address = web_addresses(_context({"charts": {"ports": ["10007:8088"]}}), known)["charts"]
    assert address.open_to_others


def test_a_service_with_a_certificate_is_opened_safely() -> None:
    known = {
        "store": _service("store", web_page={"title": "S", "port": 1}, tls={"certificate": True}),
        "charts": _service(tool=TOOL, tls={"client": True}),
    }
    services = {"store": {"ports": ["7:1"]}, "charts": {"ports": ["8:8088"]}}
    config = {"tls": {"enabled": True}}
    context = _context(services, config=config)
    assert context.tls
    found = web_addresses(context, known)
    assert (found["store"].scheme, found["charts"].scheme) == ("https", "http")


def test_a_page_behind_the_sign_in_keeps_its_port() -> None:
    charts = _service(tool=TOOL, sign_in=[8088], compose={"ports": ["${CHARTS_PORT:-10007}:8088"]})
    rendered = {
        "charts": {"ports": ["127.0.0.1:${CHARTS_PORT:-10007}:8088"]},
        "gateway": {},
        "oauth2-proxy": {},
    }
    apply_sign_in_gateway({"services": rendered}, [charts])
    assert "ports" not in rendered["charts"]
    env = {"CHARTS_PORT": "9000"}
    assert web_addresses(_context(rendered, env=env), {"charts": charts})["charts"].port == 9000


INGRESS = _service("door", provides={INGRESS_ROLE: {}})
BY_NAME = {
    "labels": {
        "traefik.enable": "true",
        "traefik.http.routers.c.rule": "Host(`${C_HOST:-charts.${DOMAIN:-shop.localhost}}`) && X",
        "traefik.http.services.c.loadbalancer.server.port": "8088",
    }
}


@pytest.mark.parametrize(
    ("env", "port", "address"),
    [
        ({}, 80, "http://charts.shop.localhost"),
        ({"DOOR": "8081", "DOMAIN": "b.localhost"}, 8081, "http://charts.b.localhost:8081"),
        ({"C_HOST": "charts.example"}, 80, "http://charts.example"),
        ({"CHARTS_URL": "https://own.example"}, 80, "https://own.example"),
    ],
)
def test_a_page_without_a_port_has_its_name_at_the_ingress(
    env: dict[str, str], port: int, address: str
) -> None:
    known = {"charts": _service(tool=TOOL, web_page={"public_url": "CHARTS_URL"}), "door": INGRESS}
    services = {"charts": BY_NAME, "door": {"ports": ["127.0.0.1:${DOOR:-80}:80"]}}
    page = web_addresses(_context(services, env=env), known)["charts"]
    assert (page.port, page.public_url, page.by_ingress) == (port, address, True)
    assert not page.open_to_others

    # With a port of its own, the page stays there, and no ingress means no address.
    here = {**services, "charts": {**BY_NAME, "ports": ["7:8088"]}}
    page = web_addresses(_context(here), known)["charts"]
    assert (page.port, page.public_url, page.by_ingress) == (7, None, False)
    assert web_addresses(_context({"charts": BY_NAME}), known) == {}


def test_the_public_url_setting_follows_the_ingress_only_where_nothing_else_leads(
    tmp_path: Path,
) -> None:
    services = [
        _service("charts", tool=TOOL, web_page={"public_url": "CHARTS_URL"}),
        _service("open", tool=TOOL, web_page={"public_url": "OPEN_URL"}),
        INGRESS,
    ]
    stack = dump_yaml(
        {
            "services": {
                "charts": BY_NAME,
                "open": {**BY_NAME, "ports": ["7:8088"]},
                "door": {"ports": ["${DOOR:-80}:80"]},
            }
        }
    )

    def settings(env: dict[str, str], proxy_only: bool = True) -> dict[str, str]:
        return public_url_settings(stack, services, env, tmp_path, proxy_only=proxy_only)

    assert settings({}) == {"CHARTS_URL": "http://charts.shop.localhost"}
    assert settings({}, proxy_only=False) == {}
    assert settings({"CHARTS_URL": "https://own.example"}) == {}
    # A setting of this computer alone counts too.
    (tmp_path / "overrides").mkdir()
    (tmp_path / "overrides" / ".env").write_text("DOOR=8081\n")
    assert settings({}) == {"CHARTS_URL": "http://charts.shop.localhost:8081"}
