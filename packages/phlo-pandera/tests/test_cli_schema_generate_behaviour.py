"""Behaviour tests for `phlo schema generate`: inference from a local DLT sample,
table selection, and the dry-run, write, overwrite and update output modes."""

from __future__ import annotations

import ast
import itertools
import sys
from datetime import UTC, date, datetime
from decimal import Decimal
from pathlib import Path
from types import ModuleType, SimpleNamespace

import dlt
import pytest
from click.testing import CliRunner
from hypothesis import given, settings
from hypothesis import strategies as st

from phlo_pandera import cli_schema_codegen

MODULE = "phlo_schema_generate_sources"


@pytest.fixture
def sources(tmp_path, monkeypatch):
    """Register an importable module of source callables and authorise writes."""
    module = ModuleType(MODULE)
    monkeypatch.setitem(sys.modules, MODULE, module)
    monkeypatch.chdir(tmp_path)
    authorizations: list[str] = []
    monkeypatch.setattr(
        cli_schema_codegen,
        "enforce_surface_mutation_authorization",
        lambda surface, adapter: authorizations.append(surface),
    )
    module.authorizations = authorizations
    return module


def _ingestion(table_name: str | None = None, unique_key: str | None = None):
    """Attach the table config @phlo_ingestion would attach to a source function."""

    def wrap(fn):
        if table_name is not None:
            fn._phlo_table_config = SimpleNamespace(
                table_name=table_name, unique_key=unique_key, group_name="tests"
            )
        return fn

    return wrap


def _generate(*args: str):
    return CliRunner().invoke(cli_schema_codegen.generate, list(args))


def _import_generated(code: str) -> ModuleType:
    """Import generated source as a module so Pandera can resolve its annotations."""
    module = ModuleType("phlo_generated_schema")
    sys.modules[module.__name__] = module
    try:
        exec(compile(code, "<generated>", "exec"), module.__dict__)
        for value in vars(module).values():
            if isinstance(value, type) and hasattr(value, "to_schema"):
                value.to_schema()
    finally:
        del sys.modules[module.__name__]
    return module


def _schema_class(code: str, class_name: str):
    return getattr(_import_generated(code), class_name)


def _fields(code: str, class_name: str) -> dict[str, tuple[str, bool]]:
    schema_class = _schema_class(code, class_name)
    columns = schema_class.to_schema().columns
    return {
        name: (schema_class.__annotations__[name], column.nullable)
        for name, column in columns.items()
    }


def test_dry_run_prints_an_importable_schema_with_inferred_types(sources) -> None:
    @_ingestion(table_name="user_events", unique_key="id")
    def user_events(partition_date: str):
        return [
            {
                "id": 1,
                "kind": "push",
                "score": 1.5,
                "active": True,
                "amount": Decimal("1.25"),
                "day": date(2026, 1, 1),
                "created_at": datetime(2026, 1, 1, tzinfo=UTC),
            },
            {"id": 2, "kind": None, "score": 2.0, "active": False},
        ]

    sources.user_events = user_events

    result = _generate("--from", f"{MODULE}:user_events", "--domain", "github", "--dry-run")

    assert result.exit_code == 0, result.output
    assert ast.get_docstring(ast.parse(result.output)).startswith("Pandera schemas for github")
    assert _fields(result.output, "RawUserEvents") == {
        "id": ("int", False),
        "kind": ("str | None", True),
        "score": ("float | None", True),
        "active": ("bool | None", True),
        "amount": ("Decimal | None", True),
        "day": ("date | None", True),
        "created_at": ("datetime | None", True),
    }
    assert _schema_class(result.output, "RawUserEvents").to_schema().columns["id"].unique
    assert sources.authorizations == []
    assert not Path("workflows").exists()


def _stub_dlt_table(
    monkeypatch: pytest.MonkeyPatch, table: str, columns: dict[str, dict[str, object]]
) -> None:
    """Bypass DLT pipeline disk I/O for tests covering CLI options and file output modes."""

    def fake_infer(
        dlt_obj,
        *,
        from_ref: str,
        domain: str,
        table_name: str | None,
        default_table_name: str,
        max_records: int,
    ) -> tuple[str, dict[str, object]]:
        # Materialise iterable so source side-effects (like recording partition_date) still run.
        if not isinstance(dlt_obj, (list, tuple)):
            list(itertools.islice(iter(dlt_obj), max_records))
        return table_name or table or default_table_name, columns

    monkeypatch.setattr(cli_schema_codegen, "_infer_dlt_table", fake_infer)


def test_partition_date_and_class_name_options_reach_the_source_and_output(
    sources, monkeypatch
) -> None:
    seen: list[str] = []

    @_ingestion(table_name="orders")
    def orders(partition_date: str):
        seen.append(partition_date)
        return [{"order_id": 1}]

    sources.orders = orders
    _stub_dlt_table(monkeypatch, "orders", {"order_id": {"data_type": "bigint", "nullable": True}})

    result = _generate(
        "--from",
        f"{MODULE}:orders",
        "--domain",
        "shop",
        "--partition-date",
        "2026-02-03",
        "--class",
        "OrdersSchema",
        "--dry-run",
    )

    assert result.exit_code == 0, result.output
    assert seen == ["2026-02-03"]
    assert _fields(result.output, "OrdersSchema") == {"order_id": ("int | None", True)}


def test_partition_date_defaults_to_today(sources, monkeypatch) -> None:
    seen: list[str] = []

    def rows(partition_date: str):
        seen.append(partition_date)
        return [{"id": 1}]

    sources.rows = rows
    _stub_dlt_table(monkeypatch, "data", {"id": {"data_type": "bigint", "nullable": True}})

    result = _generate("--from", f"{MODULE}:rows", "--domain", "shop", "--dry-run")

    assert result.exit_code == 0, result.output
    assert seen == [datetime.now(UTC).date().isoformat()]


def test_plain_iterables_use_the_table_option_or_data_as_the_table_name(sources) -> None:
    def rows(partition_date: str):
        return [{"id": 1}]

    sources.rows = rows

    default = _generate("--from", f"{MODULE}:rows", "--domain", "shop", "--dry-run")
    named = _generate(
        "--from", f"{MODULE}:rows", "--domain", "shop", "--table", "line_items", "--dry-run"
    )

    assert default.exit_code == 0, default.output
    assert _fields(default.output, "RawData") == {"id": ("int | None", True)}
    assert named.exit_code == 0, named.output
    assert _fields(named.output, "RawLineItems") == {"id": ("int | None", True)}


def test_max_records_bounds_how_much_of_a_generator_is_read(sources) -> None:
    pulled = itertools.count()

    def endless(partition_date: str):
        while True:
            yield {"id": next(pulled)}

    sources.endless = endless

    result = _generate(
        "--from", f"{MODULE}:endless", "--domain", "shop", "--max-records", "3", "--dry-run"
    )

    assert result.exit_code == 0, result.output
    assert next(pulled) == 3


def test_dlt_resources_are_limited_to_max_records(sources) -> None:
    pulled = itertools.count()

    def resource(partition_date: str):
        @dlt.resource(name="events")
        def events():
            while True:
                yield {"event_id": next(pulled)}

        return events()

    sources.resource = resource

    result = _generate(
        "--from", f"{MODULE}:resource", "--domain", "shop", "--max-records", "2", "--dry-run"
    )

    assert result.exit_code == 0, result.output
    assert _fields(result.output, "RawEvents") == {"event_id": ("int | None", True)}
    assert next(pulled) == 2


def _two_table_source(partition_date: str):
    @dlt.source(name="shop")
    def shop():
        @dlt.resource(name="customers")
        def customers():
            yield from ({"customer_id": i} for i in range(10))

        @dlt.resource(name="invoices")
        def invoices():
            yield {"invoice_id": 1, "total": 9.5}

        return customers, invoices

    return shop()


def test_dlt_sources_with_several_tables_require_a_table_choice(sources) -> None:
    sources.shop = _two_table_source

    result = _generate("--from", f"{MODULE}:shop", "--domain", "shop", "--dry-run")

    assert result.exit_code != 0
    assert "Multiple DLT tables inferred" in result.output
    assert "Candidates: customers, invoices" in result.output


def test_table_option_selects_one_table_of_a_dlt_source(sources) -> None:
    sources.shop = _two_table_source

    result = _generate(
        "--from", f"{MODULE}:shop", "--domain", "shop", "--table", "invoices", "--dry-run"
    )

    assert result.exit_code == 0, result.output
    assert _fields(result.output, "RawInvoices") == {
        "invoice_id": ("int | None", True),
        "total": ("float | None", True),
    }


def test_unknown_table_lists_available_tables(sources) -> None:
    sources.shop = _two_table_source

    result = _generate(
        "--from", f"{MODULE}:shop", "--domain", "shop", "--table", "refunds", "--dry-run"
    )

    assert result.exit_code != 0
    assert "Table not found in inferred schema: refunds" in result.output
    assert "Available: customers, invoices" in result.output


@pytest.fixture
def orders_source(sources, monkeypatch):
    @_ingestion(table_name="orders", unique_key="order_id")
    def orders(partition_date: str):
        return [{"order_id": 1, "status": "new"}]

    sources.orders = orders
    _stub_dlt_table(
        monkeypatch,
        "orders",
        {
            "order_id": {"data_type": "bigint", "nullable": True},
            "status": {"data_type": "text", "nullable": True},
        },
    )
    return sources


def test_writes_a_new_module_at_the_default_path_after_authorising(orders_source) -> None:
    result = _generate("--from", f"{MODULE}:orders", "--domain", "OnlineShop")

    out_file = Path("workflows/schemas/online_shop.py")
    assert result.exit_code == 0, result.output
    assert orders_source.authorizations == ["schema.generate"]
    assert _fields(out_file.read_text(), "RawOrders") == {
        "order_id": ("int", False),
        "status": ("str | None", True),
    }


def test_out_option_sets_the_output_path(orders_source) -> None:
    result = _generate(
        "--from", f"{MODULE}:orders", "--domain", "shop", "--out", "custom/schemas.py"
    )

    assert result.exit_code == 0, result.output
    assert "RawOrders" in _class_names(Path("custom/schemas.py"))


def _class_names(path: Path) -> list[str]:
    return [
        node.name for node in ast.parse(path.read_text()).body if isinstance(node, ast.ClassDef)
    ]


def test_refuses_to_replace_an_existing_module_without_a_mode(orders_source) -> None:
    out_file = Path("workflows/schemas/shop.py")
    out_file.parent.mkdir(parents=True)
    out_file.write_text("existing = True\n")

    result = _generate("--from", f"{MODULE}:orders", "--domain", "shop")

    assert result.exit_code != 0
    assert "Refusing to overwrite existing file" in result.output
    assert out_file.read_text() == "existing = True\n"


def test_overwrite_replaces_an_existing_module(orders_source) -> None:
    out_file = Path("workflows/schemas/shop.py")
    out_file.parent.mkdir(parents=True)
    out_file.write_text("class Legacy:\n    pass\n")

    result = _generate("--from", f"{MODULE}:orders", "--domain", "shop", "--overwrite")

    assert result.exit_code == 0, result.output
    assert _class_names(out_file) == ["RawOrders"]


def test_update_and_overwrite_are_mutually_exclusive(orders_source) -> None:
    result = _generate("--from", f"{MODULE}:orders", "--domain", "shop", "--update", "--overwrite")

    assert result.exit_code != 0
    assert "Use only one of --update or --overwrite" in result.output
    assert not Path("workflows/schemas/shop.py").exists()


def test_update_replaces_the_class_and_keeps_the_rest_of_the_module(orders_source) -> None:
    out_file = Path("workflows/schemas/shop.py")
    out_file.parent.mkdir(parents=True)
    out_file.write_text(
        '"""Shop schemas."""\n\n'
        "from phlo_pandera.schemas import PhloSchema\n\n\n"
        "class RawCustomers(PhloSchema):\n    customer_id: int\n\n\n"
        "class RawOrders(PhloSchema):\n    order_id: str\n"
    )

    result = _generate("--from", f"{MODULE}:orders", "--domain", "shop", "--update")

    assert result.exit_code == 0, result.output
    content = out_file.read_text()
    assert _class_names(out_file) == ["RawCustomers", "RawOrders"]
    assert ast.get_docstring(ast.parse(content)) == "Shop schemas."
    assert _fields(content, "RawOrders") == {
        "order_id": ("int", False),
        "status": ("str | None", True),
    }


def test_update_appends_a_missing_class(orders_source) -> None:
    out_file = Path("workflows/schemas/shop.py")
    out_file.parent.mkdir(parents=True)
    out_file.write_text("existing = True")

    result = _generate("--from", f"{MODULE}:orders", "--domain", "shop", "--update")

    assert result.exit_code == 0, result.output
    module = _import_generated(out_file.read_text())
    assert module.existing is True
    assert set(module.RawOrders.to_schema().columns) == {"order_id", "status"}


def test_rejects_sources_without_a_partition_date_parameter(sources) -> None:
    sources.bad = lambda: [{"id": 1}]

    result = _generate("--from", f"{MODULE}:bad", "--domain", "shop", "--dry-run")

    assert result.exit_code != 0
    assert "expected (partition_date: str)" in result.output


@pytest.mark.parametrize(
    "existing",
    [
        "class RawOrders:\n    order_id: str\n",
        '"""Shop."""\n\nfrom __future__ import annotations\n\nfrom pandera.pandas import Field\n',
    ],
)
def test_update_imports_the_types_the_class_needs(sources, monkeypatch, existing: str) -> None:
    @_ingestion(table_name="orders", unique_key="order_id")
    def orders(partition_date: str):
        return [{"order_id": 1, "at": datetime(2025, 1, 1, tzinfo=UTC), "price": Decimal("1.5")}]

    sources.orders = orders
    _stub_dlt_table(
        monkeypatch,
        "orders",
        {
            "order_id": {"data_type": "bigint", "nullable": True},
            "at": {"data_type": "timestamp", "nullable": True},
            "price": {"data_type": "decimal", "nullable": True},
        },
    )
    out_file = Path("workflows/schemas/shop.py")
    out_file.parent.mkdir(parents=True)
    out_file.write_text(existing)

    result = _generate("--from", f"{MODULE}:orders", "--domain", "shop", "--update")

    assert result.exit_code == 0, result.output
    module = _import_generated(out_file.read_text())
    assert set(module.RawOrders.to_schema().columns) == {"order_id", "at", "price"}


def test_a_file_of_the_project_is_found(tmp_path, monkeypatch):
    (tmp_path / "loads_of_this_project.py").write_text("def orders(partition_date):\n    ...\n")
    monkeypatch.chdir(tmp_path)
    # As for the installed command, the project's folder is not on the path.
    monkeypatch.setattr(sys, "path", [entry for entry in sys.path if entry])

    found = cli_schema_codegen._import_object("loads_of_this_project:orders")

    assert found.__name__ == "orders"


def test_a_module_that_does_not_exist_is_named(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    with pytest.raises(cli_schema_codegen.click.ClickException, match="no module workflows.nope"):
        cli_schema_codegen._import_object("workflows.nope:orders")


_COL_NAME = st.from_regex(r"[a-z][a-z0-9_]{0,12}", fullmatch=True).filter(
    lambda name: name not in {"class", "def", "from", "import", "return", "pass", "type", "config"}
)
_DLT_TYPE = st.sampled_from(["bigint", "text", "double", "bool", "decimal", "date", "timestamp"])


@settings(max_examples=30, deadline=None)
@given(
    columns=st.dictionaries(
        keys=_COL_NAME,
        values=st.fixed_dictionaries({"data_type": _DLT_TYPE, "nullable": st.booleans()}),
        min_size=1,
        max_size=6,
    ),
    pick_unique=st.booleans(),
)
def test_inferred_columns_skip_metadata_and_preserve_unique_key_contract(
    columns: dict[str, dict[str, object]], pick_unique: bool
) -> None:
    with_meta = {
        **columns,
        "_dlt_load_id": {"data_type": "text", "nullable": False},
        "_phlo_partition_date": {"data_type": "date", "nullable": False},
    }
    unique_key = sorted(columns)[0] if pick_unique else None

    inferred, imports = cli_schema_codegen._infer_columns(with_meta, unique_key)

    names = [col["name"] for col in inferred]
    assert names == sorted(columns)
    assert all(not name.startswith(("_dlt_", "_phlo_")) for name in names)
    for col in inferred:
        if col["name"] == unique_key:
            assert col["nullable"] is False
            assert not col["annotation"].endswith("| None")
        else:
            expected_nullable = bool(columns[col["name"]]["nullable"])
            assert col["nullable"] is expected_nullable
            assert col["annotation"].endswith("| None") is expected_nullable
    if any(columns[name]["data_type"] == "decimal" for name in columns):
        assert "from decimal import Decimal" in imports
