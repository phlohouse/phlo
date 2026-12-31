"""Tests nessie branch creation: reference response shape parsing and
head reporting in CLI output."""

from types import SimpleNamespace

from click.testing import CliRunner

from phlo_nessie import cli_branch


def test_create_uses_references_response_shape(monkeypatch) -> None:
    refs = SimpleNamespace(
        references=[
            SimpleNamespace(name="main", hash_="1234567890abcdef"),
        ]
    )
    created_branch = SimpleNamespace(name="feature/demo", hash_="fedcba0987654321")
    fake_client = SimpleNamespace(
        list_references=lambda: refs,
        create_branch=lambda **_kwargs: created_branch,
    )

    monkeypatch.setattr(cli_branch, "get_nessie_client", lambda: fake_client)

    result = CliRunner().invoke(cli_branch.branch, ["create", "feature/demo"])

    assert result.exit_code == 0
    assert "Created the branch feature/demo" in result.output
    assert "  Commit   fedcba09" in result.output


def test_create_starts_from_an_earlier_commit(monkeypatch) -> None:
    refs = SimpleNamespace(references=[SimpleNamespace(name="main", hash_="head")])
    asked: dict[str, str] = {}

    def create_branch(**kwargs):
        asked.update(kwargs)
        return SimpleNamespace(name="old", hash_="d765dd892efc")

    monkeypatch.setattr(
        cli_branch,
        "get_nessie_client",
        lambda: SimpleNamespace(list_references=lambda: refs, create_branch=create_branch),
    )
    monkeypatch.setattr(
        cli_branch.NessieResource,
        "resolve_commit",
        lambda _self, ref, commit: "d765dd892efc" if (ref, commit) == ("main", "d765") else None,
    )

    result = CliRunner().invoke(cli_branch.branch, ["create", "old", "--from", "main@d765"])
    missing = CliRunner().invoke(cli_branch.branch, ["create", "old", "--from", "main@ffff"])
    empty = CliRunner().invoke(cli_branch.branch, ["create", "old", "--from", "main@"])

    assert result.exit_code == 0, result.output
    assert asked == {"branch": "old", "ref": "main", "hash_on_ref": "d765dd892efc"}
    assert missing.exit_code != 0
    assert "commit not found" in missing.output
    assert empty.exit_code != 0
