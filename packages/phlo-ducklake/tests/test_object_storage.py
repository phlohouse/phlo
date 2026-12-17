"""A DuckLake whose Parquet data lives in an S3-compatible bucket (MinIO).

Starts MinIO in Docker, points ``DUCKLAKE_DATA_PATH`` at a bucket the way a
user points it at R2 or AWS, and runs the store's whole life through it:
create, append, merge, read, time travel, compaction, snapshot expiry and file
cleanup, then the DuckDB engine attaching the same lake (in-process, read-only
and read-write, and from ``setup_statements`` in a fresh session).
"""

from __future__ import annotations

import shutil
import subprocess
import time
import uuid
from collections.abc import Iterator
from datetime import UTC, datetime
from pathlib import Path

import duckdb
import pyarrow as pa
import pyarrow.parquet as pq
import pytest
from pyarrow import fs

from phlo_ducklake.resource import DuckLakeResource
from phlo_ducklake.settings import DuckLakeSettings

pytestmark = pytest.mark.integration

MINIO = "ghcr.io/phlohouse/phlo-minio:0.17.6"
KEY_ID = "phlotest"
SECRET = "phlotest-secret-key"
BUCKET = "lake"
NOW = datetime(2026, 12, 1, tzinfo=UTC)
SCHEMA = pa.schema([pa.field("id", pa.int64(), nullable=False), pa.field("name", pa.string())])


def _wait_until_live(port: int) -> None:
    import urllib.request

    deadline = time.monotonic() + 60
    while True:
        try:
            with urllib.request.urlopen(f"http://127.0.0.1:{port}/minio/health/live", timeout=2):
                return
        except OSError:
            if time.monotonic() > deadline:
                raise
            time.sleep(0.5)


@pytest.fixture(scope="module")
def minio_port() -> Iterator[int]:
    docker = shutil.which("docker")
    assert docker, "this test starts MinIO in Docker"
    name = f"phlo-ducklake-s3-{uuid.uuid4().hex[:8]}"
    subprocess.run(
        [
            docker,
            "run",
            "-d",
            "--name",
            name,
            "-p",
            "127.0.0.1::9000",
            "--tmpfs",
            "/bitnami/minio/data:uid=1001",
            "-e",
            f"MINIO_ROOT_USER={KEY_ID}",
            "-e",
            f"MINIO_ROOT_PASSWORD={SECRET}",
            MINIO,
        ],
        check=True,
        capture_output=True,
    )
    try:
        mapped = subprocess.run(
            [docker, "port", name, "9000/tcp"], check=True, capture_output=True, text=True
        ).stdout.splitlines()[0]
        port = int(mapped.rsplit(":", 1)[1])
        _wait_until_live(port)
        _bucket_fs(port).create_dir(BUCKET)
        yield port
    finally:
        subprocess.run([docker, "rm", "-f", name], capture_output=True)


def _bucket_fs(port: int) -> fs.S3FileSystem:
    return fs.S3FileSystem(
        endpoint_override=f"127.0.0.1:{port}",
        scheme="http",
        access_key=KEY_ID,
        secret_key=SECRET,
        region="us-east-1",
        allow_bucket_creation=True,
    )


@pytest.fixture
def remote_store(
    minio_port: int, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> DuckLakeResource:
    # Ambient AWS credentials must not stand in for the configured ones.
    for name in ("AWS_ACCESS_KEY_ID", "AWS_SECRET_ACCESS_KEY", "AWS_SESSION_TOKEN"):
        monkeypatch.delenv(name, raising=False)
    prefix = uuid.uuid4().hex[:8]
    settings = DuckLakeSettings(
        _project_root=tmp_path,
        ducklake_data_path=f"s3://{BUCKET}/{prefix}/",
        ducklake_s3_access_key_id=KEY_ID,
        ducklake_s3_secret_access_key=SECRET,
        ducklake_s3_endpoint=f"http://127.0.0.1:{minio_port}",
        ducklake_s3_region="us-east-1",
    )
    settings._lake_root = tmp_path
    settings.ducklake_extension_directory = str(Path.home() / ".duckdb" / "extensions")
    return DuckLakeResource(settings)


def _parquet(tmp_path: Path, stem: str, ids: list[int], names: list[str]) -> Path:
    path = tmp_path / f"{stem}.parquet"
    pq.write_table(pa.table({"id": ids, "name": names}, schema=SCHEMA), path)
    return path


def _rows(store: DuckLakeResource, sql: str) -> list[tuple]:
    with store.connect(read_only=True) as conn:
        return conn.execute(sql).fetchall()


def _objects(port: int, data_path: str) -> list[str]:
    selector = fs.FileSelector(data_path.removeprefix("s3://"), recursive=True)
    return [
        info.path
        for info in _bucket_fs(port).get_file_info(selector)
        if info.type == fs.FileType.File
    ]


def test_lake_lives_in_the_bucket(
    remote_store: DuckLakeResource, minio_port: int, tmp_path: Path
) -> None:
    store = remote_store
    data_path = store.settings.data_path()
    # The catalogue stays local; nothing was created on disk for the data.
    assert not (tmp_path / ".phlo" / "ducklake" / "data").exists()

    store.ensure_table(table_name="raw.events", schema=SCHEMA)
    ids = list(range(5000))
    store.append_parquet(
        table_name="raw.events", data_path=_parquet(tmp_path, "a", ids, ["a"] * 5000)
    )
    before = store.observe_table_state(table_name="raw.events").revision
    assert store.merge_parquet(
        table_name="raw.events",
        data_path=_parquet(tmp_path, "b", [1, 5000], ["B", "new"]),
        unique_key="id",
    ) == {"rows_inserted": 2, "rows_deleted": 1}
    assert _rows(store, "SELECT name FROM lake.raw.events WHERE id IN (1, 5000) ORDER BY id") == [
        ("B",),
        ("new",),
    ]
    assert _rows(store, f"SELECT count(*) FROM lake.raw.events AT (VERSION => {before})") == [
        (5000,)
    ]
    assert any(path.endswith(".parquet") for path in _objects(minio_port, data_path))

    # Maintenance runs against the bucket too.
    for index in range(3):
        store.append_parquet(
            table_name="raw.events",
            data_path=_parquet(
                tmp_path,
                f"c{index}",
                list(range(10_000 + index * 1000, 11_000 + index * 1000)),
                ["x"] * 1000,
            ),
        )
    assert store.compact(table_name="raw.events")["compaction"]["files_merged"] >= 2
    files_before = set(_objects(minio_port, data_path))
    assert store.vacuum(table_name="raw.events", retain_hours=0)["files_removed"] > 0
    assert set(_objects(minio_port, data_path)) < files_before
    assert _rows(store, "SELECT count(*) FROM lake.raw.events") == [(8001,)]


def test_duckdb_engine_attaches_the_remote_lake(
    remote_store: DuckLakeResource, tmp_path: Path
) -> None:
    from phlo_duckdb.engine import open_connection, setup_statements

    store = remote_store
    store.ensure_table(table_name="raw.events", schema=SCHEMA)
    store.append_parquet(
        table_name="raw.events", data_path=_parquet(tmp_path, "a", [1, 2], ["a", "b"])
    )
    extensions = store.settings.extension_directory()

    read_only = store.engine_attachment("duckdb", read_only=True)
    assert read_only is not None and read_only.secrets
    conn = open_connection(read_only, extension_directory=extensions)
    try:
        assert conn.execute("SELECT count(*) FROM raw.events").fetchall() == [(2,)]
    finally:
        conn.close()

    read_write = store.engine_attachment("duckdb", read_only=False)
    assert read_write is not None
    conn = open_connection(read_write, extension_directory=extensions)
    try:
        conn.execute("INSERT INTO raw.events VALUES (3, 'c')")
    finally:
        conn.close()

    # Another DuckDB session gets the lake, secret included, from SQL alone.
    fresh = duckdb.connect()
    try:
        for statement in setup_statements(read_only, extension_directory=extensions):
            fresh.execute(statement)
        assert fresh.execute("SELECT count(*) FROM raw.events").fetchall() == [(3,)]
    finally:
        fresh.close()


def test_wrong_keys_are_refused_by_the_bucket(
    minio_port: int, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    for name in ("AWS_ACCESS_KEY_ID", "AWS_SECRET_ACCESS_KEY", "AWS_SESSION_TOKEN"):
        monkeypatch.delenv(name, raising=False)
    settings = DuckLakeSettings(
        _project_root=tmp_path,
        ducklake_data_path=f"s3://{BUCKET}/{uuid.uuid4().hex[:8]}/",
        ducklake_s3_access_key_id=KEY_ID,
        ducklake_s3_secret_access_key="wrong",
        ducklake_s3_endpoint=f"http://127.0.0.1:{minio_port}",
    )
    settings._lake_root = tmp_path
    settings.ducklake_extension_directory = str(Path.home() / ".duckdb" / "extensions")
    store = DuckLakeResource(settings)
    store.ensure_table(table_name="raw.events", schema=SCHEMA)
    with pytest.raises(duckdb.Error):
        store.append_parquet(
            table_name="raw.events",
            data_path=_parquet(tmp_path, "a", list(range(5000)), ["a"] * 5000),
        )
