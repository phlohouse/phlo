"""Tests for what a deploy asks of Dagster."""

from __future__ import annotations

import json

import pytest
from dagster import AssetKey, DagsterInstance, DagsterRunStatus, Definitions, asset

from phlo_dagster import code_deploy


def test_only_runs_in_progress_are_named(monkeypatch, capsys):
    with DagsterInstance.ephemeral() as instance:
        monkeypatch.setattr(DagsterInstance, "get", staticmethod(lambda: instance))

        def run(status: DagsterRunStatus, *assets: str) -> str:
            return instance.create_run_for_job(
                _definitions().resolve_implicit_global_asset_job_def(),
                status=status,
                asset_selection=frozenset(AssetKey(name) for name in assets),
            ).run_id

        run(DagsterRunStatus.NOT_STARTED, "orders")
        run(DagsterRunStatus.SUCCESS, "orders")
        going = run(DagsterRunStatus.STARTED, "orders")
        assert code_deploy.main(["running"]) == 0
    assert json.loads(capsys.readouterr().out.splitlines()[-1]) == {
        "running": [f"orders (run {going[:8]})"]
    }


def _definitions() -> Definitions:
    @asset
    def orders() -> None:
        """An asset."""

    return Definitions(assets=[orders])


@pytest.mark.parametrize("works", [True, False])
def test_loading_counts_the_assets_or_says_what_is_wrong(monkeypatch, capsys, works):
    def build() -> Definitions:
        if works:
            return _definitions()
        raise RuntimeError("two assets are named orders")

    monkeypatch.setattr("phlo_dagster.framework.definitions.build_definitions", build)
    assert code_deploy.main(["load"]) == 0
    said = json.loads(capsys.readouterr().out.splitlines()[-1])
    assert said == ({"assets": 1} if works else {"error": "two assets are named orders"})
