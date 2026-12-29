"""Tables exported from phlo.yaml, without a pipeline."""

from datetime import date, datetime
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace
from uuid import UUID

import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from phlo.capabilities import (
    AssetSpec,
    ExportDestinationSpec,
    PublishTargetSpec,
    QueryEngineSpec,
    QueryRows,
)
from phlo.capabilities.export_destinations import DeliveryReceipt, ExportTarget
from phlo.capabilities.registry import (
    clear_capabilities,
    get_capability_registry,
    register_capability,
)
from phlo.capabilities.runtime import RuntimeRouting
from phlo.capabilities.specs import RunSpec
from phlo.config.secrets import MissingSecretError
from phlo.exceptions import PhloConfigError
from phlo.export_delivery import ExportsConfigError
from phlo.exports import resolve_export_manifest
from phlo.table_exports import (
    _array,
    _sorted,
    _write_csv,
    file_destinations,
    register_table_exports,
)

ROWS = [
    (date(2025, 3, 2), "Leeds", Decimal("7.50")),
    (date(2025, 3, 1), None, Decimal("12.00")),
    (date(2025, 3, 1), "Bath, Avon", Decimal("3.00")),
]


class Engine:
    """Answers like a query engine, and keeps what it was asked."""

    def __init__(self, ref=None, asked=None):
        self.ref = ref
        self.asked = [] if asked is None else asked

    def for_ref(self, ref):
        return Engine(ref, self.asked)

    def is_nan(self, expression):
        return expression

    def query(self, sql):
        self.asked.append((self.ref, sql))
        rows = [] if sql.endswith("LIMIT 0") else ROWS
        return QueryRows(["sold_on", "city", "revenue"], ["DATE", "VARCHAR", "DECIMAL(18,2)"], rows)


class Place:
    def __init__(self, scheme, loads_tables=None):
        self.scheme = scheme
        if loads_tables is not None:
            self.loads_tables = loads_tables

    def match(self, url):
        return 10 if url.startswith(self.scheme) else 0


@pytest.fixture
def engine():
    registry = get_capability_registry()
    families = ("asset", "query_engine", "export_destination", "publish_target")
    previous = {family: registry.list(family) for family in families}
    for family in families:
        clear_capabilities(family)
    engine = Engine()
    register_capability("query_engine", QueryEngineSpec(name="lab", provider=engine))
    register_capability("export_destination", ExportDestinationSpec("files", Place("file:")))
    register_capability("export_destination", ExportDestinationSpec("db", Place("db:", True)))
    yield engine
    for family, specs in previous.items():
        clear_capabilities(family)
        for spec in specs:
            register_capability(family, spec)


class Own:
    """The project's own database, which knows its address."""

    resource, target_system, default_schema = None, "own", "marts"

    def export_target(self, name):
        return ExportTarget(name, "db://here", options={"schema": "marts"})


def exported(root, text):
    (root / "phlo.yaml").write_text("name: shop\n" + text, encoding="utf-8")
    register_table_exports(root)
    return {spec.key: spec for spec in get_capability_registry().list("asset")}


def run(spec, **routing):
    runtime = SimpleNamespace(
        routing=RuntimeRouting(run_id="run-1", **routing), resources={}, tags={}, partition_key=None
    )
    return list(spec.run.fn(runtime))


def file_of(root, name):
    (artifact,) = resolve_export_manifest(root / ".phlo/exports", name).artifacts
    return Path(artifact.uri)


def test_a_table_becomes_a_csv_file_in_a_fixed_order(tmp_path, engine):
    specs = exported(tmp_path, "exports: {tables: {sales: gold.daily_sales}}\n")

    run(specs["sales"], ref="try-1")

    path = file_of(tmp_path, "sales")
    assert path.name == "daily_sales.csv"
    assert path.read_text(encoding="utf-8").splitlines() == [
        "sold_on,city,revenue",
        '2025-03-01,"Bath, Avon",3.00',
        "2025-03-01,,12.00",
        "2025-03-02,Leeds,7.50",
    ]
    assert {ref for ref, _ in engine.asked} == {"try-1"}


def test_it_runs_after_what_writes_the_table_on_the_projects_schedule(
    tmp_path, engine, monkeypatch
):
    register_capability(
        "asset",
        AssetSpec(
            key="daily_sales",
            group="gold",
            description=None,
            metadata={"phlo/relation": "gold.daily_sales"},
            run=RunSpec(fn=lambda _: []),
        ),
    )
    monkeypatch.chdir(tmp_path)
    specs = exported(
        tmp_path,
        'schedules: {cron: "0 6 * * *"}\n'
        "exports:\n  tables:\n    sales: gold.daily_sales\n"
        "    by_hand: {table: gold.daily_sales, cron: never}\n",
    )

    assert specs["sales"].deps == ["daily_sales"]
    assert specs["sales"].run.cron == "0 6 * * *"
    assert specs["by_hand"].run.cron is None


def test_access_policies_apply(tmp_path, engine, monkeypatch):
    monkeypatch.chdir(tmp_path)
    specs = exported(
        tmp_path,
        "access_policies:\n"
        "  - {table: gold.daily_sales, users: [ana], column_masks: {city: \"'***'\"}}\n"
        "exports: {tables: {sales: {table: gold.daily_sales, columns: [sold_on, city]}}}\n",
    )

    run(specs["sales"])

    assert engine.asked == [
        (None, """SELECT "sold_on", '***' AS "city" FROM "gold"."daily_sales\"""")
    ]


@pytest.mark.parametrize(
    ("to", "suffix"), [("db", "parquet"), ("folder", "csv"), ("[db, folder]", "csv")]
)
def test_only_a_database_gets_parquet(tmp_path, engine, to, suffix):
    specs = exported(
        tmp_path,
        "exports:\n"
        '  destinations: {db: "db://host/x", folder: "file:///srv"}\n'
        f"  tables: {{sales: {{table: gold.daily_sales, to: {to}}}}}\n",
    )

    assert specs["sales"].metadata["phlo/export_outputs"] == {"sales": f"daily_sales.{suffix}"}


def test_a_database_takes_no_file_as_it_is(tmp_path, engine):
    (tmp_path / "phlo.yaml").write_text("name: shop\n", encoding="utf-8")
    assert file_destinations(tmp_path) == []

    exported(
        tmp_path,
        'exports:\n  destinations: {db: "db://host/x", folder: "file:///srv", away: "s3://b/in"}\n',
    )
    assert file_destinations(tmp_path) == ["away", "folder"]


def test_parquet_keeps_the_column_types(tmp_path, engine):
    specs = exported(
        tmp_path, "exports: {tables: {sales: {table: gold.daily_sales, file: sales.parquet}}}\n"
    )

    run(specs["sales"])

    table = pq.read_table(file_of(tmp_path, "sales"))
    assert table.schema.types == [pa.date32(), pa.string(), pa.decimal128(18, 2)]
    assert table.num_rows == 3


@pytest.mark.parametrize(
    ("type_name", "value", "expected"),
    [
        ("Nullable(Int64)", 4, pa.int64()),
        ("timestamp(6)", datetime.fromisoformat("2025-01-01T00:00"), pa.timestamp("us")),
        ("decimal(12, 3)", Decimal("1.5"), pa.decimal128(12, 3)),
        ("uuid", UUID(int=7), pa.string()),
        ("mystery", True, pa.bool_()),
        ("mystery", None, pa.string()),
    ],
)
def test_types_do_not_depend_on_the_rows(type_name, value, expected):
    assert _array([value, None], type_name).type == expected


def test_a_name_the_project_already_uses_is_refused(tmp_path, engine):
    register_capability("asset", AssetSpec(key="sales", group="gold", description=None))

    with pytest.raises(PhloConfigError, match="already has an asset called sales"):
        exported(tmp_path, "exports: {tables: {sales: gold.daily_sales}}\n")


@pytest.mark.parametrize(
    ("entry", "problem"),
    [
        ("{table: gold.daily_sales, to: nowhere}", "exports.destinations has no 'nowhere'"),
        ("{table: gold.daily_sales, file: sales.xlsx}", "file"),
        ("{table: gold.daily_sales, cron: every day}", "cron"),
        ("daily_sales", "table"),
    ],
)
def test_a_wrong_entry_is_refused(tmp_path, engine, entry, problem):
    with pytest.raises(Exception, match=problem):
        exported(tmp_path, f"exports: {{tables: {{sales: {entry}}}}}\n")


def test_a_list_of_timestamps_is_a_list():
    moment = datetime.fromisoformat("2025-03-01T12:00:00")
    assert _array([[moment], None], "TIMESTAMP[]").to_pylist() == [[moment], None]


def test_csv_values_are_what_other_programs_read(tmp_path):
    """Python's own spelling of a list, a dict or a boolean means nothing elsewhere."""
    row = (
        [1, "é"],
        {"a": None},
        True,
        b"\x01\xff",
        datetime.fromisoformat("2025-03-01T12:00:00"),
        None,
    )
    names = ["list", "map", "flag", "raw", "at", "none"]
    _write_csv(tmp_path / "a.csv", QueryRows(names, ["x"] * 6, [row]))
    assert (tmp_path / "a.csv").read_text(encoding="utf-8").splitlines()[1] == (
        '"[1, ""é""]","{""a"": null}",true,01ff,2025-03-01 12:00:00,'
    )


def test_a_csv_writes_decimals_with_all_their_digits(tmp_path):
    """Python writes the zero of a decimal column as 0E-9."""
    row = (Decimal("0E-9"), Decimal("1E-8"), [Decimal("0E-9")])
    _write_csv(tmp_path / "a.csv", QueryRows(["a", "b", "c"], ["x"] * 3, [row]))
    assert (tmp_path / "a.csv").read_text(encoding="utf-8").splitlines()[1] == (
        '0.000000000,0.00000001,"[""0.000000000""]"'
    )


def test_not_a_number_does_not_change_the_order():
    """NaN is neither more nor less than a number, so sorting it as one keeps the input's order."""
    rows = [(2.0,), (float("nan"),), (None,), (1.0,), (3.0,)]
    assert [str(row[0]) for row in _sorted(rows)] == ["1.0", "2.0", "3.0", "nan", "None"]
    assert repr(_sorted(rows[::-1])) == repr(_sorted(rows))


def test_the_projects_own_database_needs_no_destination(tmp_path, engine, monkeypatch):
    delivered = []
    place = Place("db:", True)
    place.check = lambda target: None
    place.deliver = lambda target, delivery: (
        delivered.append((target.url, delivery.files[0].path)) or DeliveryReceipt("db")
    )
    clear_capabilities("export_destination")
    register_capability("export_destination", ExportDestinationSpec("db", place))
    register_capability("publish_target", PublishTargetSpec("own", Own()))
    monkeypatch.setenv("PHLO_PROJECT_PATH", str(tmp_path))

    text = "exports: {tables: {sales: {table: gold.daily_sales, to: own}}}\n"
    run(exported(tmp_path, text)["sales"])

    assert delivered == [("db://here", "daily_sales.parquet")]


def test_a_destination_of_the_same_name_wins(tmp_path, engine):
    register_capability("publish_target", PublishTargetSpec("own", Own()))
    text = """exports:
  destinations: {own: "file:///srv"}
  tables: {sales: {table: gold.daily_sales, to: own}}
"""
    outputs = exported(tmp_path, text)["sales"].metadata["phlo/export_outputs"]
    assert outputs == {"sales": "daily_sales.csv"}


def test_a_database_without_a_password_says_what_to_do(tmp_path, engine, monkeypatch):
    class Locked(Own):
        def export_target(self, name):
            raise MissingSecretError("OWN_PASSWORD")

    register_capability("publish_target", PublishTargetSpec("own", Locked()))
    monkeypatch.setenv("PHLO_PROJECT_PATH", str(tmp_path))
    text = "exports: {tables: {sales: {table: gold.daily_sales, to: own}}}\n"
    with pytest.raises(ExportsConfigError, match="OWN_PASSWORD is not set"):
        run(exported(tmp_path, text)["sales"])
    assert not (tmp_path / ".phlo/exports/sales/runs").exists()
