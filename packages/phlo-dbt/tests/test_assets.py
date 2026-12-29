"""Tests error handling in build_dbt_asset_specs.

A missing dbt project yields an empty spec list; an unavailable or
structurally invalid manifest raises PhloCapabilitySetupError with a
diagnostic reason instead of returning partial assets.
"""

from __future__ import annotations

import json

import pytest
from phlo.exceptions import PhloCapabilitySetupError

from phlo_dbt.assets import _contract_columns, _domain_folder, build_dbt_asset_specs


def test_build_dbt_asset_specs_returns_empty_when_project_missing(monkeypatch, tmp_path) -> None:
    monkeypatch.setattr(
        "phlo_dbt.assets.get_settings",
        lambda: type(
            "Settings",
            (),
            {
                "dbt_project_path": tmp_path / "missing",
                "dbt_project_paths": [tmp_path / "missing"],
                "dbt_namespaced_asset_keys": False,
                "dbt_profiles_path_for": lambda _s, p: p / "profiles",
            },
        )(),
    )

    assert build_dbt_asset_specs() == []


def test_build_dbt_asset_specs_raises_when_manifest_unavailable(monkeypatch, tmp_path) -> None:
    project_path = tmp_path / "dbt"
    project_path.mkdir(parents=True)
    (project_path / "dbt_project.yml").write_text("name: test\nversion: '1.0'\n", encoding="utf-8")

    monkeypatch.setattr(
        "phlo_dbt.assets.get_settings",
        lambda: type(
            "Settings",
            (),
            {
                "dbt_project_path": project_path,
                "dbt_project_paths": [project_path],
                "dbt_namespaced_asset_keys": False,
                "dbt_profiles_path_for": lambda _s, p: p / "profiles",
            },
        )(),
    )
    monkeypatch.setattr("phlo_dbt.assets.ensure_compiled", lambda *_args, **_kwargs: False)

    with pytest.raises(PhloCapabilitySetupError, match="manifest_unavailable"):
        build_dbt_asset_specs()


def test_build_dbt_asset_specs_raises_when_manifest_shape_is_invalid(monkeypatch, tmp_path) -> None:
    project_path = tmp_path / "dbt"
    target_path = project_path / "target"
    project_path.mkdir(parents=True)
    target_path.mkdir(parents=True)
    (project_path / "dbt_project.yml").write_text("name: test\nversion: '1.0'\n", encoding="utf-8")
    (target_path / "manifest.json").write_text(json.dumps({"nodes": []}), encoding="utf-8")

    monkeypatch.setattr(
        "phlo_dbt.assets.get_settings",
        lambda: type(
            "Settings",
            (),
            {
                "dbt_project_path": project_path,
                "dbt_project_paths": [project_path],
                "dbt_namespaced_asset_keys": False,
                "dbt_profiles_path_for": lambda _s, p: p / "profiles",
            },
        )(),
    )
    monkeypatch.setattr("phlo_dbt.assets.ensure_compiled", lambda *_args, **_kwargs: True)

    with pytest.raises(PhloCapabilitySetupError, match="manifest_shape_invalid"):
        build_dbt_asset_specs()


def test_build_dbt_asset_specs_skips_when_phlo_transform_is_active(monkeypatch) -> None:
    """Exactly one provider owns the transform graph when both are installed."""
    monkeypatch.setenv("PHLO_TRANSFORMATION_PROVIDER", "phlo-transform")

    assert build_dbt_asset_specs() == []


def test_the_columns_of_an_enforced_contract_are_what_a_model_promises() -> None:
    model = {
        "config": {"contract": {"enforced": True}},
        "columns": {"id": {"name": "id", "data_type": "bigint"}, "city": {"name": "city"}},
    }
    assert _contract_columns(model) == {"id": "bigint", "city": None}
    assert _contract_columns({**model, "config": {"contract": {"enforced": False}}}) is None
    assert _contract_columns({"columns": model["columns"]}) is None


def test_a_model_is_in_the_domain_whose_folder_has_its_file(monkeypatch, tmp_path) -> None:
    monkeypatch.setenv("PHLO_PROJECT_PATH", str(tmp_path))

    def folder(project: str, path: str) -> str | None:
        return _domain_folder(tmp_path / project, {"original_file_path": path})

    assert folder("dbt", "../domains/shop/transform/orders.sql") == "shop"
    assert folder("domains/shop/transform", "models/orders.sql") == "shop"
    assert folder("dbt", "models/orders.sql") is None
    assert _domain_folder(tmp_path / "dbt", {}) is None
