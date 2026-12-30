"""Tests for start preflight and service selection planning.

Verifies the selection plan honours defaults, profiles, and explicit
requests while rejecting disabled or unknown service names, and that the
start preflight plan carries the compose inputs and resolved backend.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

import click
import pytest

from phlo.cli.commands.services.planner import (
    build_service_selection_plan,
    build_start_preflight_plan,
)
from phlo.plugins.discovery import ServiceDefinition

if TYPE_CHECKING:
    from pathlib import Path

pytestmark = pytest.mark.usefixtures("installed_once")


def _service(
    name: str,
    *,
    default: bool = False,
    profile: str | None = None,
) -> ServiceDefinition:
    return ServiceDefinition.from_dict(
        {"name": name, "image": f"{name}:latest", "default": default, "profile": profile},
        None,
    )


@pytest.mark.parametrize(
    ("services", "requested_names", "expected"),
    [
        (
            {
                "postgres": _service("postgres", default=True),
                "grafana": _service("grafana", profile="observability"),
                "hasura": _service("hasura", profile="api"),
            },
            [],
            ["postgres", "grafana"],
        ),
        (
            {
                "postgres": _service("postgres", default=True),
                "grafana": _service("grafana", default=True, profile="observability"),
            },
            ["postgres"],
            ["postgres"],
        ),
    ],
    ids=["default-plus-profile", "requested-only"],
)
def test_selection_plan_selects_defaults_profiles_or_requested(
    services, requested_names, expected
) -> None:
    plan = build_service_selection_plan(
        services=services,
        config={},
        profiles=("observability",),
        requested_names=requested_names,
    )

    assert [service.name for service in plan.selected_services] == expected
    assert plan.disabled_names == frozenset()


def test_selection_plan_excludes_disabled_services() -> None:
    services = {
        "postgres": _service("postgres", default=True),
        "grafana": _service("grafana", default=True),
    }

    plan = build_service_selection_plan(
        services=services,
        config={"services": {"grafana": {"enabled": False}}},
        profiles=(),
        requested_names=[],
    )

    assert [service.name for service in plan.selected_services] == ["postgres"]
    assert plan.disabled_names == frozenset({"grafana"})


def test_selection_plan_rejects_disabled_requested_service() -> None:
    services = {"grafana": _service("grafana", default=True)}

    with pytest.raises(click.ClickException) as exc:
        build_service_selection_plan(
            services=services,
            config={"services": {"grafana": {"enabled": False}}},
            profiles=(),
            requested_names=["grafana"],
        )

    assert "grafana" in str(exc.value)


def test_selection_plan_rejects_unknown_requested_service() -> None:
    services = {"postgres": _service("postgres", default=True)}

    with pytest.raises(click.ClickException) as exc:
        build_service_selection_plan(
            services=services,
            config={},
            profiles=(),
            requested_names=["missing"],
        )

    assert str(exc.value) == "Unknown service name(s): missing"


def test_start_preflight_plan_contains_compose_inputs(tmp_path: Path) -> None:
    phlo_dir = tmp_path / ".phlo"
    compose_file = phlo_dir / "docker-compose.yml"
    project_root = tmp_path
    service = _service("postgres", default=True)

    plan = build_start_preflight_plan(
        phlo_dir=phlo_dir,
        compose_file=compose_file,
        project_root=project_root,
        project_name="demo",
        services=[service],
        backend_name="docker",
    )

    assert plan.phlo_dir == phlo_dir
    assert plan.compose_file == compose_file
    assert plan.project_root == project_root
    assert plan.project_name == "demo"
    assert plan.service_names == ["postgres"]
    assert plan.backend_name == "docker"


def test_selection_plan_leaves_out_defaults_that_need_a_disabled_service() -> None:
    """Disabling minio also keeps out minio-setup, which would pull minio back in."""
    services = {
        "minio": _service("minio", default=True),
        "minio-setup": ServiceDefinition.from_dict(
            {
                "name": "minio-setup",
                "image": "setup:latest",
                "default": True,
                "depends_on": ["minio"],
            },
            None,
        ),
        "bucket-report": ServiceDefinition.from_dict(
            {
                "name": "bucket-report",
                "image": "r:latest",
                "default": True,
                "depends_on": ["minio-setup"],
            },
            None,
        ),
        "rustfs": _service("rustfs"),
        "trino": _service("trino", default=True),
    }

    plan = build_service_selection_plan(
        services=services,
        config={"services": {"enabled": ["rustfs"], "disabled": ["minio"]}},
        profiles=(),
        requested_names=[],
    )

    assert [service.name for service in plan.selected_services] == ["trino", "rustfs"]


def test_install_selection_leaves_out_defaults_that_need_a_disabled_service() -> None:
    """The regenerate path (select_services_to_install) agrees with the planner."""
    from phlo.cli.infrastructure.selection import select_services_to_install

    minio = _service("minio", default=True)
    setup = ServiceDefinition.from_dict(
        {"name": "minio-setup", "image": "s:latest", "default": True, "depends_on": ["minio"]},
        None,
    )
    trino = _service("trino", default=True)
    all_services = {"minio": minio, "minio-setup": setup, "trino": trino}

    selected = select_services_to_install(
        all_services=all_services,
        default_services=[minio, setup, trino],
        enabled_names=[],
        disabled_names=["minio"],
    )

    assert [service.name for service in selected] == ["trino"]
