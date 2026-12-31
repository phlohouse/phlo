"""``phlo fivetran`` against the fake Fivetran API."""

from __future__ import annotations

import json

from click.testing import CliRunner

from phlo_fivetran.cli import fivetran_group


def _invoke(*args):
    return CliRunner().invoke(fivetran_group, list(args))


def test_lists_connections(fake_fivetran):
    result = _invoke("connections")
    assert result.exit_code == 0, result.output
    assert "sf_conn     salesforce" in result.output
    assert "paused     never" in result.output
    rows = json.loads(_invoke("connections", "--json").output)
    assert [row["id"] for row in rows] == ["sf_conn", "pg_conn"]


def test_prints_tables_and_a_dbt_sources_block(fake_fivetran):
    assert _invoke("tables", "sf_conn").output.split() == [
        "salesforce.account",
        "salesforce.opportunity",
    ]
    block = _invoke("tables", "sf_conn", "--dbt-source", "salesforce").output
    assert "phlo_asset_key: fivetran_salesforce" in block
    assert "- name: opportunity" in block


def test_status_and_sync(fake_fivetran):
    status = _invoke("status", "sf_conn")
    assert "  Setup       connected" in status.output
    result = _invoke("sync", "sf_conn", "--timeout", "60")
    assert result.exit_code == 0, result.output
    assert "✓ Synced sf_conn" in result.output


def test_sync_failure_exits_non_zero(fake_fivetran):
    result = _invoke("sync", "pg_conn")
    assert result.exit_code != 0
    assert "paused" in result.output


def test_missing_secrets_name_the_fix(fake_fivetran, monkeypatch):
    monkeypatch.delenv("FIVETRAN_API_KEY")
    result = _invoke("connections")
    assert result.exit_code != 0
    assert "phlo secrets set FIVETRAN_API_KEY" in result.output
