"""phlo follows columns through the SQL files that the engine lists."""

from __future__ import annotations

import os
from dataclasses import replace
from pathlib import Path

import pytest
from phlo.column_origins import Origin
from phlo.model_columns import followed

from phlo_transform import assets, model_queries
from phlo_transform.model_queries import queries_of
from phlo_transform.workspace import TransformWorkspace


def _written(workspace: TransformWorkspace, **files: str) -> None:
    (workspace.root / "transforms").mkdir(exist_ok=True)
    for name, sql in files.items():
        (workspace.root / f"transforms/{name}.sql").write_text(sql)


def test_a_model_is_followed_by_its_name_and_its_table(
    fake_workspace: TransformWorkspace,
) -> None:
    _written(
        fake_workspace,
        stg_orders="select id, buyer as customer from raw.orders",
        orders="select upper(customer) as who from analytics.stg_orders",
    )
    stg, orders = fake_workspace.models
    # Kept in another table than its name says, as with a further folder.
    moved = replace(fake_workspace, models=(replace(stg, target="lake.daily.stg_orders"), orders))
    first, second = map(followed, queries_of(moved, "duckdb"))

    assert (first.table, first.reads) == ("daily.stg_orders", ("raw.orders",))
    assert second.reads == ("daily.stg_orders",)
    assert first.made is not None
    assert first.made.columns["customer"] == {Origin("raw.orders", "buyer")}
    assert second.made is not None
    assert second.made.columns["who"] == {Origin("daily.stg_orders", "customer")}


def test_a_model_without_readable_sql_is_there_with_the_reason(
    fake_workspace: TransformWorkspace,
) -> None:
    _written(fake_workspace, orders="select from where")
    stg, orders = fake_workspace.models
    broken = replace(fake_workspace, models=(stg, replace(orders, problem="line 1: no columns")))
    first, second = map(followed, queries_of(broken))
    assert first.why == "its file cannot be read"
    assert second.why == "line 1: no columns"


def test_the_engine_is_asked_again_only_when_a_file_changed(
    fake_workspace: TransformWorkspace, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    _written(fake_workspace, stg_orders="select id from raw.orders", orders="select 1 as one")
    asked: list[int] = []

    def load(*_args) -> TransformWorkspace:
        asked.append(1)
        return fake_workspace

    monkeypatch.setattr(model_queries, "find_workspace", lambda *_args: fake_workspace.root)
    monkeypatch.setattr(model_queries, "load_workspace", load)
    folders = [fake_workspace.root / "transforms"]
    first = model_queries.model_queries(tmp_path, folders)
    assert model_queries.model_queries(tmp_path, folders) is first
    os.utime(folders[0] / "orders.sql", (1, 1))
    assert model_queries.model_queries(tmp_path, folders) is not first
    assert len(asked) == 2


def test_the_engine_hides_what_labels_hide_before_a_build(
    fake_workspace: TransformWorkspace, transform_settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    def refuse() -> None:
        raise RuntimeError("the rules come first")

    monkeypatch.setattr(assets, "follow_labels_before_build", refuse)
    monkeypatch.setattr(assets, "run_json", lambda *_a, **_k: pytest.fail("it was built"))
    model = fake_workspace.models[0]
    with pytest.raises(RuntimeError, match="the rules come first"):
        assets._run_models(fake_workspace, {model.name: model}, transform_settings, None)
