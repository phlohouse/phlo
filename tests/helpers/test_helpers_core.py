"""Regression tests for core phlo helpers: schema normalization, SQL
building, connection URLs, partition comparison, SLA/freshness rules."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest

import phlo
from phlo.capabilities import FieldSpec, NormalizedSchema
from phlo.contracts import SLA
from phlo.exceptions import PhloConfigError
from phlo.helpers import (
    as_dbt_profile,
    as_sling_connection,
    as_sqlalchemy_url,
    branch_for_run,
    build_backfill_plan,
    classify_columns,
    compare_partitions,
    connection_from_url,
    expected_partitions,
    flatten_json_records,
    freshness_rule_from_sla,
    limit_sql,
    list_partition_files,
    maintenance_recommendations,
    normalized_schema,
    object_store_url,
    parse_table_name,
    partition_range,
    partition_scope,
    partition_where_clause,
    previous_partition,
    read_dataframe,
    reconcile_counts,
    redacted_url,
    render_partition_predicate,
    required_field_null_rules,
    resolve_watermark,
    row_checksum,
    stage_path_for_run,
    synthetic_key,
    table_exists,
    table_ref_sql,
    table_stats,
    unique_key_rule,
    validate_read_only_sql,
    validate_unique_key_rows,
    watermark_where_clause,
    where_and,
)
from phlo.helpers.io import query_scalar, resolve_query_engine
from phlo.helpers.tables import load_table_schema, merge_batch
from phlo.schema_migration.planning import plan_schema_migration


def test_connection_helpers_redact_and_render_profiles() -> None:
    conn = connection_from_url("postgresql://user:secret@localhost:5432/app", name="warehouse")

    assert conn.name == "warehouse"
    assert conn.redacted()["password"] == "<redacted>"
    assert redacted_url(conn.config["url"]) == "postgresql://user:<redacted>@localhost:5432/app"
    assert as_sqlalchemy_url(conn) == conn.config["url"]
    assert as_sling_connection(conn)["type"] == "postgresql"
    assert as_dbt_profile(conn)["outputs"]["dev"]["dbname"] == "app"


def test_partition_helpers_build_scopes_and_ranges() -> None:
    assert partition_range("2026-05-01", "2026-05-03") == [
        "2026-05-01",
        "2026-05-02",
        "2026-05-03",
    ]
    assert previous_partition("2026-05-03") == "2026-05-02"
    summary = expected_partitions(start="2026-05-01", end="2026-05-03", existing=["2026-05-02"])
    assert summary["missing"] == ["2026-05-01", "2026-05-03"]

    scope = partition_scope("2026-05-01", partition_column="ds")
    assert render_partition_predicate(scope) == "ds = '2026-05-01'"
    assert partition_where_clause(scope) == "WHERE ds = '2026-05-01'"


def test_sql_helpers_validate_read_only_queries() -> None:
    assert table_ref_sql("raw", "events") == "raw.events"
    assert where_and("a = 1", None, "b = 2") == "(a = 1) AND (b = 2)"
    assert limit_sql("SELECT * FROM raw.events", limit=10).endswith("LIMIT 10")
    assert validate_read_only_sql("SELECT 1;") == "SELECT 1"

    with pytest.raises(PhloConfigError):
        validate_read_only_sql("DROP TABLE raw.events")


@pytest.mark.parametrize(
    "sql",
    [
        "SELECT * FROM events WHERE action = 'update'",
        "SELECT 'it''s; DROP TABLE t' AS note",
        "SELECT 1 -- drop this later",
        "/* insert; */ SELECT 1",
        'SELECT "update", `delete` FROM events',
        "SELECT events.update FROM events",
        "SELECT truncate(1.25, 1)",
        "SELECT replace(name, 'a', 'b') AS comment FROM t",
        "SELECT * FROM paths WHERE path = 'C:\\'",
        "WITH x AS (SELECT 1) SELECT * FROM x",
        "(SELECT 1) UNION ALL (SELECT 2)",
        "VALUES (1), (2)",
        "FROM events SELECT id",
        "SHOW CREATE TABLE events",
        "DESCRIBE events",
        "EXPLAIN SELECT 1",
        "EXPLAIN ANALYZE SELECT 1",
        "EXPLAIN (ANALYZE, VERBOSE) (SELECT 1)",
        "EXPLAIN ANALYZE (SELECT count(*) FROM t)",
    ],
)
def test_read_only_sql_accepts_reads(sql: str) -> None:
    assert validate_read_only_sql(sql) == sql
    assert validate_read_only_sql(f"  {sql}\n;; -- done") == sql


@pytest.mark.parametrize(
    "sql",
    [
        "CALL system.sync_partition_metadata('raw', 'events', 'FULL')",
        "COPY events TO 'events.csv'",
        "ATTACH 'other.duckdb'",
        "DETACH other",
        "SET memory_limit = '1GB'",
        "INSTALL httpfs",
        "PRAGMA memory_limit='1GB'",
        "EXECUTE prepared",
        "OPTIMIZE TABLE events",
        "/* SELECT */ VACUUM",
        "INSERT INTO events VALUES (1)",
        "WITH x AS (SELECT 1) DELETE FROM events",
        "WITH x AS (DELETE FROM events RETURNING *) SELECT * FROM x",
        'WITH x AS (UPDATE "events" SET a = 1 RETURNING *) SELECT * FROM x',
        "SELECT * INTO copied FROM events",
        "EXPLAIN ANALYZE DELETE FROM events",
        "EXPLAIN ANALYZE CALL refresh()",
        "EXPLAIN (ANALYZE, VERBOSE) EXECUTE prepared",
        "SELECT 1; SELECT 2",
        "SELECT 1; DROP TABLE events",
        # ClickHouse and BigQuery end this string after \\', so the DROP is a statement.
        r"SELECT '\''; DROP TABLE events -- '",
        "",
        " ; ",
        "-- only a comment",
    ],
)
def test_read_only_sql_refuses_everything_else(sql: str) -> None:
    with pytest.raises(PhloConfigError):
        validate_read_only_sql(sql)


def test_limit_sql_survives_a_closing_comment() -> None:
    assert limit_sql("SELECT 1 -- note", limit=5) == "SELECT 1 -- note\nLIMIT 5"
    assert limit_sql("SELECT 1 -- limit 9", limit=5) == "SELECT 1 -- limit 9\nLIMIT 5"
    assert limit_sql("SELECT 1 LIMIT 3 -- few", limit=5) == "SELECT 1 LIMIT 3 -- few"


def test_read_dataframe_delegates_to_query_engine() -> None:
    calls: list[dict[str, object]] = []

    class FakeQueryEngine:
        def read_dataframe(self, query, *, params=None, schema=None, schema_class=None):
            calls.append(
                {
                    "query": query,
                    "params": params,
                    "schema": schema,
                    "schema_class": schema_class,
                }
            )
            return "delegated"

    class Schema:
        pass

    result = read_dataframe(
        "SELECT * FROM raw.events WHERE id > ?",
        params=[10],
        query_engine=FakeQueryEngine(),
        schema="raw",
        schema_class=Schema,
    )

    assert result == "delegated"
    assert calls == [
        {
            "query": "SELECT * FROM raw.events WHERE id > ?",
            "params": [10],
            "schema": "raw",
            "schema_class": Schema,
        }
    ]


def test_read_dataframe_reports_query_engines_without_dataframe_support() -> None:
    class RowOnlyQueryEngine:
        def execute(self, sql):
            return []

    with pytest.raises(PhloConfigError, match="does not support DataFrame reads"):
        read_dataframe("SELECT 1", query_engine=RowOnlyQueryEngine())


def test_query_engine_rejects_missing_operations_at_resolution(monkeypatch) -> None:
    from types import SimpleNamespace

    monkeypatch.setattr(
        "phlo.helpers.io.active_capability",
        lambda *args, **kwargs: SimpleNamespace(provider=object()),
    )
    with pytest.raises(PhloConfigError, match="execute and preview"):
        resolve_query_engine()


def test_read_dataframe_is_exported_from_top_level_phlo() -> None:
    assert phlo.read_dataframe is read_dataframe


def test_synthetic_key_renders_oracle_sha256_expression() -> None:
    assert synthetic_key(
        dialect="oracle",
        namespace="crm.customer",
        fields=["customer_id", "updated_at"],
    ) == (
        "STANDARD_HASH("
        "'NS:12:crm.customer' || "
        "(CASE WHEN customer_id IS NULL THEN 'N:' ELSE 'V:' || "
        "TO_CHAR(LENGTH(CAST(customer_id AS VARCHAR2(4000)))) || ':' || "
        "CAST(customer_id AS VARCHAR2(4000)) END) || "
        "(CASE WHEN updated_at IS NULL THEN 'N:' ELSE 'V:' || "
        "TO_CHAR(LENGTH(CAST(updated_at AS VARCHAR2(4000)))) || ':' || "
        "CAST(updated_at AS VARCHAR2(4000)) END), "
        "'SHA256')"
    )


def test_synthetic_key_renders_sqlserver_sha256_expression() -> None:
    assert synthetic_key(dialect="sqlserver", fields=["customer_id", "updated_at"]) == (
        "CONVERT(varchar(64), HASHBYTES('SHA2_256', "
        "CONCAT("
        "(CASE WHEN customer_id IS NULL THEN 'N:' ELSE CONCAT('V:', "
        "CAST(LEN(CAST(customer_id AS nvarchar(max))) AS varchar(20)), ':', "
        "CAST(customer_id AS nvarchar(max))) END), "
        "(CASE WHEN updated_at IS NULL THEN 'N:' ELSE CONCAT('V:', "
        "CAST(LEN(CAST(updated_at AS nvarchar(max))) AS varchar(20)), ':', "
        "CAST(updated_at AS nvarchar(max))) END)"
        ")), 2)"
    )


def test_synthetic_key_namespace_prefix_is_optional_and_length_prefixed() -> None:
    assert synthetic_key(dialect="oracle", namespace="src", fields=["id"]).startswith(
        "STANDARD_HASH('NS:3:src' || "
    )
    assert synthetic_key(dialect="oracle", fields=["id"]).startswith(
        "STANDARD_HASH((CASE WHEN id IS NULL"
    )


def test_synthetic_key_is_exported_from_top_level_phlo() -> None:
    from phlo.helpers import synthetic_key as defining_synthetic_key

    assert phlo.synthetic_key is defining_synthetic_key


def test_synthetic_key_rejects_empty_fields_invalid_dialects_and_unsafe_identifiers() -> None:
    with pytest.raises(PhloConfigError, match="fields cannot be empty"):
        synthetic_key(dialect="oracle", fields=[])

    with pytest.raises(PhloConfigError, match="Unsupported synthetic key SQL dialect"):
        synthetic_key(dialect="postgres", fields=["id"])

    with pytest.raises(PhloConfigError, match="Unsafe synthetic key field"):
        synthetic_key(dialect="oracle", fields=["raw.id"])


def test_table_and_schema_helpers() -> None:
    parsed = parse_table_name("iceberg.raw.events")
    assert parsed.catalog == "iceberg"
    assert parsed.namespace_table == "raw.events"

    current = normalized_schema({"id": "int64", "name": "string"}, required={"id"})
    desired = NormalizedSchema(
        fields=[
            FieldSpec("id", "int64", nullable=False),
            FieldSpec("name", "string", nullable=True),
            FieldSpec("email", "string", nullable=True),
        ]
    )
    plan = plan_schema_migration(table_name="raw.users", current=current, desired=desired)
    assert plan.classification == "safe"
    assert [change.change_type for change in plan.changes] == ["add"]


def test_table_helpers_support_catalog_backed_resources() -> None:
    class FakeTable:
        def schema(self):
            return {"fields": ["id"]}

        def snapshots(self):
            return [{"snapshot_id": 1}]

        def current_snapshot(self):
            return type("Snapshot", (), {"snapshot_id": 1})()

    class FakeCatalog:
        def load_table(self, table_name):
            assert table_name == "raw.events"
            return FakeTable()

    class FakeResource:
        def get_catalog(self):
            return FakeCatalog()

    resource = FakeResource()

    assert table_exists("raw.events", table_store=resource) is True
    assert load_table_schema("raw.events", table_store=resource) == {"fields": ["id"]}
    assert table_stats("raw.events", table_store=resource) == {
        "table_name": "raw.events",
        "snapshot_count": 1,
        "current_snapshot_id": 1,
    }


def test_merge_batch_preserves_updated_rows() -> None:
    calls: list[dict[str, object]] = []

    class FakeTableStore:
        def merge_parquet(self, **kwargs):
            calls.append(kwargs)
            return {"rows_inserted": 2, "rows_deleted": 1, "rows_updated": 3}

    result = merge_batch(
        "raw.events",
        "/tmp/events.parquet",
        unique_key="id",
        table_store=FakeTableStore(),
    )

    assert len(calls) == 1
    assert calls[0]["table_name"] == "raw.events"
    assert calls[0]["data_path"] == "/tmp/events.parquet"
    assert calls[0]["unique_key"] == "id"
    assert result.rows_inserted == 2
    assert result.rows_deleted == 1
    assert result.rows_updated == 3


def test_quality_and_reconciliation_helpers() -> None:
    schema = normalized_schema({"id": "int64", "email": "string"}, required={"id"})
    assert required_field_null_rules(schema)[0].columns == ["id"]
    assert unique_key_rule(["id", "email"]).columns == ["id", "email"]
    assert freshness_rule_from_sla(SLA(freshness_hours=24)).parameters["max_age_hours"] == 24

    uniqueness = validate_unique_key_rows([{"id": 1}, {"id": 1}], "id")
    assert uniqueness["passed"] is False
    assert reconcile_counts(10, 11, tolerance=1).passed is True
    assert compare_partitions(["a", "b"], ["b", "c"])["missing_in_target"] == ["a"]
    assert row_checksum({"b": 2, "a": 1}) == row_checksum({"a": 1, "b": 2})


def test_incremental_backfill_ingestion_governance_wap_helpers() -> None:
    watermark = resolve_watermark(
        column="updated_at",
        stored_value=datetime(2026, 5, 16, tzinfo=UTC),
        lookback=timedelta(hours=1),
    )
    assert watermark_where_clause(watermark) == "updated_at > '2026-05-15 23:00:00+00:00'"

    plan = build_backfill_plan("asset", start="2026-05-01", end="2026-05-02")
    assert plan.partition_count == 2
    assert flatten_json_records({"user": {"id": 1}, "ok": True}) == {"user_id": 1, "ok": True}
    assert classify_columns(["email", "api_token"]) == {"pii": ["email"], "secrets": ["api_token"]}
    assert branch_for_run("raw.events", "run/1") == "phlo/raw_events/run_1"


def test_storage_and_maintenance_helpers(tmp_path) -> None:
    assert object_store_url("lake", "warehouse", "raw") == "s3://lake/warehouse/raw"
    assert (
        stage_path_for_run("raw.events", run_id="run/1", partition_key="2026-05-16")
        == "s3://lake/stage/raw_events/partition=2026-05-16/run=run_1"
    )

    partition_dir = tmp_path / "partition=2026-05-16"
    partition_dir.mkdir()
    data_file = partition_dir / "data.parquet"
    data_file.write_text("x")
    assert list_partition_files(tmp_path, partition_key="2026-05-16") == [data_file]

    assert maintenance_recommendations(
        {"file_count": 20, "row_count": 100, "snapshot_count": 10, "orphan_count": 1}
    ) == ["compact_small_files", "expire_old_snapshots", "cleanup_orphan_files"]


class _RegisteringEngine:
    def __init__(self, *, readable: bool = True) -> None:
        self.readable = readable
        self.calls: list[dict[str, str]] = []

    def register_file_table(self, *, table_format: str, table_name: str, location: str) -> bool:
        self.calls.append(
            {"table_format": table_format, "table_name": table_name, "location": location}
        )
        return self.readable


def _select_query_engine(monkeypatch, provider: object | None) -> None:
    from types import SimpleNamespace

    resolution = None if provider is None else SimpleNamespace(provider=provider)
    monkeypatch.setattr("phlo.helpers.io.active_capability", lambda *args, **kwargs: resolution)


def test_announce_file_table_hands_the_table_to_the_selected_engine(monkeypatch) -> None:
    from phlo.helpers.io import announce_file_table

    engine = _RegisteringEngine()
    _select_query_engine(monkeypatch, engine)

    announced = announce_file_table(
        table_format="delta", table_name="raw.events", location="s3://lake/delta/raw/events"
    )

    assert announced is True
    assert engine.calls == [
        {
            "table_format": "delta",
            "table_name": "raw.events",
            "location": "s3://lake/delta/raw/events",
        }
    ]


def test_announce_file_table_reports_an_engine_that_cannot_read_the_format(monkeypatch) -> None:
    from phlo.helpers.io import announce_file_table

    _select_query_engine(monkeypatch, _RegisteringEngine(readable=False))

    assert not announce_file_table(table_format="delta", table_name="raw.events", location="x")


def test_announce_file_table_is_a_no_op_without_a_registering_engine(monkeypatch) -> None:
    from phlo.helpers.io import announce_file_table

    _select_query_engine(monkeypatch, None)
    assert not announce_file_table(table_format="delta", table_name="raw.events", location="x")

    _select_query_engine(monkeypatch, object())
    assert not announce_file_table(table_format="delta", table_name="raw.events", location="x")


def test_announce_file_table_surfaces_a_failed_registration(monkeypatch) -> None:
    from phlo.helpers.io import announce_file_table

    class _BrokenEngine:
        def register_file_table(self, **_: str) -> bool:
            raise RuntimeError("engine unavailable")

    _select_query_engine(monkeypatch, _BrokenEngine())

    with pytest.raises(RuntimeError, match="engine unavailable"):
        announce_file_table(table_format="delta", table_name="raw.events", location="x")


def test_a_query_inside_a_run_on_a_branch_reads_that_branch(monkeypatch) -> None:
    from types import SimpleNamespace

    class Engine:
        def __init__(self, ref=None):
            self.ref = ref

        def execute(self, sql, params=None, schema=None):
            return [(self.ref,)]

        def preview(self, sql):
            return []

        def for_ref(self, ref):
            return Engine(ref)

    monkeypatch.setattr(
        "phlo.helpers.io.active_capability",
        lambda *args, **kwargs: SimpleNamespace(name="test", provider=Engine()),
    )
    run = SimpleNamespace(tags={"phlo/ref": "pipeline-run-1"}, resources={})

    # An export or check reading the published target would see the previous
    # run's data, not what this run audits.
    assert resolve_query_engine(runtime=run).ref == "pipeline-run-1"
    assert query_scalar("select 1", runtime=run) == "pipeline-run-1"
    assert resolve_query_engine().ref is None


def test_a_script_in_a_project_finds_the_providers_by_itself(monkeypatch, tmp_path) -> None:
    from phlo.helpers import _common

    registered: list[str] = []
    monkeypatch.setattr(_common, "resolve_project_root", lambda: tmp_path)
    monkeypatch.setattr(_common, "list_capabilities", lambda _type: [])
    monkeypatch.setattr(
        _common,
        "resolve_capability",
        lambda _type, _name, runtime=None: "engine" if registered else None,
    )
    monkeypatch.setattr(
        "phlo.application.discovery.discover_resources", lambda: registered.append("all")
    )

    assert _common.active_capability("query_engine") is None

    (tmp_path / "phlo.yaml").write_text("name: shop\n", encoding="utf-8")
    assert _common.active_capability("query_engine") == "engine"
    assert registered == ["all"]
