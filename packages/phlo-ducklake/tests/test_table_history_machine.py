"""Any order of loads, schema changes and rollbacks, against a model of the table.

Every command goes through phlo's table store. The model holds the rows as plain
Python values and decides from the documented schema policies what a load may do. A
refused command must leave the rows, the columns and the history as they were.
"""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field, replace
from itertools import count
from typing import TYPE_CHECKING, Any

import pyarrow as pa
import pyarrow.parquet as pq
import pytest
from hypothesis import Phase, settings
from hypothesis import strategies as st
from hypothesis.stateful import (
    RuleBasedStateMachine,
    initialize,
    invariant,
    precondition,
    rule,
    run_state_machine_as_test,
)
from phlo.capabilities.specs import FieldSpec, NormalizedSchema
from phlo.exceptions import PhloConfigError
from phlo.schema_migration.planning import SchemaMigrationInstructions

from phlo_ducklake.schema_migrator import DuckLakeSchemaMigrator

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

    from phlo_ducklake.resource import DuckLakeResource

KINDS = {"int32": pa.int32(), "int64": pa.int64(), "string": pa.string()}
SQL_KINDS = {"INTEGER": "int32", "BIGINT": "int64", "VARCHAR": "string"}
# What a column of one kind takes without losing anything.
FITS = {"int32": {"int32"}, "int64": {"int32", "int64"}, "string": {"string"}}
EXTRAS = ("note", "size", "shade")
POLICIES = ("strict", "additive", "drop_extra")


@dataclass(frozen=True)
class Column:
    number: int
    name: str
    kind: str


@dataclass
class Version:
    """The table at one moment: its columns, and each row's values by column number."""

    columns: list[Column]
    rows: list[dict[int, Any]] = field(default_factory=list)

    def named(self, name: str) -> Column | None:
        return next((column for column in self.columns if column.name == name), None)

    def contents(self) -> Counter[tuple[Any, ...]]:
        return Counter(tuple(row.get(c.number) for c in self.columns) for row in self.rows)


def _value(kind: str, seed: int) -> Any:
    return f"text {seed}" if kind == "string" else seed


class TableHistoryMachine(RuleBasedStateMachine):
    """Loads, migrates, deletes from and rolls back one table of a real DuckLake."""

    def __init__(self, store: DuckLakeResource, table: str, staged: Path) -> None:
        super().__init__()
        self.store = store
        self.table = table
        self.staged = staged
        self.migrator = DuckLakeSchemaMigrator(store)
        self.snapshot = 0
        self.numbers = 0
        self.versions: list[tuple[int, Version]] = []

    @property
    def now(self) -> Version:
        return self.versions[-1][1]

    def _column(self, name: str, kind: str) -> Column:
        self.numbers += 1
        return Column(self.numbers, name, kind)

    def _committed(self, version: Version) -> None:
        """The last command made exactly one snapshot, and the table is ``version`` now.

        DuckLake makes none for a command that changes nothing.
        """
        snapshots = self.store.list_snapshots(table_name=self.table, limit=100)
        assert len(snapshots) == len(self.versions) + 1
        self.snapshot = int(snapshots[0]["snapshot_id"])
        self.versions.append((self.snapshot, version))

    def _refused(self, command: Callable[[], Any], *errors: type[Exception]) -> None:
        with pytest.raises(errors or (ValueError, PhloConfigError)):
            command()

    @initialize()
    def create(self) -> None:
        schema = pa.schema(
            [pa.field("id", pa.int64(), nullable=False), pa.field("note", pa.string())]
        )
        self.store.ensure_table(table_name=self.table, schema=schema)
        self._committed(Version([self._column("id", "int64"), self._column("note", "string")]))

    @rule(data=st.data(), policy=st.sampled_from(POLICIES))
    def append(self, data: st.DataObject, policy: str) -> None:
        self._load("append", data, policy)

    @rule(data=st.data(), policy=st.sampled_from(POLICIES))
    def merge(self, data: st.DataObject, policy: str) -> None:
        self._load("merge", data, policy)

    @rule(data=st.data(), policy=st.sampled_from(POLICIES))
    def overwrite(self, data: st.DataObject, policy: str) -> None:
        self._load("overwrite", data, policy)

    def _batch(self, data: st.DataObject) -> tuple[dict[str, str], list[dict[str, Any]]]:
        """A staged file's columns and rows. Most fit the table, so that loads also succeed."""
        kinds = {"id": data.draw(st.sampled_from(["int64", "int32"]))}
        for name in data.draw(st.lists(st.sampled_from(EXTRAS), unique=True)):
            held = self.now.named(name)
            any_kind = held is None or data.draw(st.integers(0, 4)) == 4
            kinds[name] = data.draw(st.sampled_from(sorted(KINDS if any_kind else FITS[held.kind])))
        seeds = data.draw(st.lists(st.tuples(st.integers(1, 4), st.integers(0, 99)), max_size=4))
        return kinds, [
            {name: key if name == "id" else _value(kind, seed) for name, kind in kinds.items()}
            for key, seed in seeds
        ]

    def _load(self, mode: str, data: st.DataObject, policy: str) -> None:
        kinds, rows = self._batch(data)
        schema = pa.schema([(name, KINDS[kind]) for name, kind in kinds.items()])
        pq.write_table(pa.Table.from_pylist(rows, schema=schema), self.staged)

        def write() -> dict[str, int]:
            key = {"unique_key": "id"} if mode == "merge" else {}
            return getattr(self.store, f"{mode}_parquet")(
                table_name=self.table, data_path=self.staged, schema_policy=policy, **key
            )

        now = self.now
        extras = [name for name in kinds if now.named(name) is None]
        fits = all(
            kind in FITS[held.kind]
            for name, kind in kinds.items()
            if (held := now.named(name)) is not None
        )
        keys = [row["id"] for row in rows]
        twice = mode == "merge" and len(set(keys)) < len(keys)
        if not fits or twice or (extras and policy == "strict"):
            self._refused(write)
            return

        added = [self._column(name, kinds[name]) for name in extras] if policy == "additive" else []
        columns = [*now.columns, *added]
        held = {c.name: c.number for c in columns}
        incoming = [{held[n]: v for n, v in row.items() if n in held} for row in rows]
        number = held["id"]
        kept = {
            "append": now.rows,
            "merge": [row for row in now.rows if row[number] not in keys],
            "overwrite": [],
        }[mode]
        written = write()
        assert written == {
            "rows_inserted": len(rows),
            "rows_deleted": len(now.rows) - len(kept),
        }
        if added or rows or len(kept) < len(now.rows):
            self._committed(Version(columns, [*kept, *incoming]))

    @rule(key=st.integers(1, 4))
    def delete(self, key: int) -> None:
        now = self.now
        number = now.columns[0].number
        kept = [row for row in now.rows if row[number] != key]
        gone = len(now.rows) - len(kept)
        assert self.store.delete_rows(table_name=self.table, predicate=f"id = {key}") == {
            "rows_deleted": gone
        }
        if gone:
            self._committed(Version(now.columns, kept))

    @rule(
        kinds=st.dictionaries(st.sampled_from(EXTRAS), st.sampled_from(sorted(KINDS))),
        policy=st.sampled_from(POLICIES),
    )
    def declare(self, kinds: dict[str, str], policy: str) -> None:
        """Declaring the table again checks it, and never changes it."""
        schema = pa.schema([("id", pa.int64()), *((n, KINDS[k]) for n, k in kinds.items())])

        def ensure() -> Any:
            return self.store.ensure_table(
                table_name=self.table, schema=schema, schema_policy=policy
            )

        held = {name: self.now.named(name) for name in kinds}
        if any(c is not None and kinds[n] not in FITS[c.kind] for n, c in held.items()) or (
            policy == "strict" and None in held.values()
        ):
            self._refused(ensure, ValueError)
        else:
            assert ensure().names == [column.name for column in self.now.columns]

    @precondition(lambda self: len(self.now.columns) > 1)
    @rule(data=st.data())
    def migrate(self, data: st.DataObject) -> None:
        now = self.now
        free = [name for name in EXTRAS if now.named(name) is None]
        column = data.draw(st.sampled_from(now.columns[1:]))
        changed: list[Column | None] = [None, *(replace(column, name=name) for name in free)]
        if column.kind == "int32":
            changed.append(replace(column, kind="int64"))
        new = data.draw(st.sampled_from(changed))
        after = [new if held == column else held for held in now.columns]
        columns = [held for held in after if held is not None]
        renamed = new is not None and new.name != column.name
        plan = self.migrator.diff_schema(
            table_name=self.table,
            desired=NormalizedSchema(
                fields=[FieldSpec(c.name, c.kind, nullable=c.name != "id") for c in columns]
            ),
            instructions=SchemaMigrationInstructions(
                renames={column.name: new.name} if new is not None and renamed else {}
            ),
        )
        assert len(plan.changes) == 1
        self.migrator.apply_plan(plan=plan, approved=True)
        self._committed(Version(columns, now.rows))

    @rule(data=st.data())
    def roll_back(self, data: st.DataObject) -> None:
        snapshot, then = data.draw(st.sampled_from(self.versions))
        now = self.now

        def back() -> Any:
            return self.store.rollback_to_snapshot(table_name=self.table, snapshot_id=snapshot)

        numbers = {column.number for column in now.columns}
        free = {c.name: c for c in now.columns if c.number not in {o.number for o in then.columns}}
        into: dict[int, int] = {}
        returned: list[Column] = []
        for old in then.columns:
            other = free.get(old.name)
            if old.number in numbers:
                into[old.number] = old.number
            elif other is None and now.named(old.name) is not None:
                # A column of then that is still there was given this one's name.
                self._refused(back, PhloConfigError)
                return
            elif other is None:
                new = self._column(old.name, old.kind)
                returned.append(new)
                into[old.number] = new.number
            elif other.kind != old.kind:
                self._refused(back, PhloConfigError)
                return
            else:
                into[old.number] = other.number
        back()
        if returned or then.rows or now.rows:
            self._committed(
                Version(
                    [*now.columns, *returned],
                    # A row keeps the value of a column that was dropped, and nothing shows it.
                    [
                        {into[n]: value for n, value in row.items() if n in into}
                        for row in then.rows
                    ],
                )
            )

    @rule(data=st.data())
    def read_an_earlier_version(self, data: st.DataObject) -> None:
        snapshot, then = data.draw(st.sampled_from(self.versions))
        with self.store.connect(read_only=True) as conn:
            self._holds(conn, then, f"AT (VERSION => {snapshot})")

    def _holds(self, conn: Any, version: Version, at: str = "") -> None:
        found = conn.execute(f"SELECT * FROM {self.store.catalog_name}.{self.table} {at}")
        columns = [(name, SQL_KINDS[str(kind)]) for name, kind, *_ in found.description]
        assert columns == [(column.name, column.kind) for column in version.columns]
        assert Counter(found.fetchall()) == version.contents()

    @invariant()
    def the_table_is_what_was_loaded(self) -> None:
        if not self.versions:
            return
        with self.store.connect(read_only=True) as conn:
            self._holds(conn, self.now)
            # A refused command leaves no snapshot behind either.
            newest = f"SELECT max(snapshot_id) FROM {self.store.catalog_name}.snapshots()"
            assert conn.execute(newest).fetchall() == [(self.snapshot,)]


def test_any_order_of_loads_migrations_and_rollbacks_keeps_the_rows(
    store: DuckLakeResource, tmp_path: Path
) -> None:
    numbers = count(1)
    quick = settings.default.max_examples <= 100
    run_state_machine_as_test(
        lambda: TableHistoryMachine(
            store, f"raw.items_{next(numbers)}", tmp_path / "staged.parquet"
        ),
        # Each command writes to a lake, so Nightly's profile cannot have its thousand
        # examples, and a failing pull request does not wait for the shortest one.
        settings=settings(
            max_examples=3 if quick else 40,
            stateful_step_count=12 if quick else 20,
            phases=(Phase.generate,) if quick else (Phase.generate, Phase.shrink),
        ),
    )
