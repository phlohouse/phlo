"""Contract tests for registering file-format tables with Trino.

A table format with no catalogue service (Delta Lake) is only queryable once
it is registered in the catalogue whose connector reads it. Registration
creates the schema, skips a table Trino already knows, tolerates a writer
that registered it first, and declines formats Trino has no catalogue for.
Registration is catalogue bookkeeping, so it works when main is protected.
"""

from unittest.mock import MagicMock

import pytest
from phlo.capabilities import FileTableRegistrar

from phlo_trino.resource import TrinoResource

LOCATION = "s3://lake/delta/raw/events"


def _resource(side_effect: list[object]) -> tuple[TrinoResource, MagicMock]:
    resource = TrinoResource()
    execute = MagicMock(side_effect=side_effect)
    resource._catalog_bookkeeping = execute
    return resource, execute


def test_trino_is_a_file_table_registrar() -> None:
    assert isinstance(TrinoResource(), FileTableRegistrar)


def test_new_table_is_registered_in_the_catalog_for_its_format() -> None:
    resource, execute = _resource([[], [], []])

    registered = resource.register_file_table(
        table_format="delta", table_name="raw.events", location=LOCATION
    )

    assert registered is True
    statements = [call.args[0] for call in execute.call_args_list]
    assert statements[0] == 'CREATE SCHEMA IF NOT EXISTS "delta"."raw"'
    assert execute.call_args_list[1].args[1] == ["raw", "events"]
    assert statements[2] == (
        "CALL \"delta\".system.register_table(schema_name => 'raw', "
        f"table_name => 'events', table_location => '{LOCATION}')"
    )


def test_known_table_is_not_registered_again() -> None:
    resource, execute = _resource([[], [(1,)]])

    assert resource.register_file_table(
        table_format="delta", table_name="raw.events", location=LOCATION
    )
    assert execute.call_count == 2


def test_a_concurrent_registration_is_not_an_error() -> None:
    resource, _ = _resource([[], [], RuntimeError("Table already exists: raw.events")])

    assert resource.register_file_table(
        table_format="delta", table_name="raw.events", location=LOCATION
    )


def test_a_failed_registration_is_raised() -> None:
    resource, _ = _resource([[], [], RuntimeError("location is not a Delta table")])

    with pytest.raises(RuntimeError, match="not a Delta table"):
        resource.register_file_table(
            table_format="delta", table_name="raw.events", location=LOCATION
        )


def test_unreadable_format_is_declined_without_a_query() -> None:
    resource, execute = _resource([])

    assert not resource.register_file_table(
        table_format="lance", table_name="raw.events", location=LOCATION
    )
    execute.assert_not_called()


@pytest.mark.parametrize("table_name", ["events", "raw.", ".events", "a.b.c"])
def test_table_name_must_be_namespace_and_table(table_name: str) -> None:
    resource, _ = _resource([])

    with pytest.raises(ValueError, match="namespace.table"):
        resource.register_file_table(table_format="delta", table_name=table_name, location=LOCATION)


def test_registration_works_when_main_is_protected(monkeypatch: pytest.MonkeyPatch) -> None:
    cursor = MagicMock()
    cursor.description = None
    connection = MagicMock()
    connection.cursor.return_value.__enter__.return_value = cursor
    monkeypatch.setattr("phlo_trino.resource.connect", MagicMock(return_value=connection))
    monkeypatch.setattr(
        "phlo_trino.sql_policy.get_operational_settings",
        lambda: MagicMock(protect_main=True),
    )

    assert TrinoResource().register_file_table(
        table_format="delta", table_name="raw.events", location=LOCATION
    )
    assert cursor.execute.call_count == 3
    connection.close.assert_called()
