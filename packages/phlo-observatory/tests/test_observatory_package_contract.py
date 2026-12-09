"""Contract tests for the phlo-observatory Python package and its service manifest."""

from __future__ import annotations

import importlib
from importlib.metadata import version
from pathlib import Path

import pytest

from phlo.plugins import observatory as extension_api
from phlo.plugins.discovery.services import ServiceDiscovery

import phlo_observatory
from phlo_observatory import settings as observatory_settings


@pytest.fixture(scope="module")
def observatory():
    return ServiceDiscovery().discover(refresh=True)["observatory"]


@pytest.mark.parametrize(
    "module",
    [
        "phlo_observatory.extensions",
        "phlo_observatory.manifest",
        "phlo_observatory.observatory_ext",
    ],
)
def test_compatibility_modules_reexport_the_core_extension_api(module: str) -> None:
    """Old import paths must hand back the same objects, not copies that drift."""
    imported = importlib.import_module(module)

    assert imported.__all__
    for name in imported.__all__:
        assert getattr(imported, name) is getattr(extension_api, name), name
        assert getattr(phlo_observatory, name) is getattr(extension_api, name), name


def test_package_root_exports_resolve() -> None:
    for name in phlo_observatory.__all__:
        assert getattr(phlo_observatory, name) is not None, name


def test_settings_read_the_database_url_from_the_environment(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    observatory_settings.get_settings.cache_clear()
    monkeypatch.setenv("PHLO_OBSERVATORY_SETTINGS_DB_URL", "postgresql://u@db/observatory")
    try:
        loaded = observatory_settings.get_settings(tmp_path)
        assert loaded.observatory_settings_db_url == "postgresql://u@db/observatory"
        assert observatory_settings.get_settings(tmp_path) is loaded
    finally:
        observatory_settings.get_settings.cache_clear()


def test_settings_database_url_is_absent_by_default(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """No default credentials: storage resolves its database only when used."""
    observatory_settings.get_settings.cache_clear()
    monkeypatch.delenv("PHLO_OBSERVATORY_SETTINGS_DB_URL", raising=False)
    try:
        assert observatory_settings.get_settings(tmp_path).observatory_settings_db_url is None
    finally:
        observatory_settings.get_settings.cache_clear()


def test_image_tag_matches_the_package_version(observatory) -> None:
    """The release bump moves both together; a mismatch runs a UI from another release."""
    assert observatory.image == f"ghcr.io/phlohouse/phlo-observatory:{version('phlo-observatory')}"


def test_ui_is_published_behind_sign_in_and_needs_the_api(observatory) -> None:
    assert observatory.depends_on == ["phlo-api"]
    assert observatory.sign_in == [3000]
    assert observatory.default is False
    labels = observatory.compose["labels"]
    assert "!PathPrefix(`/oauth2/`)" in labels["traefik.http.routers.observatory.rule"]
    # Sign-in is the project's choice: the stack attaches its middlewares to
    # every ingress route when sign-in is on, so the manifest names none.
    assert "traefik.http.routers.observatory.middlewares" not in labels


def test_healthcheck_targets_a_route_the_ui_serves(observatory) -> None:
    probe = " ".join(observatory.compose["healthcheck"]["test"])
    assert "http://127.0.0.1:3000/healthz" in probe
    package = Path(__file__).resolve().parents[1] / "src/phlo_observatory"
    assert (package / "src/routes/healthz.ts").is_file()
