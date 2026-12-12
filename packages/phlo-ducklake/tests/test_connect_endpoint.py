"""DuckLake as a phlo connect endpoint: the catalogue DuckDB attaches."""

from __future__ import annotations

from pathlib import Path

from phlo.connect import ConnectContext
from phlo_ducklake.connect import DuckLakeConnectEndpoint

DUCKLAKE = {"capabilities": {"defaults": {"table_store": "ducklake"}}}


def test_a_ducklake_project_offers_its_catalogue_file(tmp_path: Path) -> None:
    context = ConnectContext(project_root=tmp_path, config=DUCKLAKE, display_root=tmp_path)
    endpoint = DuckLakeConnectEndpoint().describe(context)
    assert endpoint is not None
    assert endpoint.url == f"ducklake:sqlite:{tmp_path}/.phlo/ducklake/catalog.sqlite"
    assert endpoint.properties["data_path"] == f"{tmp_path}/.phlo/ducklake/data/"
    assert endpoint.credential.sign_in == "file"


def test_paths_are_relative_for_a_reader_elsewhere(tmp_path: Path) -> None:
    context = ConnectContext(project_root=tmp_path, config=DUCKLAKE)
    endpoint = DuckLakeConnectEndpoint().describe(context)
    assert endpoint is not None
    assert endpoint.url == "ducklake:sqlite:.phlo/ducklake/catalog.sqlite"


def test_a_shared_catalogue_hides_its_password(tmp_path: Path) -> None:
    context = ConnectContext(
        project_root=tmp_path,
        config=DUCKLAKE,
        env={"DUCKLAKE_CATALOG": "postgres:host=db dbname=lake password=hunter2"},
    )
    endpoint = DuckLakeConnectEndpoint().describe(context)
    assert endpoint is not None
    assert "hunter2" not in endpoint.url
    assert "password=***" in endpoint.url


def test_other_stacks_have_no_ducklake(tmp_path: Path) -> None:
    context = ConnectContext(project_root=tmp_path, config={})
    assert DuckLakeConnectEndpoint().describe(context) is None
