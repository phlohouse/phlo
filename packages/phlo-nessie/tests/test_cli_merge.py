"""Branch merge ordering and failure reporting contracts."""

from types import SimpleNamespace
from unittest.mock import Mock

import click
import pytest
from click.testing import CliRunner

from phlo_nessie import cli_branch


def _changes(added=(), modified=(), deleted=()):
    return {
        "added_tables": list(added),
        "modified_tables": list(modified),
        "deleted_tables": list(deleted),
    }


@pytest.fixture
def merge_client(monkeypatch):
    """Provide isolated client, authorization and logging calls."""
    client = Mock()
    client.list_references.return_value = [
        SimpleNamespace(name="feature", hash_="feature-hash"),
        SimpleNamespace(name="main", hash_="main-hash"),
    ]
    auth = Mock()
    logger = Mock()
    monkeypatch.setattr(cli_branch, "get_nessie_client", lambda: client)
    monkeypatch.setattr(cli_branch, "enforce_surface_mutation_authorization", auth)
    monkeypatch.setattr(cli_branch, "logger", logger)
    return client, auth, logger


@pytest.mark.parametrize("dry_run,keep", [(True, False), (False, True), (False, False)])
def test_merge_authorization_precedes_mutations(merge_client, monkeypatch, dry_run, keep):
    client, auth, _ = merge_client

    def assert_authorized(**kwargs):
        auth.assert_any_call("branch.merge", cli_branch.get_nessie_cli_adapter)
        if not keep:
            auth.assert_any_call(
                "branch.delete", cli_branch.get_nessie_cli_adapter, resource_id="feature"
            )
        assert kwargs == {
            "from_ref": "feature",
            "onto_branch": "main",
            "from_hash": "feature-hash",
            "old_hash": "main-hash",
        }

    monkeypatch.setattr(cli_branch, "_preview_merge", lambda *_args: (_changes(), []))
    client.merge.side_effect = assert_authorized
    client.delete_branch.side_effect = lambda **kwargs: auth.assert_any_call(
        "branch.delete", cli_branch.get_nessie_cli_adapter, resource_id="feature"
    )
    cli_branch.merge.callback("feature", "main", dry_run, keep)
    assert client.merge.call_count == int(not dry_run)
    assert client.delete_branch.call_count == int(not dry_run and not keep)
    assert auth.call_count == (0 if dry_run else 1 if keep else 2)


@pytest.mark.parametrize("denied_command", ["branch.merge", "branch.delete"])
def test_merge_authorization_denial_precedes_client_access(
    merge_client, monkeypatch, denied_command
):
    _, auth, _ = merge_client
    get_client = Mock()
    monkeypatch.setattr(cli_branch, "get_nessie_client", get_client)

    def authorize(command, _adapter, **kwargs):
        if command == denied_command:
            raise click.ClickException("denied")

    auth.side_effect = authorize
    with pytest.raises(click.ClickException, match="denied"):
        cli_branch.merge.callback("feature", "main", False, False)
    get_client.assert_not_called()


@pytest.mark.parametrize(
    "refs,message",
    [
        ([], "source branch not found"),
        ([SimpleNamespace(name="feature", hash_="hash")], "target branch not found"),
        (
            [SimpleNamespace(name="feature"), SimpleNamespace(name="main", hash_="hash")],
            "branch hash unavailable",
        ),
    ],
)
def test_merge_missing_references_do_not_mutate(merge_client, refs, message):
    client, _, _ = merge_client
    client.list_references.return_value = refs
    with pytest.raises(click.ClickException, match=message):
        cli_branch.merge.callback("feature", "main", False, False)
    client.merge.assert_not_called()
    client.delete_branch.assert_not_called()


@pytest.mark.parametrize(
    "error,level,event,message",
    [
        (RuntimeError("CONFLICT"), "warning", "nessie_branch_merge_conflict", "merge conflict"),
        (RuntimeError("offline"), "error", "nessie_branch_merge_failed", "could not merge"),
    ],
)
def test_merge_errors_are_classified(merge_client, error, level, event, message):
    client, _, logger = merge_client
    client.merge.side_effect = error
    with pytest.raises(click.ClickException, match=message):
        cli_branch.merge.callback("feature", "main", False, False)
    assert getattr(logger, level).call_args.args == (event,)
    client.delete_branch.assert_not_called()


def test_merge_delete_failure_is_only_warning(merge_client):
    client, _, logger = merge_client
    client.delete_branch.side_effect = RuntimeError("offline")
    cli_branch.merge.callback("feature", "main", False, False)
    assert logger.warning.call_args.args == ("nessie_branch_merge_source_delete_failed",)
    logger.error.assert_not_called()


def test_merge_reference_failure_is_termination(merge_client):
    client, _, logger = merge_client
    client.list_references.side_effect = RuntimeError("offline")
    with pytest.raises(click.ClickException, match="could not merge"):
        cli_branch.merge.callback("feature", "main", False, False)
    assert logger.error.call_args.args == ("nessie_branch_merge_terminated",)


def test_merge_click_error_is_preserved(merge_client):
    client, _, logger = merge_client
    error = click.ClickException("specific failure")
    client.merge.side_effect = error
    with pytest.raises(click.ClickException) as caught:
        cli_branch.merge.callback("feature", "main", False, False)
    assert caught.value is error
    logger.error.assert_not_called()


def test_a_dry_run_says_which_tables_would_change(merge_client, monkeypatch):
    monkeypatch.setattr(
        cli_branch, "_preview_merge", lambda *_args: (_changes(added=["raw.orders"]), [])
    )

    result = CliRunner().invoke(cli_branch.branch, ["merge", "feature", "main", "--dry-run"])

    assert result.exit_code == 0, result.output
    assert "raw.orders" in result.output


@pytest.mark.parametrize("arguments", [[], ["--json"]])
def test_a_dry_run_fails_when_the_merge_would_conflict(merge_client, monkeypatch, arguments):
    monkeypatch.setattr(
        cli_branch,
        "_preview_merge",
        lambda *_args: (_changes(modified=["raw.orders"]), ["raw.orders"]),
    )

    result = CliRunner().invoke(cli_branch.branch, ["merge", "feature", "--dry-run", *arguments])

    assert result.exit_code == 1
    assert "raw.orders" in result.output
    merge_client[0].merge.assert_not_called()


def test_the_preview_asks_nessie_not_to_merge(monkeypatch):
    """Nessie ignores a field it does not know: a body with ``dryRun`` merges for real."""
    settings = SimpleNamespace(
        nessie_scheme=lambda: "http",
        nessie_host="nessie",
        nessie_port=19120,
        nessie_verify=lambda: True,
    )
    monkeypatch.setattr(cli_branch, "get_nessie_settings", lambda: settings)
    preview = {
        "commonAncestor": "base",
        "details": [
            {"key": {"elements": ["raw", "orders"]}},
            {"key": {"elements": ["raw", "customers"]}, "conflict": {"message": "changed"}},
        ],
    }
    post = Mock(return_value=Mock(json=lambda: preview))
    get = Mock(return_value=Mock(json=lambda: {"diffs": []}))
    monkeypatch.setattr(cli_branch.requests, "post", post)
    monkeypatch.setattr(cli_branch.requests, "get", get)

    _, conflicts = cli_branch._preview_merge("feature/x", "main", "head", "tip")

    assert conflicts == ["raw.customers"]
    assert post.call_args.args == ("http://nessie:19120/api/v2/trees/main%40tip/history/merge",)
    assert post.call_args.kwargs["json"] == {
        "fromRefName": "feature/x",
        "fromHash": "head",
        "isDryRun": True,
        "isReturnConflictAsResult": True,
    }
    # Compared with where the branches parted, not with what main is now.
    assert get.call_args.args == ("http://nessie:19120/api/v2/trees/%40head/diff/%40base",)


@pytest.mark.parametrize("scheme", ["http", "https"])
def test_the_client_talks_to_the_projects_nessie(monkeypatch, scheme):
    """The address reaches the real pynessie client, not its localhost default."""
    pytest.importorskip("pynessie")
    verify = "/stack/ca.crt" if scheme == "https" else True
    settings = SimpleNamespace(
        nessie_api_uri=lambda: f"{scheme}://nessie.example:10003/api/v1",
        nessie_verify=lambda: verify,
    )
    monkeypatch.setattr(cli_branch, "get_nessie_settings", lambda: settings)

    client = cli_branch.get_nessie_client()

    assert client._base_url == f"{scheme}://nessie.example:10003/api/v1"
    assert client._ssl_verify == verify


def test_the_client_keeps_pynessies_own_settings(monkeypatch):
    """Sign-in still comes from the NESSIE_ variables pynessie documents."""
    pytest.importorskip("pynessie")
    monkeypatch.setenv("NESSIE_AUTH_TYPE", "bearer")
    monkeypatch.setenv("NESSIE_AUTH_TOKEN", "a-token")
    monkeypatch.setenv("NESSIE_ENDPOINT", "http://elsewhere:1/api/v1")

    config = cli_branch._client_config("http://nessie.example:10003/api/v1")

    assert config["endpoint"].get() == "http://nessie.example:10003/api/v1"
    assert config["auth"]["type"].get() == "bearer"
    assert config["auth"]["token"].get() == "a-token"
    assert config["auth"]["timeout"].get(int) == 10


def test_the_client_reads_the_users_nessie_config_file(monkeypatch, tmp_path):
    """The file pynessie reads still counts, except for the address."""
    pytest.importorskip("pynessie")
    monkeypatch.setenv("NESSIEDIR", str(tmp_path))
    (tmp_path / "config.yaml").write_text(
        "endpoint: http://elsewhere:1/api/v1\nauth:\n  type: bearer\n  token: from-the-file\n"
    )

    config = cli_branch._client_config("http://nessie.example:10003/api/v1")

    assert config["endpoint"].get() == "http://nessie.example:10003/api/v1"
    assert config["auth"]["type"].get() == "bearer"
    assert config["auth"]["token"].get() == "from-the-file"
