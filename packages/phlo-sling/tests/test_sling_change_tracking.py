"""Sling replications with the shared ``change_tracking`` policy."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pyarrow as pa
import pyarrow.parquet as pq
import pytest
from phlo.capabilities.change_merge import ChangeMergePolicy
from phlo.exceptions import PhloConfigError
from phlo.logging import get_logger
from phlo_ducklake.resource import DuckLakeResource
from phlo_ducklake.settings import DuckLakeSettings

from phlo_sling.decorator import clear_sling_assets, get_sling_assets, phlo_sling_replication


class FakeSling:
    """Stands in for the Sling binary: writes ROWS as parquet to the requested target."""

    rows: list[dict[str, Any]] = []

    def __init__(self, **kwargs: Any) -> None:
        self.kwargs = kwargs

    def run(self) -> None:
        target = self.kwargs["tgt_object"].removeprefix("file://")
        pq.write_table(pa.Table.from_pylist(FakeSling.rows), Path(target))


@pytest.fixture
def lake(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> DuckLakeResource:
    import sling

    settings = DuckLakeSettings(_project_root=tmp_path)
    settings._lake_root = tmp_path
    settings.ducklake_extension_directory = str(Path.home() / ".duckdb" / "extensions")
    store = DuckLakeResource(settings)
    monkeypatch.setattr(sling, "Sling", FakeSling)
    monkeypatch.setattr("phlo_sling.connections.apply_sling_connection_env", lambda **_: None)
    monkeypatch.setattr("phlo_sling.staged.resolve_table_store", lambda runtime: store)
    clear_sling_assets()
    yield store
    clear_sling_assets()


def _register(**options: Any) -> Any:
    @phlo_sling_replication(
        stream_name="public.customers",
        table_name="customers",
        source_conn="PHLO_POSTGRES",
        group="raw",
        **{"mode": "full-refresh", "primary_key": "customer_id", **options},
    )
    def customers(runtime: Any) -> None:
        return None

    return get_sling_assets()[0]


def _run(spec: Any) -> dict[str, Any]:
    runtime = SimpleNamespace(
        run_id="r",
        partition_key="2026-12-01",
        tags={"phlo/ref": "main"},
        resources={},
        logger=get_logger("sling-change-tracking"),
    )
    (result,) = list(spec.run.fn(runtime))
    return dict(result.metadata)


def _rows(store: DuckLakeResource, sql: str) -> list[tuple[Any, ...]]:
    with store.connect(read_only=True) as conn:
        return conn.execute(sql).fetchall()


def test_options_are_checked_when_the_asset_is_declared() -> None:
    with pytest.raises(PhloConfigError, match="mode='full-refresh'"):
        _register(
            mode="incremental", update_key="customer_id", change_tracking={"soft_delete": True}
        )
    with pytest.raises(PhloConfigError, match="one"):
        _register(primary_key=["a", "b"], change_tracking=True)
    with pytest.raises(PhloConfigError, match="Unsupported change_tracking"):
        _register(change_tracking={"soft_deletes": True})


def test_full_refreshes_write_only_changes_and_soft_delete(lake: DuckLakeResource) -> None:
    spec = _register(change_tracking={"soft_delete": True, "current_view": True})
    assert (
        spec.metadata["change_tracking"]
        == ChangeMergePolicy(
            change_detection=True, soft_delete=True, current_view=True
        ).as_metadata()
    )

    FakeSling.rows = [
        {"customer_id": 1, "city": "London"},
        {"customer_id": 2, "city": "Leeds"},
    ]
    first = _run(spec)
    assert (first["rows_inserted"], first["rows_deleted"]) == (2, 0)
    snapshots = _rows(lake, "SELECT count(*) FROM lake.snapshots()")[0][0]

    assert _run(spec)["rows_unchanged"] == 2
    assert _rows(lake, "SELECT count(*) FROM lake.snapshots()")[0][0] == snapshots

    FakeSling.rows = [{"customer_id": 1, "city": "Bath"}]
    third = _run(spec)
    assert (third["rows_updated"], third["rows_deleted"]) == (1, 1)
    assert _rows(lake, "SELECT customer_id, city FROM lake.raw_current.customers") == [(1, "Bath")]
    assert _rows(
        lake, "SELECT customer_id FROM lake.raw.customers WHERE _phlo_deleted_at IS NOT NULL"
    ) == [(2,)]


def test_a_store_without_the_policy_is_refused_before_writing(
    lake: DuckLakeResource, monkeypatch: pytest.MonkeyPatch
) -> None:
    from phlo_iceberg.resource import IcebergResource

    monkeypatch.setattr("phlo_sling.staged.resolve_table_store", lambda runtime: IcebergResource())
    FakeSling.rows = [{"customer_id": 1, "city": "London"}]
    with pytest.raises(PhloConfigError, match="cannot do change_detection"):
        _run(_register(change_tracking=True))


def test_an_unscoped_soft_delete_with_a_where_clause_is_refused() -> None:
    with pytest.raises(PhloConfigError, match="outside where="):
        _register(where="region = 'EU'", change_tracking={"soft_delete": True})
    # A scope names what the filter narrows by, so it is allowed.
    _register(where="region = 'EU'", change_tracking={"soft_delete": {"scope": ["region"]}})


def test_a_run_override_that_narrows_an_unscoped_soft_delete_is_refused(
    lake: DuckLakeResource, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(FakeSling, "run", lambda self: pytest.fail("Sling must not run"))

    @phlo_sling_replication(
        stream_name="public.customers",
        table_name="customers",
        source_conn="PHLO_POSTGRES",
        group="raw",
        mode="full-refresh",
        primary_key="customer_id",
        change_tracking={"soft_delete": True},
    )
    def customers(runtime: Any) -> dict[str, str]:
        return {"where": "region = 'EU'"}

    with pytest.raises(PhloConfigError, match="outside where="):
        _run(get_sling_assets()[0])
