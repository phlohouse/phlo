"""`phlo branch delete` previews the commit it deletes and asks first."""

from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from click.testing import CliRunner
from phlo_nessie import cli_branch


@pytest.fixture
def client(monkeypatch):
    client = Mock()
    client.list_references.return_value = [
        SimpleNamespace(name="feature", hash_="0123456789abcdef"),
        SimpleNamespace(name="main", hash_="main-hash"),
    ]
    monkeypatch.setattr(cli_branch, "get_nessie_client", lambda: client)
    monkeypatch.setattr(cli_branch, "enforce_surface_mutation_authorization", Mock())
    return client


def test_delete_without_a_terminal_refuses_and_keeps_the_branch(client) -> None:
    result = CliRunner().invoke(cli_branch.branch, ["delete", "feature"])

    assert result.exit_code == 2, result.output
    assert "commit 0123456789ab" in result.stderr
    assert "--yes" in result.stderr
    client.delete_branch.assert_not_called()


def test_delete_with_yes_deletes_that_commit(client) -> None:
    result = CliRunner().invoke(cli_branch.branch, ["delete", "feature", "--yes"])

    assert result.exit_code == 0, result.output
    client.delete_branch.assert_called_once_with(branch="feature", hash_="0123456789abcdef")


def test_declining_cancels_instead_of_failing(client, monkeypatch) -> None:
    import click

    import phlo.cli.output as output

    monkeypatch.setattr(output, "is_interactive", lambda: True)
    monkeypatch.setattr(click, "confirm", Mock(side_effect=click.Abort()))
    result = CliRunner().invoke(cli_branch.branch, ["delete", "feature"])

    assert isinstance(result.exception, SystemExit) or result.exit_code != 0
    assert "could not delete branch" not in result.output
    client.delete_branch.assert_not_called()
