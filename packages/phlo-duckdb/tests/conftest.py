"""A DuckDB file standing in for the table store, so tests need no other plugin."""

from __future__ import annotations

import threading
from collections.abc import Iterator
from pathlib import Path

import duckdb
import pytest
from phlo.capabilities.interfaces import EngineAttachment

from phlo_duckdb import engine, read_only, ready
from phlo_duckdb.settings import DuckDBSettings


@pytest.fixture(autouse=True)
def _none_ready(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """No test leaves a DuckDB, or the start of one, to the next."""
    kept: dict = {}
    monkeypatch.setattr(ready, "_ready", kept)
    monkeypatch.setattr(ready, "_asked", set())
    yield
    for thread in threading.enumerate():
        if thread.name == "duckdb-ready":
            thread.join()
    for conns in kept.values():
        for conn in conns:
            conn.close()


@pytest.fixture
def attachment(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> EngineAttachment:
    path = tmp_path / "lake.duckdb"
    with duckdb.connect(str(path)) as conn:
        conn.execute("CREATE SCHEMA raw")
        conn.execute("CREATE TABLE raw.events (id INTEGER, name VARCHAR, score DOUBLE)")
        conn.execute("INSERT INTO raw.events VALUES (1, 'a', 1.5), (2, 'b', 'NaN'), (3, 'c', 3.0)")

    def fake_attachment(
        *, read_only: bool, runtime: object = None, ref: str | None = None
    ) -> EngineAttachment:
        return EngineAttachment(
            alias="lake",
            path=str(path.with_name(f"{ref}.duckdb") if ref else path),
            options={"read_only": read_only},
            extensions=(),
        )

    settings = DuckDBSettings(duckdb_extension_directory=str(tmp_path / "ext"))
    monkeypatch.setattr(engine, "get_settings", lambda: settings)
    monkeypatch.setattr(engine, "table_store_attachment", fake_attachment)
    monkeypatch.setattr(read_only, "table_store_attachment", fake_attachment)
    monkeypatch.setattr(read_only, "get_default_environment_ref", lambda: ("dev", "main"))
    return fake_attachment(read_only=False)
