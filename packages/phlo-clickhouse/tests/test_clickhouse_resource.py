"""Tests for ClickHouse resource.

Pins resource defaults and override handling plus the query-engine support
flags, including that snapshots are not supported for ClickHouse.
"""

import re
from types import SimpleNamespace
from unittest.mock import MagicMock

import pyarrow as pa
import pytest
from phlo.capabilities.interfaces import ArrowSchemaTableStore

from phlo_clickhouse.resource import CLICKHOUSE_QUERY_ENGINE_SUPPORT, ClickHouseResource


def test_clickhouse_resource_defaults():
    """Validate ClickHouse resource default values."""

    resource = ClickHouseResource()

    assert resource.host is None
    assert resource.port is None
    assert resource.user is None
    assert resource.password is None
    assert resource.database is None
    assert resource.secure is None


def test_clickhouse_resource_with_overrides(monkeypatch):
    """Validate explicit connection fields win over configured defaults."""
    captured: dict[str, object] = {}

    def fake_client(**kwargs):
        captured.update(kwargs)
        return SimpleNamespace(close=lambda: None)

    monkeypatch.setattr("phlo_clickhouse.resource.clickhouse_connect.get_client", fake_client)
    monkeypatch.setattr(
        "phlo_clickhouse.resource.get_clickhouse_settings",
        lambda: SimpleNamespace(
            clickhouse_host="settings-host",
            clickhouse_http_port=1,
            clickhouse_user="settings-user",
            clickhouse_password="settings-password",
            clickhouse_db="settings-db",
            clickhouse_secure=False,
        ),
    )

    resource = ClickHouseResource(
        host="my-clickhouse",
        port=9000,
        user="admin",
        password="secret",
        database="mydb",
        secure=True,
    )
    resource.get_client()

    assert captured == {
        "host": "my-clickhouse",
        "port": 9000,
        "username": "admin",
        "password": "secret",
        "database": "mydb",
        "secure": True,
    }


def test_clickhouse_query_engine_support():
    """Validate ClickHouse query engine support flags."""

    assert CLICKHOUSE_QUERY_ENGINE_SUPPORT.supports_snapshots is False
    assert CLICKHOUSE_QUERY_ENGINE_SUPPORT.supports_time_travel is False


def _recording_resource():
    """Build a resource whose client records DDL and insert targets."""
    resource = ClickHouseResource()
    client = MagicMock()
    client.command.return_value = None
    client.query.return_value = SimpleNamespace(column_names=[], column_types=[], result_rows=[])
    resource.get_client = lambda: client  # type: ignore[method-assign]
    return resource, client


class FakeEvaluation:
    def __init__(self, passed, severity=None, blocking=None):
        self.passed = passed
        if severity is not None:
            self.severity = severity
        if blocking is not None:
            self.blocking = blocking


def testescaped_name_splits_namespace():
    """Namespace-qualified names select their database; bare names default."""
    from phlo_clickhouse.settings import get_settings

    resource = ClickHouseResource()

    database, table = resource.escaped_name("raw.platform_events")
    assert database == "`raw`"
    assert table == "`platform_events`"

    database, table = resource.escaped_name("events")
    assert database == f"`{get_settings().clickhouse_db}`"
    assert table == "`events`"


def test_ensure_table_creates_namespace_database_and_table(monkeypatch):
    """DDL creates the namespace database on demand and qualifies the table."""
    import pyarrow as pa

    resource, client = _recording_resource()
    monkeypatch.setattr(
        "phlo_clickhouse.settings.get_settings",
        lambda: SimpleNamespace(clickhouse_db="default"),
    )
    client.query.return_value.result_rows = [
        ("event_id", "String", ""),
        ("latency_ms", "Nullable(Int64)", ""),
    ]
    schema = pa.schema(
        [pa.field("event_id", pa.string(), nullable=False), ("latency_ms", pa.int64())]
    )

    resource.ensure_table(table_name="raw.platform_events", schema=schema)

    statements = [call.args[0] for call in client.command.call_args_list]
    assert any("CREATE DATABASE IF NOT EXISTS `raw`" in sql for sql in statements)
    create = next(sql for sql in statements if "CREATE TABLE" in sql)
    assert "CREATE TABLE IF NOT EXISTS `raw`.`platform_events`" in create
    assert "`event_id` String" in create
    assert "`latency_ms` Nullable(Int64)" in create
    assert not any(sql.startswith("ALTER") for sql in statements)


def test_schema_from_validation_schema_returns_arrow_with_metadata():
    """The converter returns an arrow schema including traceability columns."""
    from pandera.pandas import DataFrameModel

    resource = ClickHouseResource()

    class TenantSchema(DataFrameModel):
        tenant_id: str
        tier: str

    schema = resource.schema_from_validation_schema(TenantSchema)
    assert isinstance(schema, pa.Schema)
    assert schema.names[:2] == ["tenant_id", "tier"]
    assert "_phlo_row_id" in schema.names
    assert "_dlt_load_id" in schema.names


@pytest.mark.parametrize("relation,first_id", [("events", 7), ("analytics.events", 41)])
def test_query_preview_preserves_columns_and_lookahead(relation, first_id):
    resource, client = _recording_resource()

    def query(sql):
        database = re.search(r"FROM `([^`]+)`", sql).group(1)
        start = {"raw": 7, "analytics": 41}[database]
        return SimpleNamespace(
            column_names=["id", "name"],
            column_types=["Int64", "String"],
            result_rows=[(start, "first"), (start + 4, "second"), (start + 11, "third")],
        )

    client.query.side_effect = query
    page = resource.preview(relation, schema="raw", limit=2, offset=4)
    assert page.columns == ["id", "name"]
    assert page.column_types == ["Int64", "String"]
    assert page.rows == [{"id": first_id, "name": "first"}, {"id": first_id + 4, "name": "second"}]
    assert page.has_more is True


def test_clickhouse_describes_a_session_other_tools_open(monkeypatch):
    """External SQL tools (phlo-transform) open ClickHouse from this session alone."""
    from phlo.capabilities.interfaces import SessionQueryEngine

    monkeypatch.setattr(
        "phlo_clickhouse.resource.get_clickhouse_settings",
        lambda: SimpleNamespace(
            clickhouse_host="clickhouse",
            clickhouse_http_port=8123,
            clickhouse_user="phlo",
            clickhouse_password="ch-secret",
            clickhouse_db="analytics",
            clickhouse_secure=False,
        ),
    )

    resource = ClickHouseResource()
    session = resource.engine_session()

    assert isinstance(resource, SessionQueryEngine)
    assert session.dialect == "clickhouse"
    assert session.endpoint == "http://clickhouse:8123"
    assert (session.user, session.password) == ("phlo", "ch-secret")
    assert session.catalog is None
    assert dict(session.options) == {"database": "analytics"}
    assert ClickHouseResource(secure=True).engine_session().endpoint.startswith("https://")


def test_observe_table_state_tells_absent_from_unreadable():
    """A missing table is absent; a refused question is an error, not an absence."""
    resource, client = _recording_resource()
    client.command.return_value = 0
    assert resource.observe_table_state(table_name="raw.events").state == "absent"
    client.command.assert_called_once_with("EXISTS TABLE `raw`.`events`")

    client.command.return_value = 1
    client.query.return_value.result_rows = [("id", "Int64", "", "")]
    observed = resource.observe_table_state(table_name="raw.events", override_ref="main")
    assert observed.state == "present"
    assert observed.schema_hash

    client.command.side_effect = RuntimeError("Not enough privileges")
    with pytest.raises(RuntimeError, match="privileges"):
        resource.observe_table_state(table_name="raw.events")


def test_dbt_connects_to_clickhouse_without_trino_settings() -> None:
    connection = {
        "user": "svc",
        "password": "secret",
        "host": "ch",
        "port": 8123,
        "schema": "marts",
        "threads": 2,
    }
    assert ClickHouseResource().dbt_connection_output(**connection) == {
        "type": "clickhouse",
        **connection,
    }


def test_there_is_no_session_on_a_private_copy() -> None:
    from phlo.exceptions import PhloConfigError

    with pytest.raises(PhloConfigError, match="no private copies"):
        ClickHouseResource().engine_session(ref="try-orders-1")


def test_clickhouse_resource_creates_tables_from_an_arrow_schema():
    schema = pa.schema([("id", pa.string())])

    assert isinstance(ClickHouseResource(), ArrowSchemaTableStore)
    assert ClickHouseResource().schema_from_arrow(schema) is schema
