"""Every option of an asset decorator changes the asset that it registers.

An option that is accepted and then ignored looks like it works. Each case here
registers an asset without the option and with it, and compares everything the
two assets hold: their fields, and the values that their run function uses.
"""

from __future__ import annotations

import dataclasses
import inspect
from collections.abc import Callable, Mapping
from datetime import timedelta
from types import FunctionType, ModuleType
from typing import Any

import pandera.pandas as pa
import phlo_dlt.decorator as dlt_loads
import phlo_files.decorator as file_loads
import phlo_sling.decorator as sling_loads
import pyarrow
import pytest

import phlo.exports as exports
from phlo.capabilities import clear_capabilities
from phlo.capabilities.registry import get_capability_registry
from phlo.capabilities.specs import WatchSpec
from phlo.contracts import SLA
from phlo.exceptions import PhloConfigError


class Row(pa.DataFrameModel):
    id: int
    day: str


class WiderRow(Row):
    note: str


def _values(value: Any, seen: tuple[int, ...] = ()) -> Any:
    """Return what a value holds, without memory addresses, so two can be compared."""
    if id(value) in seen or isinstance(value, ModuleType):
        return "..."
    seen = (*seen, id(value))
    if isinstance(value, FunctionType):
        cells = zip(value.__code__.co_freevars, value.__closure__ or (), strict=True)
        return {name: _values(_content(cell), seen) for name, cell in cells} | {
            "function": value.__qualname__,
            "defaults": _values(value.__defaults__, seen),
        }
    if isinstance(value, type):
        return value.__qualname__
    if dataclasses.is_dataclass(value):
        return {
            field.name: _values(getattr(value, field.name), seen)
            for field in dataclasses.fields(value)
        }
    if isinstance(value, Mapping):
        return {str(key): _values(item, seen) for key, item in value.items()}
    if isinstance(value, (list, tuple, set, frozenset)):
        return [_values(item, seen) for item in value]
    if hasattr(value, "__dict__"):
        return {"class": type(value).__qualname__, **_values(vars(value), seen)}
    return repr(value)


def _content(cell: Any) -> Any:
    try:
        return cell.cell_contents
    except ValueError:  # The function has not been assigned yet.
        return None


SCHEDULING = {
    "cron": "0 5 * * *",
    "freshness_hours": (3, 7),
    "max_runtime_seconds": 1234,
    "max_retries": 9,
    "retry_delay_seconds": 77,
    "owner": "sales",
    "consumers": ["finance"],
    "sla": SLA(freshness_hours=5),
}


def _register_sling(**options: Any) -> Any:
    sling_loads.clear_sling_assets()
    arguments = {
        "stream_name": "public.users",
        "table_name": "users",
        "source_conn": "SHOP",
        "group": "crm",
        "primary_key": "id",
        "update_key": "changed_at",
        **options,
    }

    @sling_loads.phlo_sling_replication(**arguments)
    def users(runtime: Any) -> None:
        return None

    return sling_loads.get_sling_assets()


SLING = {
    "stream_name": "public.people",
    "table_name": "people",
    "source_conn": "OTHER",
    "group": "people",
    "target_conn": "WAREHOUSE",
    "mode": "full-refresh",
    "primary_key": "key",
    "update_key": "updated_at",
    "object": "staging.users",
    "select": ["id"],
    "where": "id > 5",
    "source_options": {"limit": 5},
    "target_options": {"add_new_columns": False},
    "on_schema_change": "freeze",
    "retention": {"column": "updated_at", "keep": "30d"},
    "pii": {"email": "hash"},
    "change_tracking": True,
    "approve": True,
    **SCHEDULING,
}


def _register_sling_group(**options: Any) -> Any:
    sling_loads.clear_sling_assets()

    @sling_loads.phlo_sling_assets(**{"group": "crm", **options})
    def many() -> list[Any]:
        return [
            sling_loads.SlingReplication(
                stream_name="public.users",
                table_name="users",
                source_conn="SHOP",
                update_key="changed_at",
            )
        ]

    return sling_loads.get_sling_assets()


def _register_files(**options: Any) -> Any:
    file_loads.clear_file_assets()
    arguments = {"name": "inbox", "location": "s3://inbox/in", **options}

    @file_loads.files(**arguments)
    def inbox(*_: Any) -> None:
        return None

    return file_loads.get_file_assets()


FILES = {
    "name": "letters",
    "location": "s3://letters/in",
    "include": ["*.pdf"],
    "exclude": ["*.tmp"],
    "credentials": {"key": "INBOX_KEY"},
    "options": {"client_kwargs": {"region_name": "eu-west-1"}},
    "parsers": {"*.log": "text"},
    "group": "documents",
    "watch": timedelta(minutes=7),
    "max_file_bytes": 5,
    "max_parts_per_file": 6,
    "namespace": "papers",
    "layer": "silver",
    "pii": {"text": "redact"},
    "retention": {"column": "extracted_at", "keep": "30d"},
    "approve": True,
    "capabilities": {"table_store": "iceberg"},
    "engine": "dlt",
    **SCHEDULING,
}


def _register_dlt(**options: Any) -> Any:
    dlt_loads.clear_ingestion_assets()
    arguments = {
        "table_name": "users",
        "unique_key": "id",
        "group": "crm",
        "validation_schema": Row,
        **options,
    }

    @dlt_loads.phlo_ingestion(**arguments)
    def users(partition_date: str) -> list[Any]:
        return []

    return dlt_loads.get_ingestion_assets()


def _register_export(**options: Any) -> Any:
    clear_capabilities("asset")
    arguments = {"name": "report", "destination": "out", "outputs": {"a": "a.csv"}, **options}

    @exports.export(**arguments)
    def report(context: Any) -> None:
        return None

    return get_capability_registry().list("asset")


EXPORT = {
    "name": "summary",
    "destination": "elsewhere",
    "outputs": {"b": "b.csv"},
    "depends_on": ["dlt_users"],
    "reads": ["raw.users"],
    "group": "reports",
    "resources": ["trino"],
    "max_retries": 4,
    "retry_delay_seconds": 77,
    "deliver_to": ["partner"],
    "cron": "0 5 * * *",
    "watch": WatchSpec(fn=lambda: None, interval_seconds=90),
    "metadata": {"for": "finance"},
}


def _clean(frame: Any) -> None:
    return None


DLT = {
    "table_name": "people",
    "unique_key": "day",
    "group": "people",
    "validation_schema": WiderRow,
    "table_schema": pyarrow.schema([("id", pyarrow.int64())]),
    "partition_spec": [("day", "day")],
    "validate": False,
    "strict_validation": False,
    "merge_strategy": "append",
    "merge_config": {"deduplication_method": "first"},
    "add_metadata_columns": False,
    "partitioned": False,
    "quality_checks": [_clean],
    "layer": "silver",
    "schema_policy": "additive",
    "on_schema_change": "freeze",
    "retention": {"column": "day", "keep": "30d"},
    "pii": {"id": "hash"},
    "change_tracking": True,
    "rejected_rows": True,
    "approve": True,
    "capabilities": {"table_store": "iceberg"},
    "validation_mode": "sample",
    "validation_batch_size": 5,
    "validation_sample_size": 6,
    "required_write_ref": "staging",
    "required_actor": "loader",
    "namespace": "crm",
    "asset_key": "crm_users",
    "interval_column": "day",
    "interval_lookback": timedelta(hours=3),
    "allow_empty": False,
    **SCHEDULING,
}

DECORATORS: dict[str, tuple[Callable[..., Any], Callable[..., Any], dict[str, Any]]] = {
    "dlt": (dlt_loads.phlo_ingestion, _register_dlt, DLT),
    "sling": (sling_loads.phlo_sling_replication, _register_sling, SLING),
    "sling group": (
        sling_loads.phlo_sling_assets,
        _register_sling_group,
        {"group": "people", **SCHEDULING},
    ),
    "files": (file_loads.files, _register_files, FILES),
    "export": (exports.export, _register_export, EXPORT),
}
# What an option needs beside it, given to both assets.
NEEDS = {("dlt", "interval_lookback"): {"interval_column": "day"}}
# Where one engine is installed, naming it changes nothing: see its own test.
SAME_WHEN_NAMED = {("files", "engine")}
CASES = [
    (name, option, value)
    for name, (_, _, options) in DECORATORS.items()
    for option, value in options.items()
    if (name, option) not in SAME_WHEN_NAMED
]


@pytest.fixture(autouse=True)
def _clean_registries():
    yield
    sling_loads.clear_sling_assets()
    file_loads.clear_file_assets()
    dlt_loads.clear_ingestion_assets()
    clear_capabilities("asset")


@pytest.mark.parametrize("name", DECORATORS)
def test_every_option_has_a_case(name: str) -> None:
    decorator, _, options = DECORATORS[name]

    assert set(inspect.signature(decorator).parameters) == set(options)


@pytest.mark.parametrize(("name", "option", "value"), CASES)
def test_an_option_changes_what_is_registered(name: str, option: str, value: Any) -> None:
    _, register, _ = DECORATORS[name]

    needed = NEEDS.get((name, option), {})
    assert _values(register(**needed, **{option: value})) != _values(register(**needed))


def test_files_refuses_an_engine_that_is_not_installed() -> None:
    with pytest.raises(PhloConfigError, match="missing"):
        _register_files(engine="missing")


@pytest.mark.parametrize("name", DECORATORS)
def test_the_same_options_register_the_same_asset(name: str) -> None:
    _, register, _ = DECORATORS[name]

    assert _values(register()) == _values(register())
