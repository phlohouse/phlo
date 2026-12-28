"""Behavioral contracts for core storage files, home discovery, lake tidying, and static retention."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from phlo.capabilities.interfaces import LakeSize, RetentionTableStore, TableSize, TableSizeStore
from phlo.retention import static as retention_static
from phlo.storage import files as storage_files
from phlo.storage import home as storage_home
from phlo.storage import lake as storage_lake


def test_bucket_files_builds_minio_client_closes_response_and_reads_probe(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    created: list[dict[str, Any]] = []
    closed: list[str] = []
    reads: list[str] = []
    removed: list[str] = []
    stored: dict[str, bytes] = {}

    class FakeResponse:
        def __init__(self, key: str, data: bytes) -> None:
            self._key = key
            self._data = data

        def read(self) -> bytes:
            reads.append(self._key)
            return self._data

        def close(self) -> None:
            closed.append(f"close:{self._key}")

        def release_conn(self) -> None:
            closed.append(f"release:{self._key}")

    class FakeMinio:
        def __init__(self, endpoint: str, **kwargs: Any) -> None:
            created.append({"endpoint": endpoint, **kwargs})

        def put_object(self, bucket: str, key: str, content: Any, size: int, **kw: Any) -> None:
            stored[key] = content.read()

        def list_objects(self, bucket: str, prefix: str = "", recursive: bool = True) -> list[Any]:
            return [
                SimpleNamespace(object_name=k, size=len(v), is_dir=False)
                for k, v in stored.items()
                if k.startswith(prefix)
            ]

        def get_object(self, bucket: str, key: str) -> FakeResponse:
            return FakeResponse(key, stored[key])

        def remove_object(self, bucket: str, key: str) -> None:
            removed.append(key)
            stored.pop(key, None)

    monkeypatch.setattr("minio.Minio", FakeMinio)

    https_store = storage_files.Bucket(
        "s3://lake/prefix",
        endpoint="https://s3.example.com",
        keys=("AKIA-KEY", "SECRET-VAL"),
        region="eu-west-1",
    )
    assert created[0]["access_key"] == "AKIA-KEY"
    assert created[0]["secret_key"] == "SECRET-VAL"
    assert created[0]["secure"] is True

    storage_files.Bucket(
        "s3://lake",
        endpoint="http://localhost:9000",
        region="",
        keys=None,
    )
    assert created[1]["access_key"] is None
    assert created[1]["secret_key"] is None
    assert created[1]["secure"] is False

    https_store.try_out()
    assert len(reads) == 1
    assert len(removed) == 1
    assert any(item.startswith("close:") for item in closed)
    assert any(item.startswith("release:") for item in closed)
    assert stored == {}


def test_storage_home_discovers_capabilities_before_resolving(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls: list[str] = []
    fake_store = object()

    monkeypatch.setattr(
        "phlo.application.discovery.discover_capabilities", lambda: calls.append("discover")
    )
    monkeypatch.setattr(
        "phlo.capabilities.resolver.resolve_capability",
        lambda name: calls.append(f"resolve:{name}") or SimpleNamespace(provider=fake_store),
    )
    assert storage_home._table_store() is fake_store
    assert calls == ["discover", "resolve:table_store"]


def test_lake_sizes_hours_conversion_and_tidy_failure_notes() -> None:
    seen_hours: list[int] = []

    class FakeStore(TableSizeStore, RetentionTableStore):
        def __init__(self, expire_result: dict[str, Any]) -> None:
            self._expire_result = expire_result

        def lake_size(self, *, older_than_hours: int = 0, table_names: Any = None) -> LakeSize:
            seen_hours.append(older_than_hours)
            return LakeSize(
                tables=(
                    TableSize(
                        table="raw.orders",
                        files=2,
                        bytes=100,
                        old_bytes=40,
                        freeable_bytes=20,
                    ),
                ),
                problems=(),
            )

        def join_small_files(self, *, table_name: str) -> None:
            return None

        def expire_history(
            self, *, table_name: str, older_than_hours: int, dry_run: bool = False
        ) -> dict[str, Any]:
            return dict(self._expire_result)

    store_ok = FakeStore({"status": "ok", "bytes_removed": 12, "detail": "expired 2 snapshots"})
    sizes = storage_lake._sizes(store_ok, ["raw.orders"], keep_days=3)
    assert seen_hours == [72]
    assert "raw.orders" in sizes

    tidied = storage_lake._tidy(store_ok, sizes["raw.orders"], keep_days=3, check=False)
    assert tidied.status == "tidied"
    assert tidied.old_bytes_removed == 12
    assert tidied.notes == ("expired 2 snapshots",)

    for bad_status in ("failed", "blocked"):
        store_bad = FakeStore({"status": bad_status, "detail": f"reason:{bad_status}"})
        res = storage_lake._tidy(store_bad, sizes["raw.orders"], keep_days=3, check=False)
        assert res.status == "failed"
        assert res.notes == (f"reason:{bad_status}",)


def test_static_retention_returns_false_when_workflows_directory_missing(tmp_path: Path) -> None:
    assert retention_static.retention_declared(tmp_path) is False


def test_storage_files_region_lake_join_boundary_and_places_bind_mounts(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    from phlo.storage import places as storage_places

    # Bucket passes region=None when region is empty, and region string when non-empty.
    created: list[dict[str, Any]] = []
    monkeypatch.setattr("minio.Minio", lambda ep, **kw: created.append(kw))
    storage_files.Bucket("s3://b", endpoint="http://localhost:9000", region="", keys=None)
    storage_files.Bucket("s3://b", endpoint="http://localhost:9000", region="us-east-1", keys=None)
    assert created[0]["region"] is None
    assert created[1]["region"] == "us-east-1"

    # has_small_files exact boundary: bytes / files == _SMALL_BYTES is False, just below is True.
    at_limit = TableSize(
        table="raw.orders",
        files=storage_lake._MANY_FILES,
        bytes=storage_lake._MANY_FILES * storage_lake._SMALL_BYTES,
    )
    below_limit = TableSize(
        table="raw.orders",
        files=storage_lake._MANY_FILES,
        bytes=storage_lake._MANY_FILES * storage_lake._SMALL_BYTES - 1,
    )
    assert storage_lake.has_small_files(at_limit) is False
    assert storage_lake.has_small_files(below_limit) is True

    # volume_users ignores relative/absolute/env bind mounts and picks named volumes.
    phlo_dir = tmp_path / ".phlo"
    phlo_dir.mkdir()
    (phlo_dir / "docker-compose.yml").write_text(
        """\
services:
  minio:
    restart: unless-stopped
    volumes:
      - ./local:/data1
      - /abs:/data2
      - ~/home:/data3
      - $HOME:/data4
      - minio-data:/data
"""
    )
    found = storage_places.volume_users(phlo_dir)
    assert "minio-data" in found
    assert "./local" not in found
    assert "/abs" not in found


def test_lake_all_bytes_handles_none_old_bytes() -> None:
    tbl = TableSize(table="raw.orders", files=1, bytes=500, old_bytes=None)
    assert storage_lake._all_bytes(tbl) is None
    tbl_with = TableSize(table="raw.orders", files=1, bytes=500, old_bytes=120)
    assert storage_lake._all_bytes(tbl_with) == 620
