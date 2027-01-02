"""A first init with sign-in renders Trino rules from the project's roles."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from click.testing import CliRunner

from phlo.cli.commands.services import init as init_module

pytestmark = pytest.mark.usefixtures("installed_once")


def test_first_sign_in_init_gives_the_local_administrator_table_access(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(tmp_path)
    result = CliRunner().invoke(init_module.init_cmd, ["--no-dev", "--profile", "api", "--auth"])
    assert result.exit_code == 0, result.output
    document = json.loads((tmp_path / ".phlo/trino/access-control.json").read_text())
    assert document["catalogs"][0] == {"user": r"(?i:admin@phlo\.localhost)", "allow": "all"}
    assert any(
        rule.get("user") == r"(?i:admin@phlo\.localhost)" and "INSERT" in rule["privileges"]
        for rule in document["tables"]
    )
