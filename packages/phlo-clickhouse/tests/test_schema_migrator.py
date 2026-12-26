"""``phlo migrate schema`` for ClickHouse: which statements a plan becomes."""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any

import pytest
from phlo.capabilities.specs import FieldSpec, NormalizedSchema
from phlo.schema_migration.planning import SchemaMigrationInstructions

from phlo_clickhouse.resource import ClickHouseResource
from phlo_clickhouse.schema_migrator import ClickHouseSchemaMigrator

WAIT = " SETTINGS alter_sync = 2, mutations_sync = 2"


class Server(ClickHouseResource):
    """A resource that answers from a list of columns and notes what it is told to do."""

    def __init__(self, columns: list[tuple[str, ...]] | None, *, matches: str = "never") -> None:
        super().__init__(database="default")
        self.described = columns
        self.matches = matches
        self.commands: list[str] = []

    def command(self, sql: str) -> Any:
        if sql.startswith("EXISTS"):
            return int(self.described is not None)
        self.commands.append(sql)
        return None

    def query(self, sql: str) -> Any:
        rows = [(*column, "", "")[:3] for column in self.described or []]
        return SimpleNamespace(rows=rows)

    def execute(self, sql: str, params: Any = None, schema: str | None = None) -> list[list[Any]]:
        return [[1]] if self.matches in sql else []


def _migrate(server: Server, *fields: FieldSpec, **renames: str) -> None:
    migrator = ClickHouseSchemaMigrator(server)
    plan = migrator.diff_schema(
        table_name="raw.orders",
        desired=NormalizedSchema(fields=list(fields)),
        instructions=SchemaMigrationInstructions(renames=renames),
    )
    migrator.apply_plan(plan=plan, approved=True)


def test_renames_go_first_and_a_column_changes_once() -> None:
    server = Server(
        [
            ("id", "Int32"),
            ("city", "LowCardinality(String)"),
            ("note", "String"),
            ("_dlt_id", "String"),
        ]
    )
    _migrate(
        server,
        FieldSpec("id", "int64"),
        FieldSpec("town", "string"),
        FieldSpec("day", "date"),
        city="town",
    )

    assert server.commands == [
        f"ALTER TABLE `raw`.`orders` RENAME COLUMN `city` TO `town`{WAIT}",
        "ALTER TABLE `raw`.`orders` ADD COLUMN `day` Nullable(Date32), DROP COLUMN `note`, "
        "MODIFY COLUMN `id` Nullable(Int64), "
        f"MODIFY COLUMN `town` LowCardinality(Nullable(String)){WAIT}",
    ]


def test_a_required_column_keeps_the_default_it_had_and_gets_no_other() -> None:
    server = Server([("a", "Nullable(Int64)", "DEFAULT"), ("b", "Nullable(DateTime64(6, 'UTC'))")])
    _migrate(
        server,
        FieldSpec("a", "int64", nullable=False),
        FieldSpec("b", "timestamptz", nullable=False),
    )

    assert server.commands == [
        "ALTER TABLE `raw`.`orders` MODIFY COLUMN `a` Int64, "
        "MODIFY COLUMN `b` DateTime64(6, 'UTC') "
        rf"DEFAULT defaultValueOfTypeName('DateTime64(6, \'UTC\')'){WAIT}",
        f"ALTER TABLE `raw`.`orders` MODIFY COLUMN `b` REMOVE DEFAULT{WAIT}",
    ]


@pytest.mark.parametrize(
    ("field", "matches", "message"),
    [
        (FieldSpec("id", "int32"), "never", "can't change from int64 to int32"),
        (FieldSpec("must", "string", nullable=False), "SELECT 1", "hold no value for must"),
        (FieldSpec("gap", "string", nullable=False), "isNull(`gap`)", "gap holds nulls"),
    ],
)
def test_a_change_that_does_not_fit_is_refused_first(
    field: FieldSpec, matches: str, message: str
) -> None:
    server = Server([("id", "Int64"), ("gap", "Nullable(String)")], matches=matches)

    with pytest.raises(ValueError, match=message):
        _migrate(server, field)
    assert server.commands == []


def test_bytes_and_decimals_are_compared_as_a_load_holds_them() -> None:
    server = Server([("blob", "Nullable(String)"), ("amount", "Nullable(Decimal(38, 9))")])
    _migrate(server, FieldSpec("blob", "binary"), FieldSpec("amount", "decimal(38,9)"))

    assert server.commands == []


def test_a_table_that_is_not_there_and_a_history_that_is_never_kept() -> None:
    with pytest.raises(LookupError, match="Table does not exist: raw.orders"):
        _migrate(Server(None))
    with pytest.raises(ValueError, match="keeps no versions"):
        ClickHouseSchemaMigrator(Server([])).get_schema_history(table_name="raw.orders")


def test_a_table_is_described_with_its_engine_and_keys(monkeypatch) -> None:
    server = Server([("id", "Int64"), ("town", "LowCardinality(Nullable(String))")])
    monkeypatch.setattr(server, "execute", lambda *_args: [["MergeTree", "toYYYYMM(day)", "id"]])

    details = server.describe_table(table_name="raw.orders")

    assert [(column.name, column.required) for column in details.columns] == [
        ("id", True),
        ("town", False),
    ]
    assert details.partitioning == (("toYYYYMM(day)", "identity"),)
    assert details.properties == {"engine": "MergeTree", "sorting key": "id"}
