"""A service phlo.yaml enables after its package stopped shipping it.

phlo-retired used to ship Compose services and no longer does, so projects
that enabled them must get a clear way out instead of an unknown-name error.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

import pytest
import yaml
from click.testing import CliRunner

from tests.support import FakeDiscovery, _service

if TYPE_CHECKING:
    from phlo.plugins.discovery import ServiceDefinition


class RustfsOnly(FakeDiscovery):
    def discover(self) -> dict[str, ServiceDefinition]:
        return {"rustfs": _service("rustfs", default=True)}

    def get_default_services(self, disabled_services=None) -> list[ServiceDefinition]:
        return [_service("rustfs", default=True)]

    def get_available_profiles(self) -> set[str]:
        return set()


@pytest.fixture
def project(monkeypatch: pytest.MonkeyPatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    phlo_dir = tmp_path / ".phlo"
    phlo_dir.mkdir()
    (phlo_dir / "docker-compose.yml").write_text("services:\n  rustfs: {}\n")
    config_file = tmp_path / "phlo.yaml"
    config_file.write_text(
        yaml.dump({"name": "demo", "services": {"enabled": ["retired"], "disabled": []}})
    )
    return phlo_dir, config_file


def test_start_names_the_enabled_service_no_package_provides(
    monkeypatch: pytest.MonkeyPatch, project
) -> None:
    from phlo.cli.commands.services import start as start_module

    phlo_dir, _config_file = project
    monkeypatch.setattr(start_module, "ensure_phlo_dir", lambda: phlo_dir)
    monkeypatch.setattr(start_module, "ServiceDiscovery", RustfsOnly)
    monkeypatch.setattr(start_module, "get_project_name", lambda: "demo")
    monkeypatch.setattr(
        start_module,
        "require_container_backend",
        lambda *_a, **_kw: pytest.fail("must fail before contacting the backend"),
    )

    result = CliRunner().invoke(start_module.start_cmd, ["--service", "rustfs,retired"])

    assert result.exit_code != 0
    assert "phlo.yaml enables retired, which no installed package provides" in result.output
    assert "Run: phlo services remove retired --yes" in result.output


def test_remove_forgets_the_enabled_service_no_package_provides(
    monkeypatch: pytest.MonkeyPatch, project
) -> None:
    from phlo.cli.commands.services import remove as remove_module

    _phlo_dir, config_file = project
    regenerated: list[dict] = []
    monkeypatch.setattr(remove_module, "ServiceDiscovery", RustfsOnly)
    monkeypatch.setattr(
        remove_module, "_regenerate_compose", lambda _d, config, _p: regenerated.append(config)
    )

    refused = CliRunner().invoke(remove_module.remove_cmd, ["retired", "--keep-running"])
    assert refused.exit_code == 2, refused.output
    assert regenerated == []
    result = CliRunner().invoke(remove_module.remove_cmd, ["retired", "--keep-running", "--yes"])
    assert result.exit_code == 0, result.output
    assert "Removed retired from phlo.yaml." in result.output
    services = yaml.safe_load(config_file.read_text())["services"]
    assert "retired" not in services.get("enabled", [])
    assert "retired" not in services.get("disabled", [])
    assert len(regenerated) == 1


def test_remove_still_reports_a_name_phlo_yaml_never_enabled(
    monkeypatch: pytest.MonkeyPatch, project
) -> None:
    from phlo.cli.commands.services import remove as remove_module

    monkeypatch.setattr(remove_module, "ServiceDiscovery", RustfsOnly)
    monkeypatch.setattr(
        remove_module, "_regenerate_compose", lambda *_a: pytest.fail("nothing to regenerate")
    )

    result = CliRunner().invoke(remove_module.remove_cmd, ["typo", "--keep-running"])

    assert "Removed 'typo'" not in result.output


def test_a_check_without_the_package_names_everything_asked_for(
    monkeypatch: pytest.MonkeyPatch, project
) -> None:
    """The rest of a request, such as a profile's services, is not lost with the one unknown."""
    from phlo.cli.commands.services import uninstalled

    phlo_dir, _config_file = project
    asked: list[list[str]] = []
    monkeypatch.setattr(uninstalled, "ServiceDiscovery", RustfsOnly)
    monkeypatch.setattr(uninstalled, "running_services", lambda *_args: [])
    monkeypatch.setattr(uninstalled, "_check_with", lambda _p, names, _r: asked.append(names))

    change = uninstalled.check_uninstalled(["superset"], ["rustfs", "superset"], phlo_dir)

    assert asked == [["rustfs", "superset"]]
    assert [part.name for part in change.starts] == ["rustfs", "superset"]
    assert change.complete is False
