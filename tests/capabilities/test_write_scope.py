"""Table writes inside an asset run know which asset, partition and run they belong to."""

from __future__ import annotations

from types import SimpleNamespace

from phlo.capabilities.specs import AssetSpec, RunSpec
from phlo.capabilities.write_scope import (
    TableWriteScope,
    current_table_write_scope,
    table_write_scope,
)
from phlo.orchestrators.execution import run_asset_function


def test_scope_is_set_only_inside_the_block() -> None:
    assert current_table_write_scope() is None
    with table_write_scope(asset_key="dlt_events", partition_key="", run_id="r1") as scope:
        assert current_table_write_scope() == scope
        assert scope.as_dict() == {"asset_key": "dlt_events", "run_id": "r1"}
    assert current_table_write_scope() is None


def test_run_asset_function_scopes_the_asset_run() -> None:
    seen: list[TableWriteScope | None] = []

    def body(runtime: object) -> list[str]:
        seen.append(current_table_write_scope())
        return ["done"]

    spec = AssetSpec(key="dlt_events", group=None, description=None, run=RunSpec(fn=body))
    runtime = SimpleNamespace(partition_key="2026-11-01", run_id="run-7")
    assert run_asset_function(spec, runtime) == ["done"]  # type: ignore[arg-type]  # reason: stub runtime
    assert seen == [
        TableWriteScope(asset_key="dlt_events", partition_key="2026-11-01", run_id="run-7")
    ]
    assert current_table_write_scope() is None
