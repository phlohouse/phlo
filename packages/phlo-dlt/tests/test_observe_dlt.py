"""Tests for phlo-observe instrumentation in the DLT staging path."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any
from unittest.mock import MagicMock

import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from phlo_dlt import telemetry as dlt_telemetry
from phlo_dlt.dlt_helpers import DltStagingError

if TYPE_CHECKING:
    from pathlib import Path


class _RecordingScope:
    """Context manager capturing correlation rebinding and exit status."""

    def __init__(self, sink: list[tuple[str, Any]]) -> None:
        self.sink = sink

    def __enter__(self) -> _RecordingScope:
        self.sink.append(("enter", None))
        return self

    def __exit__(self, exc_type: Any, exc: Any, tb: Any) -> None:
        self.sink.append(("exit", exc_type))
        return

    def set(self, **attrs: Any) -> None:
        self.sink.append(("set", attrs))

    def set_correlation(self, **values: Any) -> None:
        self.sink.append(("set_correlation", values))


def _patch_observe(monkeypatch: pytest.MonkeyPatch) -> list[tuple[str, Any]]:
    sink: list[tuple[str, Any]] = []
    monkeypatch.setattr(dlt_telemetry, "dlt_pipeline_scope", lambda _p: _RecordingScope(sink))
    monkeypatch.setattr(dlt_telemetry, "dlt_pipeline_run", lambda _p, **kw: _RecordingScope(sink))
    monkeypatch.setattr(
        dlt_telemetry,
        "dlt_load_info_attributes",
        lambda _info: {"load_id": "load-1"},
    )
    return sink


def _pipeline(load_info: Any) -> MagicMock:
    pipeline = MagicMock()
    pipeline.pipeline_name = "users"
    pipeline.run.return_value = load_info
    return pipeline


def _load_info(load_id: str | None = "load-1") -> MagicMock:
    job = MagicMock()
    job.file_path = "out/part-0001.parquet"
    package = MagicMock()
    package.jobs = {"failed_jobs": [], "completed_jobs": [job]}
    info = MagicMock()
    info.load_id = load_id
    info.load_ids = [load_id] if load_id else []
    info.load_packages = [package]
    return info


def test_stage_to_parquet_rebinds_invocation_id_to_load_id(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    sink = _patch_observe(monkeypatch)
    (tmp_path / "out").mkdir()
    pq.write_table(pa.table({"id": [1]}), tmp_path / "out" / "part-0001.parquet")
    from phlo_dlt.dlt_helpers import stage_to_parquet

    staged = stage_to_parquet(MagicMock(), _pipeline(_load_info()), MagicMock(), tmp_path)
    assert len(staged.parquet_paths) == 1

    correlations = [v for kind, v in sink if kind == "set_correlation"]
    # First binding is provisional (<pipeline>-<ulid>), then the real load id.
    assert len(correlations) == 2
    provisional = correlations[0]["invocation_id"]
    assert provisional.startswith("users-")
    assert correlations[1] == {"invocation_id": "load-1"}
    assert ("set", {"load_id": "load-1"}) in sink


def test_stage_to_parquet_failure_records_exception_in_scope(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    sink = _patch_observe(monkeypatch)
    from phlo_dlt.dlt_helpers import stage_to_parquet

    with pytest.raises(RuntimeError, match="no load info"):
        stage_to_parquet(MagicMock(), _pipeline(None), MagicMock(), tmp_path)
    # The stage scope exited with the RuntimeError, so the event records failure.
    exits = [v for kind, v in sink if kind == "exit"]
    assert exits[-1] is DltStagingError


@pytest.mark.parametrize("allow_empty", [False, True])
def test_stage_to_parquet_failed_jobs_records_exception(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, allow_empty: bool
) -> None:
    sink = _patch_observe(monkeypatch)
    info = _load_info()
    info.load_packages[0].jobs["failed_jobs"] = [MagicMock()]
    pipeline = _pipeline(info)
    from phlo_dlt.dlt_helpers import stage_to_parquet

    with pytest.raises(DltStagingError, match="failed loader jobs") as failure:
        stage_to_parquet(MagicMock(), pipeline, MagicMock(), tmp_path, allow_empty=allow_empty)
    assert failure.value.load_info is info
    # The failed-jobs check sits inside the stage scope and keeps the load id.
    correlations = [v for kind, v in sink if kind == "set_correlation"]
    assert correlations[-1] == {"invocation_id": "load-1"}
    exits = [v for kind, v in sink if kind == "exit"]
    assert exits[-1] is DltStagingError
    # The diagnostic stash must be set even on failure — a failed load's
    # info is exactly what post-hoc inspection needs.
    assert pipeline._phlo_last_load_info is info


def test_stage_to_parquet_missing_output_records_exception(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    sink = _patch_observe(monkeypatch)
    info = _load_info()
    info.load_packages[0].jobs["completed_jobs"][0].file_path = "out/records.jsonl"
    from phlo_dlt.dlt_helpers import stage_to_parquet

    with pytest.raises(DltStagingError, match="without producing parquet files") as failure:
        stage_to_parquet(MagicMock(), _pipeline(info), MagicMock(), tmp_path)

    assert failure.value.load_info is info
    exits = [value for kind, value in sink if kind == "exit"]
    assert exits == [DltStagingError, DltStagingError]


@pytest.mark.parametrize("load_packages", [False, True])
def test_stage_to_parquet_allows_empty_only_when_requested(monkeypatch, tmp_path, load_packages):
    sink = _patch_observe(monkeypatch)
    info = _load_info()
    info.load_packages[0].jobs["completed_jobs"] = []
    if not load_packages:
        info.load_packages = []
    from phlo_dlt.dlt_helpers import stage_to_parquet

    staged = stage_to_parquet(MagicMock(), _pipeline(info), object(), tmp_path, allow_empty=True)
    assert staged.parquet_paths == []
    assert staged.load_info is info
    assert [value for kind, value in sink if kind == "exit"] == [None, None]

    with pytest.raises(DltStagingError) as failure:
        stage_to_parquet(MagicMock(), _pipeline(info), object(), tmp_path)
    assert failure.value.load_info is info
    assert [value for kind, value in sink if kind == "exit"][-2:] == [
        DltStagingError,
        DltStagingError,
    ]
