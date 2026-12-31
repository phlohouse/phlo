"""``phlo assets`` turns assets off and on in the project's files."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from click.testing import CliRunner, Result

from phlo.changes import live, records
from phlo.cli.commands import assets, exports
from phlo.descriptions import described

ASSETS = """\
from phlo.capabilities import AssetSpec, RunSpec, register_capability

for key, deps, cron in (
    ("orders", [], "0 6 * * *"),
    ("sales", ["orders"], "0 6 * * *"),
    ("report", ["sales"], None),
):
    run = RunSpec(fn=lambda _runtime: [], cron=cron)
    register_capability("asset", AssetSpec(key, "shop", None, deps=deps, run=run))
"""


@pytest.fixture
def project(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("PHLO_PROJECT_PATH", str(tmp_path))
    (tmp_path / "phlo.yaml").write_text("name: shop\n")
    (tmp_path / "domains").mkdir()
    (tmp_path / "domains/shop.py").write_text(ASSETS)
    # Reads the assets here, not in a process of its own.
    monkeypatch.setattr(assets, "known_assets", assets._described)
    monkeypatch.setattr(exports, "reload_orchestrator", lambda: None)
    return tmp_path


def _run(*arguments: str, code: int = 0) -> Result:
    result = CliRunner().invoke(assets.assets_group, list(arguments))
    assert result.exit_code == code, result.output
    return result


def _off(project: Path) -> list[str]:
    return [
        key
        for key in ("orders", "report", "sales")
        if (found := described(project, key)) and found.turned_off
    ]


def test_an_asset_goes_off_and_on(project: Path) -> None:
    said = _run("off", "sales").output
    assert (
        said
        == """\
✓ 1 asset turned off

  sales   off

  phlo assets on sales   turn it on again
"""
    )
    assert (project / "descriptions/sales.yml").read_text() == "table: sales\nturned_off: true\n"
    listed = json.loads(_run("list", "--off", "--local", "--json").stdout)["data"]["assets"]
    assert [(row["asset"], row["cron"]) for row in listed] == [("sales", "0 6 * * *")]
    assert "Shop    sales   off    0 6 * * *" in _run("list", "--local").output

    assert "turned off already" in _run("off", "sales").output
    assert _run("on", "sales").output == "✓ 1 asset turned on\n\n  sales   on\n"
    assert _off(project) == []
    assert _run("list", "--off", "--local").output == "Nothing is turned off.\n"


def test_a_whole_schedule_goes_off_and_on(project: Path) -> None:
    result = json.loads(_run("off", "--cron", "0  6 * * *", "--json").stdout)["data"]
    assert result == {
        "turned": "off",
        "assets": ["orders", "sales"],
        "changed": ["orders", "sales"],
        "change": "assets-1",
        "state": "live",
    }
    # The schedule is still known, though nothing is on it now.
    _run("on", "--cron", "0 6 * * *")
    assert _off(project) == []


def test_a_selection_chooses_them(project: Path) -> None:
    _run("off", "sales+")
    assert _off(project) == ["report", "sales"]


def test_it_can_be_undone_like_any_change(project: Path) -> None:
    _run("off", "sales")
    change = records.get(project, "sales-1")
    assert (change.note, records.state_of(change, records.outcome(project, "sales-1"))) == (
        "Turn off sales",
        "live",
    )
    outcome = live.check_undo(project, records.outcome(project, "sales-1"), "sales-1")
    live.undo(project, outcome, by="ana")
    assert _off(project) == []


def test_it_waits_where_changes_need_a_review(project: Path) -> None:
    (project / "phlo.yaml").write_text("name: shop\nchanges:\n  review: required\n")
    assert "this project needs a review first" in _run("off", "sales").output
    assert _off(project) == []
    assert records.outcome(project, "sales-1") is None
    result = json.loads(_run("off", "sales", "--json").stdout)["data"]
    assert (result["change"], result["state"]) == ("sales-2", "waits_for_review")


def test_a_name_that_is_wrong_changes_nothing(project: Path) -> None:
    for arguments in (("slaes",), (), ("sales", "--cron", "0 6 * * *"), ("--cron", "0 7 * * *")):
        _run("off", *arguments, code=1)
    assert not (project / "descriptions").exists()


def _domains() -> dict[str, str | None]:
    listed = json.loads(_run("list", "--local", "--json").stdout)["data"]["assets"]
    return {row["asset"]: row["domain"] for row in listed}


def test_a_domain_is_said_and_taken_back(project: Path) -> None:
    assert _domains() == {"orders": "Shop", "sales": "Shop", "report": "Shop"}
    assert (
        _run("domain", "Health", "orders", "sales").output
        == """\
✓ 2 assets moved

  orders   Health
  sales    Health
"""
    )
    assert (project / "descriptions/sales.yml").read_text() == "table: sales\ndomain: Health\n"
    assert _domains() == {"orders": "Health", "sales": "Health", "report": "Shop"}
    assert "report" not in _run("list", "--local", "--domain", "health").output
    assert _run("domain", "Health", "sales").output == "✓ Nothing changed: it was so already\n"
    assert (
        _run("domain", "", "sales", "report").output
        == """\
✓ 1 asset moved

  sales   as phlo finds it
"""
    )
    assert (
        "There are none in the domain Finance."
        in _run("list", "--local", "--domain", "Finance").output
    )


def test_a_domain_needs_a_name_that_can_stand_as_a_heading(project: Path) -> None:
    for name in ("no domain", "x" * 61):
        _run("domain", name, "sales", code=1)
    assert not (project / "descriptions").exists()
