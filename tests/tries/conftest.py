"""A lake, engine and orchestrator known to tries only by what they declare."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

import duckdb
import pytest

from phlo.capabilities import CapabilitySupport, TableStoreSpec, register_capability
from phlo.capabilities.interfaces import PrivateRunAsset, PrivateRunResult, QueryRows
from phlo.capabilities.registry import get_capability_registry
from phlo.capabilities.specs import AssetSpec, QueryEngineSpec

if TYPE_CHECKING:
    from collections.abc import Callable, Iterator, Sequence
    from pathlib import Path

LIVE = "main"


def model(key: str, *deps: str, unique_key: Sequence[str] = (), private: bool = True) -> AssetSpec:
    """A model as a provider plugin would register it."""
    return AssetSpec(
        key=key,
        group=None,
        description=None,
        tags={"phlo/private_run": "supported"} if private else {},
        metadata={
            "phlo/relation": f"live.raw.{key}",
            **({"phlo/unique_key": list(unique_key)} if unique_key else {}),
        },
        deps=list(deps),
    )


class Lake:
    """Table store and query engine in one: each ref is an in-memory catalogue."""

    def __init__(self) -> None:
        self.conn = duckdb.connect()
        self.refs: list[str] = []
        self.provisioned: set[str] = set()
        self._attach(LIVE)

    @staticmethod
    def catalog(ref: str) -> str:
        return f"cat_{ref}"

    def _attach(self, ref: str) -> None:
        self.conn.execute(f"ATTACH ':memory:' AS \"{self.catalog(ref)}\"")
        self.conn.execute(f'CREATE SCHEMA "{self.catalog(ref)}".raw')

    def build(self, ref: str, table: str, sql: str) -> None:
        """Build ``raw.<table>`` on ``ref``; ``{raw}`` in the SQL is that ref's schema."""
        raw = f'"{self.catalog(ref)}".raw'
        self.conn.execute(f"CREATE OR REPLACE TABLE {raw}.{table} AS {sql.format(raw=raw)}")

    # LakeCopyStore

    def create_lake_copy(self, ref: str, *, source: str) -> None:
        self._attach(ref)
        self.refs.append(ref)
        for (table,) in self.conn.execute(
            "SELECT table_name FROM duckdb_tables() WHERE database_name = ?",
            [self.catalog(source)],
        ).fetchall():
            self.build(ref, table, f'SELECT * FROM "{self.catalog(source)}".raw.{table}')

    def list_lake_copies(self) -> list[str]:
        return sorted(self.refs)

    def drop_lake_copy(self, ref: str) -> None:
        if ref in self.refs:
            self.conn.execute(f'DETACH "{self.catalog(ref)}"')
            self.refs.remove(ref)

    # Query engine

    def provision_ref_query_catalog(self, ref: str) -> str:
        self.provisioned.add(ref)
        return self.catalog(ref)

    def drop_ref_query_catalog(self, ref: str) -> None:
        self.provisioned.discard(ref)

    def query(self, sql: str) -> QueryRows:
        found = self.conn.execute(sql)
        columns = [str(item[0]) for item in found.description]
        return QueryRows(columns, [str(item[1]) for item in found.description], found.fetchall())

    def is_nan(self, expression: str) -> str:
        return f"isnan({expression})"

    def relation_columns(self, catalog: str, schema: str, table: str) -> list[tuple[str, str]]:
        return self.conn.execute(
            "SELECT column_name, data_type FROM duckdb_columns() WHERE database_name = ? "
            "AND schema_name = ? AND table_name = ? ORDER BY column_index",
            [catalog, schema, table],
        ).fetchall()


class Orchestrator:
    """Runs a model by calling the build a test registered for it."""

    def __init__(self, lake: Lake) -> None:
        self.lake = lake
        self.builds: dict[str, str | Callable[[str], PrivateRunAsset]] = {}
        self.runs: list[tuple[list[str], str, str | None]] = []

    def run_privately(
        self, assets: Sequence[str], *, ref: str, partition: str | None = None
    ) -> PrivateRunResult:
        self.runs.append((list(assets), ref, partition))
        outcomes = []
        for key in assets:
            build = self.builds[key]
            if callable(build):
                outcomes.append(build(ref))
                continue
            self.lake.build(ref, key, build)
            outcomes.append(PrivateRunAsset(key, "success", 0.1))
        return PrivateRunResult(run_id="run-1", partition=partition, assets=tuple(outcomes))


@pytest.fixture
def lake() -> Lake:
    return Lake()


@pytest.fixture
def orchestrator(lake: Lake) -> Orchestrator:
    return Orchestrator(lake)


@pytest.fixture
def project(
    tmp_path: Path, lake: Lake, orchestrator: Orchestrator, monkeypatch: pytest.MonkeyPatch
) -> Iterator[Path]:
    """A project whose table store, engine and orchestrator are the fakes."""
    (tmp_path / "phlo.yaml").write_text("format_version: 2\nname: lake\n", encoding="utf-8")
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("PHLO_PROJECT_PATH", str(tmp_path))
    monkeypatch.setattr(
        "phlo.orchestrators.selection.get_active_orchestrator", lambda: orchestrator
    )
    registry = get_capability_registry()
    store: Any = lake
    for kind in ("table_store", "query_engine"):
        registry.clear(kind)
    register_capability("table_store", TableStoreSpec("fake", store))
    register_capability(
        "query_engine",
        QueryEngineSpec("fake", store, support=CapabilitySupport(supports_refs=True)),
    )
    yield tmp_path
    for kind in ("table_store", "query_engine"):
        registry.clear(kind)
