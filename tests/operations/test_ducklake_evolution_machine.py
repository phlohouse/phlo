"""Stateful Hypothesis machine for DuckLake table mutations, schema evolution, and time travel."""

from __future__ import annotations

import shutil
from pathlib import Path

from hypothesis import settings
from hypothesis import strategies as st
from hypothesis.stateful import (
    RuleBasedStateMachine,
    invariant,
    precondition,
    rule,
    run_state_machine_as_test,
)
from phlo_ducklake.connection import lake_connection
from phlo_ducklake.settings import DuckLakeSettings


def _lake_settings(root: Path) -> DuckLakeSettings:
    (root / "phlo.yaml").write_text("name: shop\ninfrastructure:\n  container_backend: none\n")
    cfg = DuckLakeSettings(_project_root=root)
    cfg._lake_root = root
    cfg.ducklake_extension_directory = str(Path.home() / ".duckdb" / "extensions")
    return cfg


class DuckLakeEvolutionMachine(RuleBasedStateMachine):
    """Drive real DuckLake inserts, updates, deletes, schema changes, and time-travel reads."""

    def __init__(self, root: Path) -> None:
        super().__init__()
        self.cfg = _lake_settings(root)
        self._conn_cm = lake_connection(self.cfg)
        self.conn = self._conn_cm.__enter__()
        self.conn.execute("CREATE SCHEMA lake.raw")
        self.conn.execute("CREATE TABLE lake.raw.items (id INTEGER, name VARCHAR)")
        self.columns: list[str] = ["id", "name"]
        # Model: id -> tuple of column values matching self.columns.
        self.rows: dict[int, list[object]] = {}
        # History: list of (snapshot_version, columns_at_version, sorted_rows_at_version).
        self.history: list[tuple[int, list[str], list[tuple[object, ...]]]] = []
        self._record_snapshot()

    def teardown(self) -> None:
        self._conn_cm.__exit__(None, None, None)

    def _current_version(self) -> int:
        row = self.conn.execute("SELECT max(snapshot_id) FROM lake.snapshots()").fetchone()
        assert row is not None and row[0] is not None
        return int(row[0])

    def _record_snapshot(self) -> None:
        ver = self._current_version()
        expected = sorted(tuple(values) for values in self.rows.values())
        self.history.append((ver, list(self.columns), expected))

    @rule(
        item_id=st.integers(min_value=1, max_value=20),
        name=st.text(alphabet="abcdefghij", min_size=1, max_size=8),
    )
    def insert_item(self, item_id: int, name: str) -> None:
        if item_id in self.rows:
            return
        extra_nulls = [None] * (len(self.columns) - 2)
        placeholders = ", ".join(["?"] * len(self.columns))
        self.conn.execute(
            f"INSERT INTO lake.raw.items VALUES ({placeholders})",
            [item_id, name, *extra_nulls],
        )
        self.rows[item_id] = [item_id, name, *extra_nulls]
        self._record_snapshot()

    @precondition(lambda self: bool(self.rows))
    @rule(
        data=st.data(),
        new_name=st.text(alphabet="klmnopqrst", min_size=1, max_size=8),
    )
    def update_item(self, data: st.DataObject, new_name: str) -> None:
        item_id = data.draw(st.sampled_from(sorted(self.rows)))
        self.conn.execute("UPDATE lake.raw.items SET name = ? WHERE id = ?", [new_name, item_id])
        self.rows[item_id][1] = new_name
        self._record_snapshot()

    @precondition(lambda self: bool(self.rows))
    @rule(data=st.data())
    def delete_item(self, data: st.DataObject) -> None:
        item_id = data.draw(st.sampled_from(sorted(self.rows)))
        self.conn.execute("DELETE FROM lake.raw.items WHERE id = ?", [item_id])
        del self.rows[item_id]
        self._record_snapshot()

    @precondition(lambda self: len(self.columns) < 5)
    @rule()
    def add_nullable_column(self) -> None:
        col = f"extra_{len(self.columns)}"
        self.conn.execute(f"ALTER TABLE lake.raw.items ADD COLUMN {col} INTEGER")
        self.columns.append(col)
        for values in self.rows.values():
            values.append(None)
        self._record_snapshot()

    @precondition(lambda self: len(self.history) >= 2)
    @rule(data=st.data())
    def time_travel_matches_historical_snapshot(self, data: st.DataObject) -> None:
        ver, _cols, expected = data.draw(st.sampled_from(self.history))
        actual = self.conn.execute(
            f"SELECT * FROM lake.raw.items AT (VERSION => {ver}) ORDER BY id"
        ).fetchall()
        assert actual == expected

    @invariant()
    def current_table_matches_model(self) -> None:
        actual = self.conn.execute("SELECT * FROM lake.raw.items ORDER BY id").fetchall()
        expected = sorted(tuple(values) for values in self.rows.values())
        assert actual == expected


def test_ducklake_evolution_and_time_travel_stateful_machine(tmp_path: Path) -> None:
    """Exercise arbitrary DuckLake DML, schema evolution, and time-travel reads."""
    run_number = 0

    def factory() -> DuckLakeEvolutionMachine:
        nonlocal run_number
        run_number += 1
        root = tmp_path / f"lake-{run_number}"
        if root.exists():
            shutil.rmtree(root)
        root.mkdir(parents=True)
        return DuckLakeEvolutionMachine(root)

    examples = (
        10 if settings.default.max_examples <= 100 else min(settings.default.max_examples, 100)
    )
    run_state_machine_as_test(
        factory,
        settings=settings(max_examples=examples, stateful_step_count=10),
    )
