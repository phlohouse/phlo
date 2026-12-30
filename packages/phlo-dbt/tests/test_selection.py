"""A dbt selector for one node selects that node alone, checked with dbt itself."""

from __future__ import annotations

import json
import shutil
import subprocess
from typing import TYPE_CHECKING

import pytest

from phlo_dbt.selection import node_selectors
from phlo_dbt.translator import DbtSpecTranslator

if TYPE_CHECKING:
    from pathlib import Path


def _node(name: str, *folders: str, **more: object) -> dict[str, object]:
    path = "/".join(("models", *folders, f"{name}.sql"))
    return {"name": name, "fqn": ["shop", *folders, name], "original_file_path": path, **more}


def test_a_plain_name_is_kept_where_it_names_one_node() -> None:
    nodes = {"a": _node("orders"), "b": _node("customers", "marts")}

    assert node_selectors(nodes, nodes) == ["orders", "customers"]


def test_versions_of_a_model_are_assets_of_their_own() -> None:
    translator = DbtSpecTranslator()
    keys = [
        translator.get_asset_key({"resource_type": "model", "name": "dim", "version": version})
        for version in (1, 2)
    ]

    assert keys == ["dim_v1", "dim_v2"]


@pytest.mark.integration
def test_dbt_selects_only_the_node_that_was_chosen(tmp_path: Path) -> None:
    pytest.importorskip("dbt.adapters.duckdb")
    dbt = shutil.which("dbt")
    if dbt is None:
        # reason: This disposable integration test requires the optional dbt CLI.
        pytest.skip("dbt CLI is not installed")
    (tmp_path / "dbt_project.yml").write_text("name: shop\nprofile: shop\nversion: '1.0'\n")
    (tmp_path / "profiles.yml").write_text(
        "shop:\n  target: dev\n  outputs:\n    dev:\n      type: duckdb\n      path: ':memory:'\n"
    )
    folder = tmp_path / "models" / "orders"
    folder.mkdir(parents=True)
    for name in ("orders", "order_ids", "dim_v1", "dim_v2"):
        (folder / f"{name}.sql").write_text("select 1 as id")
    (tmp_path / "models" / "shop.sql").write_text("select 1 as id")
    (folder / "models.yml").write_text(
        "models:\n  - name: dim\n    latest_version: 2\n    versions: [{v: 1}, {v: 2}]\n"
    )

    def run(*args: str) -> str:
        command = [dbt, "--quiet", *args, "--profiles-dir", "."]
        result = subprocess.run(command, cwd=tmp_path, capture_output=True, text=True)
        assert result.returncode == 0, result.stdout + result.stderr
        return result.stdout

    run("parse")
    nodes = json.loads((tmp_path / "target" / "manifest.json").read_text())["nodes"]
    for wanted in ("model.shop.orders", "model.shop.shop", "model.shop.dim.v1"):
        listed = run(
            "ls",
            "--output",
            "json",
            "--output-keys",
            "unique_id",
            "--select",
            *node_selectors(nodes, {wanted: nodes[wanted]}),
        )
        assert [json.loads(line)["unique_id"] for line in listed.splitlines()] == [wanted]
