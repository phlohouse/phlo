"""Verify DagsterSettings resolves domains_path across the PHLO_DOMAINS_PATH
and legacy DOMAINS_PATH aliases."""

from __future__ import annotations

from phlo_dagster.settings import DagsterSettings


def test_dagster_settings_accepts_phlo_domains_path_alias(monkeypatch) -> None:
    monkeypatch.setenv("PHLO_DOMAINS_PATH", "/app/domains")
    monkeypatch.delenv("DOMAINS_PATH", raising=False)

    assert DagsterSettings().domains_path == "/app/domains"


def test_dagster_settings_accepts_legacy_domains_path_alias(monkeypatch) -> None:
    monkeypatch.delenv("PHLO_DOMAINS_PATH", raising=False)
    monkeypatch.setenv("DOMAINS_PATH", "/legacy/domains")

    assert DagsterSettings().domains_path == "/legacy/domains"
