"""Tests for Trino service plugin.

Validates service-definition fields, pinning of the upstream image by
digest with no local build, and that every runtime file copied into
.phlo/trino ships in installed wheels via package data.
"""

import json
import re
import tomllib
from fnmatch import fnmatch
from pathlib import Path

from phlo_trino.plugin import TrinoServicePlugin


def _properties(path: Path) -> dict[str, str]:
    return dict(
        line.split("=", 1)
        for raw in path.read_text(encoding="utf-8").splitlines()
        if (line := raw.strip()) and not line.startswith("#")
    )


def test_trino_service_definition():
    """Validate Trino service definition fields."""

    plugin = TrinoServicePlugin()
    service_definition = plugin.service_definition

    assert service_definition["name"] == "trino"
    assert service_definition["category"] == "core"


def test_trino_uses_the_upstream_image_without_a_local_build():
    service_definition = TrinoServicePlugin().service_definition

    assert service_definition["image"] == (
        "trinodb/trino:484@sha256:0d22d9d4333a49dbb3194118d9a14e6726ed90f7eb76afdfe883df90a8b6ece1"
    )
    assert "build" not in service_definition
    assert all(file_spec["source"] != "Dockerfile" for file_spec in service_definition["files"])


def test_trino_runtime_files_are_included_in_package_data():
    """Every file copied into .phlo/trino must be present in installed wheels."""

    project_root = Path(__file__).parents[1]
    pyproject = tomllib.loads((project_root / "pyproject.toml").read_text())
    package_data = set(pyproject["tool"]["setuptools"]["package-data"]["phlo_trino"])

    service_definition = TrinoServicePlugin().service_definition
    file_sources = {file_spec["source"] for file_spec in service_definition["files"]}

    for source in file_sources:
        if "*" in source:
            continue
        assert any(fnmatch(source, pattern) for pattern in package_data)

    assert "Dockerfile" not in package_data


def test_optional_preview_bundle_pins_distinct_read_only_refs_with_budgets():
    project_root = Path(__file__).parents[1]
    preview = project_root / "src" / "phlo_trino" / "preview"
    catalogs = {
        "prod": _properties(preview / "catalog" / "iceberg_preview_prod.properties"),
        "staging": _properties(preview / "catalog" / "iceberg_preview_staging.properties"),
    }
    assert (
        catalogs["prod"]["iceberg.rest-catalog.prefix"]
        != catalogs["staging"]["iceberg.rest-catalog.prefix"]
    )
    assert all(
        catalog["iceberg.security"] == "READ_ONLY" and catalog["iceberg.catalog.type"] == "rest"
        for catalog in catalogs.values()
    )

    access = json.loads((preview / "access-control.json").read_text())
    assert access["catalogs"][0] == {
        "user": "phlo_api_preview_prod",
        "catalog": "iceberg_preview_prod",
        "allow": "read-only",
    }
    assert access["catalogs"][1] == {
        "user": "phlo_api_preview_staging",
        "catalog": "iceberg_preview_staging",
        "allow": "read-only",
    }
    assert access["catalogs"][2]["user"] == "phlo_api_preview_(prod|staging)"
    assert access["catalogs"][2]["allow"] == "none"
    assert access["system_session_properties"][0] == {
        "user": "phlo_api_preview_(prod|staging)",
        "allow": False,
    }

    groups = json.loads((preview / "resource-groups.json").read_text())
    assert groups["physicalDataScanQuotaPeriod"] == "1h"
    api_group = groups["rootGroups"][0]["subGroups"][0]["subGroups"][0]
    assert api_group["hardConcurrencyLimit"] == 2
    assert api_group["maxQueued"] == 0
    assert api_group["hardPhysicalDataScanLimit"] == "1GB"

    config = _properties(preview / "config.properties.template")
    assert config["http-server.https.enabled"] == "true"
    assert config["http-server.authentication.type"] == "PASSWORD"
    assert config["http-server.https.port"] == "8443"
    assert config["query.max-run-time"] == "20s"
    assert config["query.max-planning-time"] == "5s"
    assert config["query.max-scan-physical-bytes"] == "256MB"
    assert config["http-server.https.keystore.key"] == "${ENV:TRINO_HTTPS_KEYSTORE_PASSWORD}"
    assert config["internal-communication.shared-secret"] == "${ENV:TRINO_INTERNAL_SHARED_SECRET}"
    # Trino 484 authorizes manager defaults like user overrides, so a deny rule
    # rejects ordinary SELECTs if the bundle installs a session-property manager.
    assert not (preview / "session-property-config.properties").exists()
    assert not (preview / "session-property-config.json").exists()


def test_optional_preview_bundle_is_not_activated_by_the_trino_service():
    service_definition = TrinoServicePlugin().service_definition
    runtime_files = {file_spec["source"] for file_spec in service_definition["files"]}
    assert not any(path.startswith("preview/") for path in runtime_files)


def test_trino_describes_its_session_for_external_tools() -> None:
    """Tools such as phlo-transform open their own Trino session from this."""
    from phlo.capabilities.interfaces import SessionQueryEngine

    from phlo_trino.resource import TrinoResource

    resource = TrinoResource(host="trino", port=8080, catalog="iceberg")
    assert isinstance(resource, SessionQueryEngine)
    session = resource.engine_session()
    assert session.dialect == "trino"
    assert session.endpoint == "http://trino:8080"
    assert session.catalog == "iceberg"
    assert session.user == "dagster"
    assert session.password is None
    assert session.setup_sql == ()


def test_a_trino_session_on_a_private_copy_names_its_catalog(monkeypatch) -> None:
    from phlo_trino.resource import TrinoResource

    resource = TrinoResource(host="trino", port=8080, catalog="iceberg")
    monkeypatch.setattr(
        TrinoResource, "provision_ref_query_catalog", lambda _self, ref: f"iceberg_{ref}"
    )
    assert resource.engine_session(ref="try-a").catalog == "iceberg_try-a"


def test_a_trino_session_on_a_branch_names_its_catalog(monkeypatch) -> None:
    from phlo_trino.resource import TrinoResource, config

    made: list[tuple[str, str]] = []
    monkeypatch.setattr(
        TrinoResource,
        "_provision_catalog",
        lambda _self, catalog, ref: made.append((catalog, ref)),
    )
    live = TrinoResource(host="trino", port=8080)

    assert live.for_ref("dev").engine_session().catalog == f"{config.trino_catalog}_dev"
    assert made == [(f"{config.trino_catalog}_dev", "dev")]


def test_trino_is_healthy_only_once_it_has_finished_starting():
    """Trino reports ACTIVE while still loading catalogues; queries then fail as initializing."""
    from importlib import resources

    import yaml

    package = resources.files("phlo_trino")
    service = yaml.safe_load(package.joinpath("service.yaml").read_text(encoding="utf-8"))
    preview = yaml.safe_load(package.joinpath("preview-service.yaml").read_text(encoding="utf-8"))
    tests = [
        service["compose"]["healthcheck"]["test"][1],
        *(
            check["test"][1]
            for check in _healthchecks(service)
            if check is not service["compose"]["healthcheck"]
        ),
        preview["compose"]["healthcheck"]["test"][1],
    ]

    assert len(tests) >= 3
    # A disabled preview is healthy without being asked; `a || b && c` would ask it anyway.
    assert tests[-1].startswith("[ -f /etc/trino/disabled ] || {")
    for test in tests:
        assert "/v1/info)" in test
        assert '"starting":false' in test
        # The Trino 484 image has no grep, sed or awk.
        assert not re.search(r"\b(grep|sed|awk)\b", test)


def test_trino_scripts_use_only_tools_the_image_ships():
    """Trino 484's hardened image has bash and coreutils but no grep, sed or awk."""
    from importlib import resources

    package = resources.files("phlo_trino")
    scripts = [
        "entrypoint.sh",
        "phlo-sql.sh",
        "tls/entrypoint.sh",
        "preview/entrypoint.sh",
    ]
    for name in scripts:
        text = package.joinpath(name).read_text(encoding="utf-8")
        code = "\n".join(line for line in text.splitlines() if not line.lstrip().startswith("#"))
        assert not re.search(r"\b(grep|sed|awk)\b", code), name


def test_trino_runs_the_launcher_and_names_the_node():
    """Trino 484 removed run-trino; the launcher needs node.id from node.properties."""
    from importlib import resources

    import yaml

    package = resources.files("phlo_trino")
    for name in ("service.yaml", "preview-service.yaml"):
        service = yaml.safe_load(package.joinpath(name).read_text(encoding="utf-8"))
        assert service["compose"]["command"] == [
            "/usr/lib/trino/bin/launcher",
            "run",
            "--etc-dir",
            "/etc/trino",
        ]
    properties = package.joinpath("node.properties").read_text(encoding="utf-8").splitlines()
    assert "node.id=${ENV:HOSTNAME}" in properties


def _healthchecks(document):
    """Every healthcheck mapping in a service document, wherever it is nested."""
    if isinstance(document, dict):
        if "test" in document and isinstance(document["test"], list):
            yield document
        for value in document.values():
            yield from _healthchecks(value)
    elif isinstance(document, list):
        for value in document:
            yield from _healthchecks(value)
