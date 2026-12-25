"""Log rotation and memory limits for every generated Compose service."""

from pathlib import Path

import pytest
import yaml

from phlo.config_schema import ProjectConfig
from phlo.infrastructure.container_backend import DockerBackend, PodmanBackend
from phlo.plugins.compose.generator import ComposeGenerator
from phlo.plugins.compose.limits import ContainerLimits
from phlo.plugins.discovery import ServiceDiscovery

ROOT = Path(__file__).resolve().parents[2]
ROTATED = {"driver": "json-file", "options": {"max-size": "10m", "max-file": "3"}}


def _render(tmp_path, project_config=None, overrides=None, backend=None):
    discovery = ServiceDiscovery()
    definitions = list(discovery.discover().values())
    limits = ContainerLimits.from_project_config(
        project_config or {}, render_logging=(backend or DockerBackend()).compose_logging
    )
    return yaml.safe_load(
        ComposeGenerator(discovery).generate_compose(
            definitions, tmp_path, user_overrides=overrides or {}, container_limits=limits
        )
    )["services"]


def test_every_bundled_service_declares_a_memory_limit() -> None:
    missing = []
    for path in (ROOT / "packages").glob("*/src/*/*.yaml"):
        document = yaml.safe_load(path.read_text())
        is_service = isinstance(document, dict) and {"name", "compose"} <= document.keys()
        if is_service and not document["compose"].get("mem_limit"):
            missing.append(str(path.relative_to(ROOT)))
    assert missing == []


def test_every_service_gets_rotated_logs_and_its_memory_limit(tmp_path) -> None:
    services = _render(tmp_path)
    assert {name for name, config in services.items() if config.get("logging") != ROTATED} == set()
    assert {name for name, config in services.items() if not config.get("mem_limit")} == set()
    assert services["trino"]["mem_limit"] == "2g"


def test_project_overrides_replace_and_remove_limits(tmp_path) -> None:
    services = _render(
        tmp_path,
        project_config={"infrastructure": {"logging": {"max_size": "50m", "max_files": 5}}},
        overrides={
            "trino": {"memory": "6g", "logging": {"max_size": "1g", "max_files": 2}},
            "postgres": {"memory": "unlimited"},
            "minio": {"logging": {"max_size": "20m"}},
            "dagster": {"logging": {"max_files": 9}},
        },
    )
    # What a service leaves out follows the whole stack.
    assert services["minio"]["logging"]["options"] == {"max-size": "20m", "max-file": "5"}
    assert services["dagster"]["logging"]["options"] == {"max-size": "50m", "max-file": "9"}
    assert services["trino"]["mem_limit"] == "6g"
    assert services["trino"]["logging"]["options"] == {"max-size": "1g", "max-file": "2"}
    assert "mem_limit" not in services["postgres"]
    assert services["nessie"]["logging"]["options"] == {"max-size": "50m", "max-file": "5"}


def test_stack_wide_switches_leave_the_engine_defaults(tmp_path) -> None:
    services = _render(
        tmp_path,
        project_config={"infrastructure": {"logging": False, "memory_limits": False}},
        overrides={"trino": {"memory": "3g"}},
    )
    assert not any("logging" in config for config in services.values())
    assert [name for name, config in services.items() if "mem_limit" in config] == ["trino"]


def test_backend_renders_its_own_rotation(tmp_path) -> None:
    services = _render(tmp_path, backend=PodmanBackend())
    assert services["postgres"]["logging"] == {
        "driver": "k8s-file",
        "options": {"max-size": "10m"},
    }
    assert DockerBackend().compose_logging("10m", 3) == ROTATED


INVALID_INFRASTRUCTURE = [
    {"infrastructure": {"logging": {"max_size": "lots"}}},
    {"infrastructure": {"logging": {"max_files": 0}}},
    {"infrastructure": {"logging": "yes"}},
    {"infrastructure": {"memory_limits": "no"}},
]


@pytest.mark.parametrize(
    "config", [*INVALID_INFRASTRUCTURE, {"services": {"trino": {"memory": "4 gigs"}}}]
)
def test_invalid_settings_fail_config_validation(config) -> None:
    with pytest.raises(ValueError):
        ProjectConfig.model_validate(config)


@pytest.mark.parametrize("config", INVALID_INFRASTRUCTURE)
def test_invalid_stack_settings_are_refused_when_rendering(config) -> None:
    with pytest.raises(ValueError):
        ContainerLimits.from_project_config(config)
