"""Packages name state they keep inside the project, and backups keep it."""

from __future__ import annotations

from typing import TYPE_CHECKING

import pytest
import yaml

from phlo.backup.capabilities import STATE_LABEL as BACKUP_LABEL
from phlo.plugins.base.project_state import STATE_LABEL, validate_state_path
from phlo.plugins.compose import project_state as project_state_module
from phlo.plugins.compose.generator import ComposeGenerator
from phlo.plugins.compose.project_state import apply_state_label, mounts_project
from phlo.plugins.discovery import ServiceDefinition, ServiceDiscovery

if TYPE_CHECKING:
    from pathlib import Path


class _EntryPoint:
    def __init__(self, name: str, contributor) -> None:
        self.name = name
        self.value = f"pkg:{name}"
        self.contributor = contributor

    def load(self):
        return self.contributor


def _install(monkeypatch: pytest.MonkeyPatch, **contributors) -> None:
    monkeypatch.setattr(
        project_state_module,
        "entry_points",
        lambda group: [_EntryPoint(name, item) for name, item in contributors.items()],
    )


def _service(name: str, volumes: list[str]) -> ServiceDefinition:
    return ServiceDefinition(
        name=name,
        description="test",
        image="ghcr.io/example/svc:1",
        compose={"volumes": volumes},
    )


def test_compose_and_backup_agree_on_the_label() -> None:
    assert STATE_LABEL == BACKUP_LABEL == "phlo.backup.state"


@pytest.mark.parametrize("path", ["", "/var/lake", "../lake", ".", "a,b"])
def test_state_paths_must_stay_inside_the_project(path: str) -> None:
    with pytest.raises(ValueError, match="inside the project"):
        validate_state_path(path)


def test_services_that_mount_the_project_carry_the_state_label(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    _install(
        monkeypatch,
        lake=lambda root: [".phlo/ducklake"],
        engine=lambda root: (".phlo/transform",),
        unused=lambda root: (),
    )
    output = tmp_path / "project/.phlo"
    output.mkdir(parents=True)
    services = [
        _service("code", ["./dagster:/opt/dagster", "../:/app"]),
        _service("reader", ["../:/app:ro"]),
        _service("store", ["data:/data"]),
    ]

    compose = yaml.safe_load(
        ComposeGenerator(ServiceDiscovery()).generate_compose(services, output)
    )

    labels = {name: (config.get("labels") or {}) for name, config in compose["services"].items()}
    assert labels["code"][STATE_LABEL] == ".phlo/ducklake,.phlo/transform"
    assert STATE_LABEL not in labels["reader"]
    assert STATE_LABEL not in labels["store"]


def test_a_failing_or_escaping_contributor_stops_generation(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    _install(monkeypatch, bad=lambda root: ["../elsewhere"])
    with pytest.raises(ValueError, match="inside the project"):
        project_state_module.project_state_paths(tmp_path)

    def broken(root: Path) -> list[str]:
        raise RuntimeError("no config")

    _install(monkeypatch, broken=broken)
    with pytest.raises(ValueError, match="broken"):
        project_state_module.project_state_paths(tmp_path)


def test_label_merges_with_list_labels() -> None:
    config = {"volumes": ["..:/app"], "labels": ["a=b", f"{STATE_LABEL}=old"]}
    apply_state_label(config, [".phlo/x"])
    assert config["labels"] == ["a=b", f"{STATE_LABEL}=.phlo/x"]
    assert mounts_project({"volumes": [{"type": "bind", "source": "..", "target": "/app"}]})
