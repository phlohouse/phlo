"""dbt builds squash the half-built snapshots a lake-wide history store keeps."""

from __future__ import annotations

import json
import subprocess
from typing import TYPE_CHECKING, Any

from phlo.logging import get_logger

from phlo_dbt import build_history
from phlo_dbt.transformer import DbtTransformer

if TYPE_CHECKING:
    from pathlib import Path

    import pytest

MANIFEST = {
    "nodes": {
        "model.p.stg": {"resource_type": "model", "schema": "silver"},
        "model.p.fct": {"resource_type": "model", "schema": "gold"},
        "seed.p.codes": {"resource_type": "seed", "schema": "silver"},
        "test.p.not_null": {"resource_type": "test", "schema": "dbt_test__audit"},
    }
}
RESULTS = {
    "results": [
        {"unique_id": "model.p.stg", "status": "success"},
        {"unique_id": "model.p.fct", "status": "success"},
        {"unique_id": "test.p.not_null", "status": "pass"},
    ]
}


class FakeStore:
    def __init__(self, *, fail: bool = False, marker_fails: bool = False) -> None:
        self.calls: list[tuple[Any, list[str], bool]] = []
        self.fail = fail
        self.marker_fails = marker_fails

    def build_snapshot_marker(self) -> int:
        if self.marker_fails:
            raise RuntimeError("catalogue unreachable")
        return 41

    def squash_build_snapshots(
        self, marker: Any, *, schemas: Any, succeeded: bool = True
    ) -> dict[str, Any]:
        if self.fail:
            raise RuntimeError("catalogue went away")
        self.calls.append((marker, list(schemas), succeeded))
        return {"snapshots_expired": 12 if succeeded else 0, "snapshots_kept": 1}


def _transformer(tmp_path: Path, returncode: int = 0) -> DbtTransformer:
    transformer = DbtTransformer(
        context=None,
        logger=get_logger("test_dbt_build_history"),
        project_dir=tmp_path,
        profiles_dir=tmp_path,
    )
    target = tmp_path / "target"
    target.mkdir()

    def fake_run_command(args: list[str], env: dict[str, str] | None = None):
        (target / "run_results.json").write_text(json.dumps(RESULTS))
        (target / "manifest.json").write_text(json.dumps(MANIFEST))
        return subprocess.CompletedProcess(["dbt", *args], returncode, "TOTAL=3", "")

    transformer._run_command = fake_run_command  # type: ignore[method-assign]  # reason: stub dbt
    return transformer


def test_built_schemas_are_the_models_and_seeds_that_ran(tmp_path: Path) -> None:
    (tmp_path / "manifest.json").write_text(json.dumps(MANIFEST))
    assert build_history.built_schemas(RESULTS, tmp_path / "manifest.json") == {"silver", "gold"}
    assert build_history.built_schemas(None, tmp_path / "manifest.json") == set()


def test_a_successful_build_squashes_between_the_marker_and_the_end(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    store = FakeStore()
    monkeypatch.setattr("phlo_dbt.build_history.build_history_store", lambda runtime: store)
    result = _transformer(tmp_path).run_transform(parameters={"generate_docs": False})
    assert result.status == "success"
    assert store.calls == [(41, ["gold", "silver"], True)]
    assert result.metadata["build_history"]["snapshots_expired"] == 12


def test_a_failed_build_keeps_its_snapshots(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    store = FakeStore()
    monkeypatch.setattr("phlo_dbt.build_history.build_history_store", lambda runtime: store)
    result = _transformer(tmp_path, returncode=1).run_transform(parameters={"generate_docs": False})
    assert result.status == "failure"
    # The end is still recorded, so a build running alongside keeps these snapshots.
    assert store.calls == [(41, [], False)]


def test_a_build_runs_when_the_marker_cannot_be_taken(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    store = FakeStore(marker_fails=True)
    monkeypatch.setattr("phlo_dbt.build_history.build_history_store", lambda runtime: store)
    result = _transformer(tmp_path).run_transform(parameters={"generate_docs": False})
    assert result.status == "success"
    assert store.calls == []
    assert "build_history" not in result.metadata


def test_a_squash_failure_is_reported_not_raised(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(
        "phlo_dbt.build_history.build_history_store", lambda runtime: FakeStore(fail=True)
    )
    result = _transformer(tmp_path).run_transform(parameters={"generate_docs": False})
    assert result.status == "success"
    assert result.metadata["build_history"] == {
        "snapshots_expired": 0,
        "error": "catalogue went away",
    }


def test_keep_setting_and_stores_without_the_capability_skip_it(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from types import SimpleNamespace

    monkeypatch.setattr(
        "phlo_dbt.build_history.resolve_capability",
        lambda kind, runtime=None: SimpleNamespace(name="ducklake", provider=FakeStore()),
    )
    settings = SimpleNamespace(dbt_keep_build_snapshots=False)
    monkeypatch.setattr("phlo_dbt.settings.get_settings", lambda: settings)
    assert isinstance(build_history.build_history_store(None), FakeStore)
    settings.dbt_keep_build_snapshots = True
    assert build_history.build_history_store(None) is None
    settings.dbt_keep_build_snapshots = False
    monkeypatch.setattr(
        "phlo_dbt.build_history.resolve_capability",
        lambda kind, runtime=None: SimpleNamespace(name="iceberg", provider=object()),
    )
    assert build_history.build_history_store(None) is None


def test_a_malformed_manifest_never_fails_a_successful_build(tmp_path: Path) -> None:
    (tmp_path / "manifest.json").write_text("[]")
    assert build_history.built_schemas(RESULTS, tmp_path / "manifest.json") == set()
    store = FakeStore()
    result = build_history.squash_build_history(
        store, 41, run_results={"results": "nope"}, manifest_path=tmp_path / "manifest.json"
    )
    assert result["snapshots_expired"] == 12
    assert store.calls == [(41, [], True)]


def test_the_end_is_reported_before_anything_else_can_fail(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    store = FakeStore()
    monkeypatch.setattr("phlo_dbt.build_history.build_history_store", lambda runtime: store)

    def broken(**_kwargs: Any) -> None:
        raise RuntimeError("evidence store down")

    monkeypatch.setattr("phlo_dbt.transformer.emit_build_artifacts", broken)
    _transformer(tmp_path).run_transform(parameters={"generate_docs": False})
    assert store.calls == [(41, ["gold", "silver"], True)]
