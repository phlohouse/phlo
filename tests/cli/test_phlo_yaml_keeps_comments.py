"""Commands that change phlo.yaml keep the user's comments and layout.

phlo.yaml is the user's file. ``phlo services add`` and ``remove``, ``phlo
services init`` and ``phlo upgrade`` used to dump the whole mapping back,
which dropped every comment the user and ``phlo init`` wrote.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

import pytest
import yaml
from click.testing import CliRunner

from phlo.config.layout import SHARED_LAYOUT_MARKER
from phlo.config.yaml_blocks import render_changes

if TYPE_CHECKING:
    from pathlib import Path

_FILE = """\
# phlo project configuration
format_version: 2
name: lake
# Which services run, and why.
services:
  # pgweb stays off until the team needs it
  enabled:
  - postgres
  - minio
  phlo-api:
    environment:
      A: "1"   # set by ops
env:
  MY_VAR: "1"  # inline note

# Trailing notes stay at the end.
"""


def _comments(text: str) -> list[str]:
    return [line.split("#", 1)[1].strip() for line in text.splitlines() if "#" in line]


def test_changed_nested_keys_are_rewritten_and_comments_kept() -> None:
    updated = yaml.safe_load(_FILE)
    updated["services"]["enabled"].append("pgweb")
    updated["services"]["phlo-api"]["environment"]["B"] = "2"
    updated["tls"] = {"enabled": True}

    text = render_changes(_FILE, updated)

    assert yaml.safe_load(text) == updated
    for comment in (
        "phlo project configuration",
        "Which services run, and why.",
        "pgweb stays off until the team needs it",
        "set by ops",
        "inline note",
        "Trailing notes stay at the end.",
    ):
        assert comment in _comments(text)


def test_removed_keys_go_and_the_rest_stays_as_written() -> None:
    updated = yaml.safe_load(_FILE)
    del updated["env"]

    text = render_changes(_FILE, updated)

    assert yaml.safe_load(text) == updated
    assert "inline note" not in text
    assert text.startswith("# phlo project configuration\nformat_version: 2\n")
    assert '      A: "1"   # set by ops' in text


def test_an_unchanged_file_is_returned_as_it_is() -> None:
    assert render_changes(_FILE, yaml.safe_load(_FILE)) == _FILE


@pytest.mark.parametrize(
    "text",
    [
        "services: {enabled: [postgres]}  # flow style\n",
        "base: &base\n  a: 1\nservices:\n  <<: *base\n",
        "",
    ],
)
def test_layouts_that_cannot_be_edited_in_place_are_still_written_correctly(text: str) -> None:
    updated = {"services": {"enabled": ["postgres", "pgweb"]}}

    assert yaml.safe_load(render_changes(text, updated)) == updated


def test_services_add_and_remove_keep_phlo_yaml_comments(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from phlo.cli.commands.services import add as add_module
    from phlo.cli.commands.services import remove as remove_module

    (tmp_path / "phlo.yaml").write_text(_FILE, encoding="utf-8")
    (tmp_path / ".phlo").mkdir()
    (tmp_path / ".phlo" / ".gitignore").write_text(SHARED_LAYOUT_MARKER)
    monkeypatch.chdir(tmp_path)

    runner = CliRunner()
    added = runner.invoke(add_module.add_cmd, ["pgweb", "--no-start"])
    assert added.exit_code == 0, added.output
    text = (tmp_path / "phlo.yaml").read_text(encoding="utf-8")
    assert "pgweb" in yaml.safe_load(text)["services"]["enabled"]
    assert "pgweb stays off until the team needs it" in text
    assert "set by ops" in text

    removed = runner.invoke(remove_module.remove_cmd, ["pgweb", "--keep-running", "--yes"])
    assert removed.exit_code == 0, removed.output
    text = (tmp_path / "phlo.yaml").read_text(encoding="utf-8")
    assert "pgweb" in yaml.safe_load(text)["services"]["disabled"]
    assert "phlo project configuration" in text
    assert "set by ops" in text


def test_items_of_a_list_keep_their_comments() -> None:
    text = """\
rules:
  # about a
  - name: a  # as it was
    to: [x]
  # about b
  - name: b
    to: [x, y]
  # about c
  - name: c

# at the end
"""
    updated = yaml.safe_load(text)
    updated["rules"] = [updated["rules"][0], {"name": "b", "to": ["y"]}, {"name": "d"}]

    changed = render_changes(text, updated)

    assert yaml.safe_load(changed) == updated
    assert _comments(changed) == ["about a", "as it was", "about b", "at the end"]
