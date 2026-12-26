"""A lake's files move between the project and a bucket, and stay the same tables."""

from __future__ import annotations

import os
import shutil
import uuid
from dataclasses import replace
from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as pq
import pytest
from phlo.capabilities.interfaces import BucketAddress, FilesMoveError, MovableFilesStore
from phlo.storage.buckets import r2_place
from phlo.storage.files import Bucket
from pyarrow import fs

from phlo_ducklake.resource import DuckLakeResource
from phlo_ducklake.settings import DuckLakeSettings

SCHEMA = pa.schema([pa.field("id", pa.int64(), nullable=False), pa.field("name", pa.string())])
FAR = BucketAddress("s3://far/shop/", "auto", "https://far.example.com", "id", "key")


def _lake(root: Path, bucket: BucketAddress | None = None) -> DuckLakeResource:
    chosen = {}
    if bucket is not None:
        chosen = {
            "ducklake_data_path": bucket.url,
            "ducklake_s3_access_key_id": bucket.access_key,
            "ducklake_s3_secret_access_key": bucket.secret_key,
            "ducklake_s3_endpoint": bucket.endpoint,
            "ducklake_s3_region": bucket.region,
        }
    settings = DuckLakeSettings(_project_root=root, **chosen)
    settings._lake_root = root
    settings.ducklake_extension_directory = str(Path.home() / ".duckdb" / "extensions")
    return DuckLakeResource(settings)


def _append(store: DuckLakeResource, ids: range) -> None:
    path = store.settings.lake_dir().parent / "staged.parquet"
    rows = {"id": list(ids), "name": [f"n{i}" for i in ids]}
    pq.write_table(pa.table(rows, schema=SCHEMA), path)
    store.append_parquet(table_name="raw.orders", data_path=path)


def _read(store: DuckLakeResource) -> list[int]:
    with store.connect(read_only=True) as conn:
        return [
            row[0] for row in conn.execute("SELECT id FROM lake.raw.orders ORDER BY 1").fetchall()
        ]


def test_a_move_says_what_it_would_set_and_what_is_secret(tmp_path: Path) -> None:
    store = _lake(tmp_path)
    assert isinstance(store, MovableFilesStore)
    home = store.files_home()
    assert (home.endpoint, home.in_project) == (None, True)

    move = store.plan_files_move(FAR)
    assert (move.source, move.target.in_project) == (home, False)
    assert (move.target.url, move.target.endpoint) == ("s3://far/shop/", "https://far.example.com")
    assert {name: value for name, value in move.settings.items() if value} == {
        "DUCKLAKE_DATA_PATH": "s3://far/shop/",
        "DUCKLAKE_S3_ENDPOINT": "https://far.example.com",
        "DUCKLAKE_S3_REGION": "auto",
    }
    assert move.secrets == {
        "DUCKLAKE_S3_ACCESS_KEY_ID": "id",
        "DUCKLAKE_S3_SECRET_ACCESS_KEY": "key",
    }


def test_the_way_back_takes_every_setting_out(tmp_path: Path) -> None:
    move = _lake(tmp_path, FAR).plan_files_move(None)
    assert move.target == _lake(tmp_path).files_home()
    assert not any(move.settings.values()) and not any(move.secrets.values())
    with pytest.raises(FilesMoveError, match="already"):
        _lake(tmp_path).plan_files_move(None)
    with pytest.raises(FilesMoveError, match="already"):
        _lake(tmp_path, FAR).plan_files_move(FAR)


@pytest.fixture
def no_ambient_keys(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in ("AWS_ACCESS_KEY_ID", "AWS_SECRET_ACCESS_KEY", "AWS_SESSION_TOKEN"):
        monkeypatch.delenv(name, raising=False)


def _files(bucket: BucketAddress) -> Bucket:
    keys = (bucket.access_key, bucket.secret_key)
    return Bucket(bucket.url, endpoint=bucket.endpoint, region=bucket.region, keys=keys)


def _move_there_and_back(root: Path, bucket: BucketAddress) -> None:
    here = _lake(root)
    here.ensure_table(table_name="raw.orders", schema=SCHEMA)
    _append(here, range(2000))
    old = Path(here.files_home().url)

    move = here.plan_files_move(bucket)
    move.check()
    assert _files(bucket).files() == {}, "a check leaves nothing behind"
    with pytest.raises(FilesMoveError, match="raw.orders could not be read there"):
        move.try_tables()
    assert move.copy(progress=print).files == 1
    _append(here, range(2000, 4000))
    copied = move.copy(progress=print)
    assert (copied.files, copied.already_there) == (1, 1)
    assert move.try_tables() == 1
    move.finish()

    shutil.move(old, root / "gone")
    there = _lake(root, bucket)
    assert _read(there) == list(range(4000))
    _append(there, range(4000, 6000))

    back = there.plan_files_move(None)
    back.check()
    assert back.copy(progress=print).files == 3
    assert back.try_tables() == 1
    back.finish()
    _empty(bucket)
    assert _read(_lake(root)) == list(range(6000))


def _empty(bucket: BucketAddress) -> None:
    place = _files(bucket)
    for name in place.files():
        place.remove(name)


@pytest.mark.integration
@pytest.mark.usefixtures("no_ambient_keys")
def test_the_tables_are_the_same_there_and_back(
    minio_port: int, open_buckets: fs.S3FileSystem, tmp_path: Path
) -> None:
    bucket = BucketAddress(
        "s3://moved/shop/",
        "us-east-1",
        f"http://127.0.0.1:{minio_port}",
        "phlotest",
        "phlotest-secret-key",
    )
    move = _lake(tmp_path).plan_files_move(bucket)
    with pytest.raises(FilesMoveError, match="has no bucket called moved"):
        move.check()
    open_buckets.create_dir("moved")
    with open_buckets.open_output_stream("moved/shop/holiday.jpg") as handle:
        handle.write(b"not ours")
    with pytest.raises(FilesMoveError, match="holds other files already"):
        move.check()
    open_buckets.delete_file("moved/shop/holiday.jpg")
    _move_there_and_back(tmp_path, bucket)


@pytest.mark.integration
@pytest.mark.usefixtures("no_ambient_keys")
@pytest.mark.skipif(not os.environ.get("R2_TEST_ACCESS_KEY_ID"), reason="needs a real R2 bucket")
def test_the_tables_are_the_same_in_cloudflare_r2(tmp_path: Path) -> None:
    account, name = os.environ["R2_TEST_ACCOUNT_ID"], os.environ["R2_TEST_BUCKET"]
    # A folder of its own, as two runs can be at work in the bucket at once.
    place = r2_place(f"https://{account}.r2.cloudflarestorage.com/{name}", uuid.uuid4().hex)
    bucket = BucketAddress(
        place.url,
        place.region,
        place.endpoint,
        os.environ["R2_TEST_ACCESS_KEY_ID"],
        os.environ["R2_TEST_SECRET_ACCESS_KEY"],
    )
    lake = _lake(tmp_path)
    with pytest.raises(FilesMoveError, match="did not accept the access key and secret key"):
        lake.plan_files_move(replace(bucket, secret_key="0" * 64)).check()
    try:
        _move_there_and_back(tmp_path, bucket)
    finally:
        _empty(bucket)
