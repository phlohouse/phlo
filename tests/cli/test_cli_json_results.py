"""Commands with their own ``--json`` result, and the boundary's reading of trailing JSON."""

from __future__ import annotations

import json

from click.testing import CliRunner

from phlo.cli.contract import _split_trailing_json
from phlo.cli.main import cli


def test_trailing_json_keeps_the_result_and_reports_what_came_before() -> None:
    content, chatter = _split_trailing_json('Container db Started\n\n{"ok": true}\n')

    assert json.loads(content) == {"ok": True}
    assert chatter == ["Container db Started"]


def test_plain_json_and_plain_text_come_back_unchanged() -> None:
    assert _split_trailing_json('{"ok": true}') == ('{"ok": true}', [])
    assert _split_trailing_json("just words") == ("just words", [])


def test_lineage_column_without_a_database_fails_with_a_recovery_step(monkeypatch) -> None:
    monkeypatch.setattr(
        "phlo_lineage.store.resolve_lineage_db_url_with_postgres_fallback", lambda: None
    )

    result = CliRunner().invoke(cli, ["lineage", "column", "upstream", "silver.orders", "--json"])

    assert result.exit_code == 1
    assert result.stdout == ""
    assert "No lineage database configured" in result.stderr
