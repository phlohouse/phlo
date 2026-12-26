"""Tests the nessie branch CLI, including diff rendering when the API
falls back to empty output."""

import json
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest
from click.testing import CliRunner

from phlo_nessie import cli_branch


def test_diff_skips_empty_render_when_api_falls_back(monkeypatch) -> None:
    """Fallback warning should not also render an empty diff result."""
    refs = [SimpleNamespace(name="feature"), SimpleNamespace(name="main")]
    fake_client = SimpleNamespace(list_references=lambda: refs)
    print_spy = MagicMock()

    monkeypatch.setattr(cli_branch, "get_nessie_client", lambda: fake_client)
    monkeypatch.setattr(
        cli_branch,
        "get_nessie_settings",
        lambda: SimpleNamespace(
            nessie_host="localhost",
            nessie_port=19120,
            nessie_scheme=lambda: "http",
            nessie_verify=lambda: True,
        ),
    )
    monkeypatch.setattr(cli_branch.requests, "get", MagicMock(side_effect=RuntimeError("boom")))
    monkeypatch.setattr(cli_branch.console, "print", print_spy)

    result = CliRunner().invoke(cli_branch.branch, ["diff", "feature", "main"])

    assert result.exit_code == 1
    assert "could not compare branches" in result.output
    rendered_messages = [call.args[0] for call in print_spy.call_args_list]
    assert "[yellow]No differences found[/yellow]" not in rendered_messages


def test_branch_list_shows_tags_only_with_all(monkeypatch):
    """Tags are no branches: they are listed, as tags, only when asked for."""
    model = pytest.importorskip("pynessie.model")
    refs = [model.Branch("main", "a" * 64), model.Tag("v1", "b" * 64)]
    client = SimpleNamespace(list_references=lambda: SimpleNamespace(references=refs))
    monkeypatch.setattr(cli_branch, "get_nessie_client", lambda: client)

    def listed(*options: str) -> list[tuple[str, str]]:
        result = CliRunner().invoke(cli_branch.branch, ["list", "--json", *options])
        assert result.exit_code == 0, result.output
        return [(ref["name"], ref["type"]) for ref in json.loads(result.stdout)]

    assert listed() == [("main", "branch")]
    assert listed("--all") == [("main", "branch"), ("v1", "tag")]
