"""Workspace discovery and report parsing."""

from __future__ import annotations

from typing import TYPE_CHECKING

import pytest
from phlo.exceptions import PhloCapabilitySetupError

from phlo_transform import workspace as workspace_module
from phlo_transform.binary import Invocation
from phlo_transform.settings import TransformSettings
from phlo_transform.workspace import (
    TransformWorkspace,
    WorkspaceModel,
    discover_workspaces,
    find_workspace,
    load_source_assets,
    load_workspace,
)

if TYPE_CHECKING:
    from pathlib import Path


def _invocation(returncode: int = 0, stdout: str = "", stderr: str = "") -> Invocation:
    return Invocation(
        command=("phlo-transform",), returncode=returncode, stdout=stdout, stderr=stderr
    )


def test_discovery_prefers_canonical_root(tmp_path: Path) -> None:
    canonical = tmp_path / "domains" / "transforms"
    canonical.mkdir(parents=True)
    (canonical / "phlo.toml").write_text("[transform]\n")
    nested = canonical / "native"
    nested.mkdir()
    (nested / "phlo.toml").write_text("[transform]\n")

    assert discover_workspaces(tmp_path) == [canonical]
    assert find_workspace(tmp_path, TransformSettings(_project_root=tmp_path)) == canonical


def test_multiple_workspaces_require_explicit_root(tmp_path: Path) -> None:
    for name in ("a", "b"):
        root = tmp_path / "domains" / name / "transforms"
        root.mkdir(parents=True)
        (root / "phlo.toml").write_text("[transform]\n")

    with pytest.raises(PhloCapabilitySetupError, match="multiple phlo-transform workspaces"):
        find_workspace(tmp_path, TransformSettings(_project_root=tmp_path))


def test_explicit_root_must_contain_marker(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    (tmp_path / "not-a-workspace").mkdir()
    monkeypatch.setenv("PHLO_TRANSFORM_ROOT", "not-a-workspace")
    with pytest.raises(PhloCapabilitySetupError, match="does not contain phlo.toml"):
        find_workspace(tmp_path, TransformSettings(_project_root=tmp_path))


def test_load_workspace_parses_models_tests_and_sources(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, list_payload: dict
) -> None:
    root = tmp_path / "domains" / "transforms"
    root.mkdir(parents=True)
    (root / "phlo.toml").write_text("[transform]\n")
    binary = tmp_path / "phlo-transform"
    binary.write_text("#!/bin/sh\n")
    monkeypatch.setattr(workspace_module, "require_binary", lambda *args, **kwargs: binary)
    monkeypatch.setattr(
        workspace_module, "run_json", lambda *args, **kwargs: (list_payload, _invocation())
    )

    loaded = load_workspace(tmp_path, TransformSettings(_project_root=tmp_path))

    assert loaded is not None
    assert [model.name for model in loaded.models] == ["analytics.stg_orders", "analytics.orders"]
    assert loaded.models[1].depends_on == ("analytics.stg_orders",)
    assert loaded.models[0].leaf_name == "stg_orders"
    assert loaded.tests_for("analytics.orders")[0].name == (
        "analytics.orders.generated.not_null_id"
    )
    assert loaded.sources == ("raw.orders",)


def test_source_asset_bindings_are_read_from_the_workspace(tmp_path: Path) -> None:
    root = tmp_path / "workspace"
    root.mkdir()
    (root / "phlo.toml").write_text(
        '[transform]\ndefault_namespace = "main"\n\n'
        '[phlo_transform.sources]\n"raw.orders" = "sling_orders"\n'
    )

    assert load_source_assets(root) == {"raw.orders": "sling_orders"}


def test_enforced_contracts_are_read_with_their_types(tmp_path: Path, fake_workspace) -> None:
    from phlo_transform.workspace import load_contracts

    stg, orders = (model.name for model in fake_workspace.models)
    (tmp_path / "phlo.toml").write_text(
        f'[transform]\n\n[model."{stg}".contract]\nenforced = false\n\n'
        f'[model.{orders.replace(".", "_")}.columns]\ncity = {{ description = "Where" }}\n'
    )
    (tmp_path / "contracts").mkdir()
    (tmp_path / "contracts" / "orders.toml").write_text(
        f'[model."{orders}".contract]\nenforced = true\n\n'
        f'[model."{orders}".columns]\nid = {{ type = "bigint" }}\n'
    )

    contracts = load_contracts(tmp_path, fake_workspace.models)

    assert contracts == {orders: {"id": "bigint", "city": None}}


def _scheduled_workspace(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, list_payload: dict, schedules: str
) -> TransformWorkspace | None:
    (tmp_path / "phlo.toml").write_text(f"[transform]\n\n[phlo_transform.schedules]\n{schedules}\n")
    monkeypatch.setattr(workspace_module, "require_binary", lambda *args, **kwargs: tmp_path)
    monkeypatch.setattr(
        workspace_module, "run_json", lambda *args, **kwargs: (list_payload, _invocation())
    )
    return load_workspace(tmp_path, TransformSettings(_project_root=tmp_path))


def test_the_last_schedule_that_fits_a_model_decides(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, list_payload: dict
) -> None:
    loaded = _scheduled_workspace(
        tmp_path,
        monkeypatch,
        list_payload,
        '"analytics.*" = "0 6 * * *"\n"analytics.orders" = "0 * * * *"',
    )

    assert loaded is not None
    assert loaded.cron_for("analytics.stg_orders") == "0 6 * * *"
    assert loaded.cron_for("analytics.orders") == "0 * * * *"
    assert loaded.cron_for("gold.orders") is None


@pytest.mark.parametrize(
    ("schedules", "problem"),
    [
        ('"gold.*" = "0 6 * * *"', "no model has a name like this"),
        ('"analytics.*" = "every day"', "must have 5 fields"),
        ('"analytics.*" = 6', "a cron expression in quotes"),
    ],
)
def test_a_schedule_that_would_start_nothing_is_refused(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    list_payload: dict,
    schedules: str,
    problem: str,
) -> None:
    with pytest.raises(PhloCapabilitySetupError, match=problem):
        _scheduled_workspace(tmp_path, monkeypatch, list_payload, schedules)


@pytest.mark.parametrize(
    ("lines", "problem"),
    [
        (
            '[phlo_transform.schedule]\n"*" = "0 6 * * *"',
            r"\[phlo_transform.schedule\].*nothing reads",
        ),
        ('[phlo_transform.sources]\nraw.orders = "sling_orders"', "raw: name the asset in quotes"),
    ],
)
def test_a_line_of_phlos_own_that_would_do_nothing_is_refused(
    tmp_path: Path, lines: str, problem: str
) -> None:
    (tmp_path / "phlo.toml").write_text(f"[transform]\n\n{lines}\n")

    with pytest.raises(PhloCapabilitySetupError, match=problem):
        load_source_assets(tmp_path)


def test_load_workspace_without_binary_returns_none(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = tmp_path / "domains" / "transforms"
    root.mkdir(parents=True)
    (root / "phlo.toml").write_text("[transform]\n")
    monkeypatch.setattr(workspace_module, "find_binary", lambda *args, **kwargs: None)

    assert (
        load_workspace(tmp_path, TransformSettings(_project_root=tmp_path), require=False) is None
    )


PROBLEM = {"severity": "error", "path": "contracts/a.toml", "message": "set twice"}


@pytest.mark.parametrize(
    ("answer", "reason"),
    [
        ((None, {"returncode": 2, "stderr": "WORKSPACE_ERROR: bad"}), "WORKSPACE_ERROR: bad"),
        (({"diagnostics": [PROBLEM]}, {"returncode": 1}), "contracts/a.toml: set twice"),
    ],
)
def test_list_failure_reports_engine_error(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    answer: tuple[dict | None, dict],
    reason: str,
) -> None:
    root = tmp_path / "domains" / "transforms"
    root.mkdir(parents=True)
    (root / "phlo.toml").write_text("[transform]\n")
    binary = tmp_path / "phlo-transform"
    binary.write_text("#!/bin/sh\n")
    monkeypatch.setattr(workspace_module, "require_binary", lambda *args, **kwargs: binary)
    monkeypatch.setattr(
        workspace_module,
        "run_json",
        lambda *args, **kwargs: (answer[0], _invocation(**answer[1])),
    )

    with pytest.raises(PhloCapabilitySetupError, match=f"could not list the workspace: {reason}"):
        load_workspace(tmp_path, TransformSettings(_project_root=tmp_path))


@pytest.mark.parametrize(
    ("target", "materialization", "relation"),
    [
        ("gold.orders", "table", "gold.orders"),
        ("lake.gold.orders", "view", "gold.orders"),
        ("gold.orders", "ephemeral", None),
        ("gold.big-orders", "table", None),
        ("orders", "table", None),
    ],
)
def test_a_model_names_the_table_it_builds(
    target: str, materialization: str, relation: str | None
) -> None:
    model = WorkspaceModel(
        id="model://m",
        name="m",
        namespace="gold",
        materialization=materialization,
        target=target,
        version="1",
        path=None,
        tags=(),
        depends_on=(),
        sources=(),
    )
    assert model.relation == relation


def test_broken_models_in_a_circle_do_not_stop_the_others(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, list_payload: dict, caplog
) -> None:
    """What the engine cannot build is loaded and named, and so is a test that nothing owns."""
    circle = {"namespace": "loop", "materialization": "table", "problem": "a cycle"}
    list_payload["models"] += [
        {**circle, "name": "loop.a", "depends_on": ["loop.b"]},
        {**circle, "name": "loop.b", "depends_on": ["loop.a"]},
        {"name": "loop.reader", "depends_on": ["loop.a", "analytics.orders"]},
    ]
    list_payload["tests"] += [
        {"name": "nobodys", "sources": ["raw.other"], "warns": True},
        {"name": "typo", "targets": ["analytics.orders"], "problem": "typo.sql: no such word"},
    ]
    list_payload["diagnostics"] = [
        {"severity": "error", "message": "a cycle", "models": ["loop.a", "loop.b"]},
        {"severity": "error", "message": "no such word", "test": "typo"},
        {"severity": "error", "message": "no such setting", "path": "phlo.toml"},
    ]
    root = tmp_path / "domains" / "transforms"
    root.mkdir(parents=True)
    (root / "phlo.toml").write_text("[transform]\n")
    monkeypatch.setattr(workspace_module, "require_binary", lambda *_: tmp_path / "engine")
    monkeypatch.setattr(
        workspace_module, "run_json", lambda *args, **kwargs: (list_payload, _invocation())
    )

    workspace = load_workspace(tmp_path, TransformSettings(_project_root=tmp_path))

    assert workspace is not None
    assert workspace.why_not_built("analytics.orders") is None
    assert workspace.why_not_built("loop.a") == "loop.a cannot be built: a cycle"
    assert workspace.why_not_built("loop.reader") == (
        "loop.reader reads loop.a, which cannot be built: a cycle"
    )
    assert workspace.problems == ("phlo.toml: no such setting",)
    assert "typo" in [test.name for test in workspace.tests_for("analytics.orders")]
    for said in ("loop.reader", "no such setting", "nobodys", "typo.sql: no such word"):
        assert said in caplog.text
