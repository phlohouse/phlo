"""Live files span every metadata a reference-keeping catalogue can still read."""

from __future__ import annotations

from datetime import UTC, datetime
from types import SimpleNamespace

import pytest

from phlo_iceberg import live_files

LOCATION = "s3://lake/warehouse/raw/events"


def _snapshot(name: str, *files: str) -> SimpleNamespace:
    manifest = SimpleNamespace(
        manifest_path=f"{LOCATION}/metadata/{name}-m0.avro",
        fetch_manifest_entry=lambda io, discard_deleted=True: [
            SimpleNamespace(data_file=SimpleNamespace(file_path=f"{LOCATION}/data/{f}"))
            for f in files
        ],
    )
    return SimpleNamespace(
        manifest_list=f"{LOCATION}/metadata/snap-{name}.avro", manifests=lambda io: [manifest]
    )


def _metadata(*snapshots, gc: str | None = None) -> SimpleNamespace:
    return SimpleNamespace(
        snapshots=list(snapshots),
        properties={} if gc is None else {"gc.enabled": gc},
        metadata_log=[],
        statistics=[],
    )


def _table(metadata) -> SimpleNamespace:
    return SimpleNamespace(
        io=SimpleNamespace(new_input=lambda location: location),
        metadata=metadata,
        metadata_location=f"{LOCATION}/metadata/head.metadata.json",
        location=lambda: LOCATION,
    )


class _Catalog:
    def __init__(self, locations: list[str]) -> None:
        self.locations = locations

    def live_metadata_locations(self, *, table_location: str, since: datetime) -> list[str]:
        assert table_location == LOCATION
        return self.locations


def _providers(monkeypatch, answering=(), silent=()):
    monkeypatch.setattr(
        live_files, "_catalog_live_providers", lambda: (list(answering), list(silent))
    )


def _key(name: str) -> str:
    return f"lake/warehouse/raw/events/data/{name}"


def test_a_plain_catalog_keeps_only_the_tables_own_files(monkeypatch) -> None:
    _providers(monkeypatch)
    live = live_files.live_file_keys(
        _table(_metadata(_snapshot("s1", "a.parquet"))), since=datetime.now(UTC)
    )
    assert live.catalog_evidence == "not_required"
    assert _key("a.parquet") in live.keys
    assert "lake/warehouse/raw/events/metadata/snap-s1.avro" in live.keys
    assert "lake/warehouse/raw/events/metadata/head.metadata.json" in live.keys


def test_files_another_reference_reaches_stay_live(monkeypatch) -> None:
    branch = f"{LOCATION}/metadata/branch.metadata.json"
    _providers(monkeypatch, answering=[("versioned", _Catalog([branch]))])
    monkeypatch.setattr(
        "pyiceberg.serializers.FromInputFile.table_metadata",
        lambda location: _metadata(_snapshot("b1", "branch-only.parquet")),
    )
    live = live_files.live_file_keys(
        _table(_metadata(_snapshot("s1", "a.parquet"), gc="false")), since=datetime.now(UTC)
    )
    assert live.catalog_evidence == "available"
    assert {_key("a.parquet"), _key("branch-only.parquet")} <= live.keys
    assert "lake/warehouse/raw/events/metadata/branch.metadata.json" in live.keys


@pytest.mark.parametrize(
    ("answering", "silent", "gc"),
    [
        ((), ("versioned-without-answer",), None),
        ((), (), "false"),
    ],
    ids=["catalog-cannot-answer", "gc-disabled-without-catalog"],
)
def test_missing_reference_evidence_is_unavailable(monkeypatch, answering, silent, gc) -> None:
    _providers(monkeypatch, answering=answering, silent=silent)
    live = live_files.live_file_keys(
        _table(_metadata(_snapshot("s1", "a.parquet"), gc=gc)), since=datetime.now(UTC)
    )
    assert live.catalog_evidence == "unavailable"
    assert live.failure


def test_a_failing_catalog_answer_is_unavailable(monkeypatch) -> None:
    class Broken:
        def live_metadata_locations(self, **_):
            raise RuntimeError("nessie down")

    _providers(monkeypatch, answering=[("versioned", Broken())])
    live = live_files.live_file_keys(_table(_metadata()), since=datetime.now(UTC))
    assert live.catalog_evidence == "unavailable"
    assert "nessie down" in (live.failure or "")
