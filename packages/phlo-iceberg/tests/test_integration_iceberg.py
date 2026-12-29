"""Live-service integration tests for phlo-iceberg.

The only coverage retained here exercises a real Nessie/MinIO catalogue through
the production settings path. Everything that ran against mocked catalogues was
consolidated into test_iceberg.py or superseded by the contract modules
(retention, compaction, object inventory, evidence, rollback).
"""

import contextlib
import os
import socket
from pathlib import Path
from urllib.parse import urlparse

import pandas as pd
import pyarrow as pa
import pyarrow.parquet as pq
import pytest
from pyiceberg.schema import Schema
from pyiceberg.types import LongType, NestedField, StringType

pytestmark = pytest.mark.integration


def test_history_replay_conflict_and_concurrent_lookup_on_real_services(
    iceberg_catalog, tmp_path, monkeypatch
):
    import uuid

    from phlo.capabilities.history import HistoryConflictError, HistoryPolicy

    from phlo_iceberg.resource import IcebergResource

    name = f"test_ns.history_{uuid.uuid4().hex[:8]}"
    schema = pa.schema(
        [("entity", pa.string()), ("version", pa.string()), ("payload", pa.string())]
    )
    policy = HistoryPolicy("entity", "version", ("payload",))
    store = IcebergResource(ref="main")

    def path(label, rows):
        output = tmp_path / f"{label}.parquet"
        pq.write_table(pa.Table.from_pylist(rows, schema=schema), output)
        return output

    first = {"entity": "E1", "version": "V1", "payload": "original"}
    pending = path("pending", [first, {**first, "version": "V0", "payload": "late"}])
    competing = path("competing", [first])
    store.ensure_table(name, schema=schema)
    try:
        catalog_type = type(iceberg_catalog)
        commit = catalog_type.commit_table
        calls = 0

        def race(self, table, requirements, updates):
            nonlocal calls
            calls += 1
            if calls == 1:
                store.history_parquet(table_name=name, data_paths=[competing], policy=policy)
            return commit(self, table, requirements, updates)

        with monkeypatch.context() as patch:
            patch.setattr(catalog_type, "commit_table", race)
            result = store.history_parquet(table_name=name, data_paths=[pending], policy=policy)
        assert calls == 3
        assert result == {
            "rows_inserted": 1,
            "rows_deleted": 0,
            "rows_skipped": 1,
            "rows_conflicting": 0,
        }
        before = iceberg_catalog.load_table(name).metadata.model_dump()
        replay = store.history_parquet(table_name=name, data_paths=[pending], policy=policy)
        assert replay == {
            "rows_inserted": 0,
            "rows_deleted": 0,
            "rows_skipped": 2,
            "rows_conflicting": 0,
        }
        extra = pa.schema([*schema, pa.field("note", pa.string())])
        conflict = tmp_path / "conflict.parquet"
        pq.write_table(
            pa.Table.from_pylist([{**first, "payload": "changed", "note": "reject"}], schema=extra),
            conflict,
        )
        with pytest.raises(HistoryConflictError):
            store.history_parquet(
                table_name=name, data_paths=[conflict], policy=policy, schema_policy="additive"
            )
        assert iceberg_catalog.load_table(name).metadata.model_dump() == before
        rows = iceberg_catalog.load_table(name).scan().to_arrow().to_pylist()
        assert {(row["version"], row["payload"]) for row in rows} == {
            ("V1", "original"),
            ("V0", "late"),
        }
    finally:
        iceberg_catalog.drop_table(name)


@pytest.mark.parametrize("competing_adopter", [False, True])
def test_history_adoption_on_real_catalog_and_object_store(
    iceberg_catalog, tmp_path, monkeypatch, competing_adopter
):
    import uuid

    from phlo.capabilities.history import HistoryConflictError, HistoryPolicy
    from pyiceberg.exceptions import CommitFailedException

    from phlo_iceberg.history_adoption import adopt_history_table, validate_history_adoption
    from phlo_iceberg.resource import IcebergResource

    name = f"test_ns.adoption_{uuid.uuid4().hex[:8]}"
    schema = pa.schema(
        [("entity", pa.string()), ("version", pa.string()), ("payload", pa.string())]
    )
    row = {"entity": "E1", "version": "V1", "payload": "original"}
    policy = HistoryPolicy("entity", "version", ("payload",))
    store = IcebergResource(ref="main")
    store.ensure_table(name, schema=schema)
    try:
        iceberg_catalog.load_table(name).append(pa.Table.from_pylist([row, row], schema=schema))
        before = iceberg_catalog.load_table(name)
        files = {task.file.file_path for task in before.scan().plan_files()}
        report = validate_history_adoption(name, policy)
        assert report["compatible"] is True
        assert report["rows_scanned"] == 2
        assert report["duplicate_rows"] == 1
        assert iceberg_catalog.load_table(name).metadata_location == before.metadata_location

        def adopt(selected):
            return adopt_history_table(
                name,
                selected,
                expected_metadata_location=report["metadata_location"],
                operation_id=uuid.uuid4().hex,
                operator="integration",
                reason="adoption acceptance",
            )

        if competing_adopter:
            catalog_type = type(iceberg_catalog)
            commit = catalog_type.commit_table

            def race(self, table, requirements, updates):
                monkeypatch.setattr(catalog_type, "commit_table", commit)
                adopt(HistoryPolicy("version", "entity", ("payload",)))
                return commit(self, table, requirements, updates)

            monkeypatch.setattr(catalog_type, "commit_table", race)
            with pytest.raises(CommitFailedException):
                adopt(policy)
            assert validate_history_adoption(name, policy)["compatible"] is False
        else:
            adopt(policy)
            after = iceberg_catalog.load_table(name)
            assert after.scan().to_arrow().to_pylist() == [row, row]
            assert {task.file.file_path for task in after.scan().plan_files()} == files
            adopted_revision = after.metadata_location
            path = tmp_path / "replay.parquet"
            pq.write_table(pa.Table.from_pylist([row], schema=schema), path)
            assert (
                store.history_parquet(table_name=name, data_paths=[path], policy=policy)[
                    "rows_skipped"
                ]
                == 1
            )
            assert iceberg_catalog.load_table(name).metadata_location == adopted_revision
            pq.write_table(
                pa.Table.from_pylist([{**row, "payload": "conflict"}], schema=schema), path
            )
            with pytest.raises(HistoryConflictError):
                store.history_parquet(table_name=name, data_paths=[path], policy=policy)
            assert iceberg_catalog.load_table(name).metadata_location == adopted_revision
            pq.write_table(pa.Table.from_pylist([{**row, "version": "V2"}], schema=schema), path)
            assert (
                store.history_parquet(table_name=name, data_paths=[path], policy=policy)[
                    "rows_inserted"
                ]
                == 1
            )
            assert iceberg_catalog.load_table(name).scan().count() == 3
    finally:
        iceberg_catalog.drop_table(name)


@pytest.fixture
def iceberg_catalog(request, monkeypatch):
    """Fixture providing a real Iceberg catalogue for testing."""
    # The required lane provisions a paired catalog and object store. Do not
    # replace its credentials with a second, unrelated testcontainers MinIO.
    configured_minio_object_store = (
        None
        if os.environ.get("PHLO_CI_REQUIRED") == "true"
        else request.getfixturevalue("configured_minio_object_store")
    )
    try:
        from phlo.capabilities import resolve_capability
        from phlo_minio.settings import get_settings as get_minio_settings
        from phlo_nessie.settings import get_settings as get_nessie_settings

        from phlo_iceberg.catalog import get_catalog, reset_catalog_cache
        from phlo_iceberg.settings import get_settings as get_iceberg_settings

        object_store = (
            resolve_capability("object_store", "minio") if configured_minio_object_store else None
        )
        if object_store:
            config = object_store.provider.to_sling_connection()
            endpoint = config["endpoint"]
            monkeypatch.setenv("ICEBERG_S3_ENDPOINT", endpoint)
            monkeypatch.setenv("ICEBERG_S3_ACCESS_KEY", config["access_key_id"])
            monkeypatch.setenv("ICEBERG_S3_SECRET_KEY", config["secret_access_key"])
            monkeypatch.setenv("ICEBERG_S3_REGION", config["region"])
        else:
            minio_host = os.environ.get("MINIO_HOST", "127.0.0.1")
            minio_port = os.environ.get("MINIO_API_PORT", "10001")
            endpoint = f"http://{minio_host}:{minio_port}"
            monkeypatch.setenv("ICEBERG_S3_ENDPOINT", endpoint)
            monkeypatch.setenv("ICEBERG_S3_ACCESS_KEY", os.environ.get("MINIO_ROOT_USER", "minio"))
            monkeypatch.setenv(
                "ICEBERG_S3_SECRET_KEY", os.environ.get("MINIO_ROOT_PASSWORD", "minio123")
            )
            monkeypatch.setenv("ICEBERG_S3_REGION", "us-east-1")

        parsed_endpoint = urlparse(endpoint)
        endpoint_host = parsed_endpoint.hostname or "127.0.0.1"
        endpoint_port = parsed_endpoint.port or 80

        try:
            with socket.create_connection((endpoint_host, endpoint_port), timeout=1):
                pass
        except OSError:
            pytest.skip(f"MinIO endpoint not reachable at {endpoint}")

        # Settings and catalogs are lru_cached and derived from the
        # environment, so clear them after setting env vars or the fixture's
        # credentials never reach the catalog. Reset again on teardown to
        # avoid leaking a cached catalog into unrelated tests.
        reset_catalog_cache()
        get_iceberg_settings.cache_clear()
        get_minio_settings.cache_clear()
        get_nessie_settings.cache_clear()
        catalog = get_catalog()
        yield catalog
    except Exception as e:
        # reason: needs a running lake
        pytest.skip(f"Iceberg catalogue not available: {e}")
    finally:
        try:
            from phlo_minio.settings import get_settings as get_minio_settings
            from phlo_nessie.settings import get_settings as get_nessie_settings

            from phlo_iceberg.catalog import reset_catalog_cache
            from phlo_iceberg.settings import get_settings as get_iceberg_settings

            reset_catalog_cache()
            get_iceberg_settings.cache_clear()
            get_minio_settings.cache_clear()
            get_nessie_settings.cache_clear()
        except Exception:
            pass


class TestIcebergIntegrationReal:
    """Real integration tests with an Iceberg catalogue."""

    def test_create_and_drop_table(self, iceberg_catalog):
        """Test creating and dropping a table."""
        import uuid

        from phlo_iceberg import ensure_table

        table_name = f"test_ns.test_table_{uuid.uuid4().hex[:8]}"

        schema = Schema(
            NestedField(1, "id", LongType(), required=True),
            NestedField(2, "name", StringType(), required=True),
        )

        try:
            table = ensure_table(table_name, schema)
            assert table is not None

            # Verify table exists
            loaded = iceberg_catalog.load_table(table_name)
            assert loaded is not None
        finally:
            # Cleanup
            with contextlib.suppress(Exception):
                iceberg_catalog.drop_table(table_name)

    def test_append_and_read_data(self, iceberg_catalog, tmp_path):
        """Test appending data and reading it back."""
        import uuid

        from phlo_iceberg import append_to_table, ensure_table

        table_name = f"test_ns.append_test_{uuid.uuid4().hex[:8]}"

        schema = Schema(
            NestedField(1, "id", LongType(), required=True),
            NestedField(2, "value", StringType(), required=True),
        )

        try:
            # Create table
            ensure_table(table_name, schema)

            # Write test data
            parquet_path = Path(tmp_path) / "data.parquet"
            df = pd.DataFrame({"id": [1, 2, 3], "value": ["a", "b", "c"]})
            df.to_parquet(parquet_path)

            result = append_to_table(table_name, parquet_path)
            assert result["rows_inserted"] == 3

            # Read back
            table = iceberg_catalog.load_table(table_name)
            scan = table.scan()
            read_df = scan.to_pandas()

            assert len(read_df) == 3
            assert set(read_df["value"].tolist()) == {"a", "b", "c"}
        finally:
            with contextlib.suppress(Exception):
                iceberg_catalog.drop_table(table_name)
