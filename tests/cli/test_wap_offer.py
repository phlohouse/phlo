"""Write-audit-publish is offered wherever the project's catalogue keeps branches."""

from __future__ import annotations

import json
from typing import TYPE_CHECKING

import pytest
from click.testing import CliRunner

from phlo.capabilities.registry import register_capability
from phlo.capabilities.specs import CatalogSpec
from phlo.capabilities.support import CapabilitySupport
from phlo.cli.commands.services import add
from phlo.cli.main import cli
from phlo.wap_offer import catalog_branches, offered_by

if TYPE_CHECKING:
    from pathlib import Path

CONFIG = "name: shop\ncapabilities:\n  defaults:\n    catalog: {catalog}\n"


@pytest.fixture
def project(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """A project on a catalogue phlo has never heard of, which keeps branches."""
    (tmp_path / "phlo.yaml").write_text(CONFIG.format(catalog="orchard"))
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("PHLO_PROJECT_PATH", str(tmp_path))
    support = CapabilitySupport(supports_refs=True, supports_promote=True)
    register_capability("catalog", CatalogSpec(name="orchard", provider=object(), support=support))
    return tmp_path


def test_any_package_that_declares_branches_counts(project: Path) -> None:
    assert catalog_branches("orchard") is True
    assert catalog_branches("ducklake") is False
    assert catalog_branches("nobody-provides-this") is None
    assert offered_by(project) == "orchard"


@pytest.mark.parametrize(
    "text",
    [
        CONFIG.format(catalog="ducklake"),
        CONFIG.format(catalog="orchard") + "wap:\n  enabled: true\n",
    ],
    ids=["no branches", "already on"],
)
def test_nothing_is_offered_when_it_is_on_or_impossible(project: Path, text: str) -> None:
    (project / "phlo.yaml").write_text(text)
    assert offered_by(project) is None


def test_doctor_mentions_it_without_warning(project: Path) -> None:
    result = CliRunner().invoke(cli, ["doctor", "--json"])
    checks = {check["id"]: check for check in json.loads(result.output)["data"]["checks"]}
    check = checks["project.write_audit_publish"]
    assert check["status"] == "ok"
    assert "orchard" in check["message"] and "wap.enabled=true" in check["message"]


@pytest.mark.parametrize(("added", "offered"), [("orchard", True), ("superset", False)])
def test_adding_the_catalogue_offers_it(
    project: Path, monkeypatch: pytest.MonkeyPatch, added: str, offered: bool
) -> None:
    monkeypatch.setattr(add, "_add_services", lambda *_args: {"enabled": [added]})
    result = CliRunner().invoke(cli, ["services", "add", added])
    assert result.exit_code == 0, result.output
    assert ("wap.enabled=true" in result.output) is offered
