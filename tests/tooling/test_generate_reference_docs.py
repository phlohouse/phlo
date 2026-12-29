"""Verify deterministic generated references and drift detection."""

from __future__ import annotations

import importlib.util
import json
import os
import re
import shutil
import sys
from functools import cache
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[2]
SPEC = importlib.util.spec_from_file_location(
    "generate_reference_docs", ROOT / "scripts/generate_reference_docs.py"
)
assert SPEC is not None and SPEC.loader is not None
generator = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(generator)


@pytest.fixture(scope="module", autouse=True)
def restore_spark_address():
    """An import made while building the inventories sets SPARK_LOCAL_IP."""
    with pytest.MonkeyPatch.context() as patch:
        patch.setenv("SPARK_LOCAL_IP", os.environ.get("SPARK_LOCAL_IP", "127.0.0.1"))
        yield


@pytest.fixture(scope="module")
def live_inventory():
    """Build each real repository inventory once; assertions only read these results."""
    return cache(lambda builder: builder(ROOT))


@pytest.mark.parametrize("existing", [None, "stale\n"])
def test_write_outputs_detects_drift_and_writes_atomically(tmp_path: Path, existing) -> None:
    target = tmp_path / "nested/reference.md"
    if existing is not None:
        target.parent.mkdir()
        target.write_text(existing, encoding="utf-8")
    rendered = {target: "current\n"}
    assert generator.write_outputs(rendered, check=True) == [target]
    assert (target.read_text(encoding="utf-8") if target.exists() else None) == existing
    assert generator.write_outputs(rendered, check=False) == [target]
    assert target.read_text(encoding="utf-8") == "current\n"
    assert generator.write_outputs(rendered, check=True) == []
    assert list(target.parent.glob(f".{target.name}.*")) == []


def test_support_docs_distinguishes_target_and_current_state() -> None:
    data, markdown = generator.support_docs(ROOT)
    manifest = json.loads((ROOT / "registry/support/v1.json").read_text(encoding="utf-8"))
    expected_count = sum(len(manifest[key]) for key in ("packages", "services", "capabilities"))
    assert data["component_count"] == expected_count
    item = next(item for item in data["components"] if item["component"] == "package:phlo-api")
    assert (item["target_profile"], item["current_maturity"], item["readiness"]) == (
        "blessed_core",
        "alpha",
        "passed",
    )
    assert item["blockers"] == []
    assert "Target profile" in markdown


def test_package_support_lists_every_manifest_package_once() -> None:
    data, markdown = generator.package_support_docs(ROOT)
    manifest = json.loads((ROOT / "registry/support/v1.json").read_text(encoding="utf-8"))
    names = [entry["name"] for entry in data["packages"]]
    assert sorted(names) == sorted(item["name"] for item in manifest["packages"])
    by_name = {entry["name"]: entry for entry in data["packages"]}
    assert by_name["phlo-api"]["status"] == "supported"
    assert by_name["phlo-api"]["stacks"] == ["puddle", "pond", "lake"]
    assert by_name["phlo-dbos"]["stacks"] == ["puddle", "pond"]
    assert by_name["phlo-dagster"]["stacks"] == ["lake"]
    assert by_name["phlo-kafka"]["stacks"] == []
    assert by_name["phlo-kafka"]["status"] == "preview"
    assert by_name["phlo-testing"]["status"] == "development_only"
    for name in names:
        assert markdown.count(f"| `{name}` |") == 1
    for heading in ("## Supported", "## Preview", "## Development only"):
        assert heading in markdown


def test_package_support_rejects_unknown_status(tmp_path: Path) -> None:
    shutil.copytree(ROOT / "registry", tmp_path / "registry")
    shutil.copy(ROOT / "pyproject.toml", tmp_path / "pyproject.toml")
    (tmp_path / "packages").mkdir()
    path = tmp_path / "registry/support/v1.json"
    manifest = json.loads(path.read_text(encoding="utf-8"))
    manifest["packages"][0]["target_status"] = "experimental"
    path.write_text(json.dumps(manifest), encoding="utf-8")
    with pytest.raises(ValueError, match="unknown package target status"):
        generator.package_support_docs(tmp_path)


@pytest.mark.parametrize(
    "builder",
    [
        generator.package_support_docs,
        generator.cli_docs,
        generator.settings_docs,
        generator.http_docs,
        generator.topology_docs,
    ],
)
def test_live_inventory_is_deterministic(builder, live_inventory) -> None:
    # The second build must remain uncached or this would compare an object with itself.
    assert live_inventory(builder) == builder(ROOT)


def test_settings_page_names_a_variable_once_in_a_package(live_inventory) -> None:
    _, markdown = live_inventory(generator.settings_docs)

    for section in markdown.split("\n## ")[1:]:
        rows = [line.split(" | ")[0] for line in section.splitlines() if line.startswith("| `")]
        names = [name for row in rows for name in re.findall(r"`([^`]+)`", row)]
        assert len(names) == len(set(names)), section.splitlines()[0]


def test_live_inventories_are_internally_consistent(live_inventory) -> None:
    cli, _ = live_inventory(generator.cli_docs)
    settings, _ = live_inventory(generator.settings_docs)
    http, _ = live_inventory(generator.http_docs)

    command_paths = [item["command"] for item in cli["commands"]]
    assert cli["command_count"] == len(command_paths)
    assert command_paths[0] == "phlo"
    assert len(command_paths) == len(set(command_paths))

    assert settings["model_count"] == len(settings["models"])
    assert settings["field_count"] == sum(len(model["fields"]) for model in settings["models"])
    assert settings["unavailable_model_count"] == sum(
        model["status"] != "introspected" for model in settings["models"]
    )
    process = next(model for model in settings["models"] if model["class"] == "CoreProcessSettings")
    groups = next(field for field in process["fields"] if field["name"] == "phlo_auth_groups")
    assert groups["default"] == []

    endpoint_keys = {(item["method"], item["path"]) for item in http["endpoints"]}
    assert http["endpoint_count"] == len(http["endpoints"])
    assert len(endpoint_keys) == len(http["endpoints"])
    assert ("GET", "/health") in endpoint_keys


def test_compatibility_surface_covers_only_blessed_core_surfaces(live_inventory) -> None:
    """ADR 0053 decision 2 excludes preview/optional packages and legacy HTTP families."""
    cli, _ = live_inventory(generator.cli_docs)
    http, _ = live_inventory(generator.http_docs)
    surface = generator.compatibility_surface(ROOT, cli, http)

    owners = {item["command"]: item["package"] for item in cli["commands"]}
    covered = {item["command"]: item["package"] for item in surface["cli"]}
    # Plugin-contributed commands are attributed to their distribution, not to phlo.
    assert (owners["phlo dev"], owners["phlo mcp serve"], owners["phlo sling run"]) == (
        "phlo-dagster",
        "phlo-mcp",
        "phlo-sling",
    )
    assert covered["phlo init"] == "phlo" and covered["phlo dev"] == "phlo-dagster"
    assert not {"phlo mcp", "phlo sling"} & covered.keys()
    # phlo-transform is blessed core (ADR 0126), so its command group is covered.
    assert covered["phlo transform"] == "phlo-transform"
    assert all(
        "help" not in parameter for item in surface["cli"] for parameter in item["parameters"]
    )

    assert "GET /health" in surface["http"]
    assert not any(item["path"].startswith("/api/observatory") for item in http["endpoints"])
    assert all(
        route == "GET /health" or route.split(" ", 1)[1].startswith("/api/v1/")
        for route in surface["http"]
    )

    entry_points = surface["entry_points"]
    # phlo-observe-plugin declares phlo.plugins.dagster, which decision 2 does not list.
    assert "phlo.plugins.dagster" not in entry_points
    assert entry_points["phlo.project_templates"] == [
        "phlo-dbt: dbt = phlo_dbt.templates:templates",
        "phlo-dlt: dlt = phlo_dlt.templates:templates",
    ]
    assert "phlo.plugins.observatory" in entry_points and "phlo.plugins.hooks" in entry_points

    import phlo

    # Underscore-prefixed names, including __version__, are outside decision 2.
    assert "__version__" not in surface["python_api"]
    assert surface["python_api"] == sorted(name for name in phlo.__all__ if name[0] != "_")
    manifest = json.loads((ROOT / "registry/support/v1.json").read_text(encoding="utf-8"))
    assert surface["schemas"] == {
        name: item["version"] for name, item in manifest["release_set"]["schemas"].items()
    }


@pytest.mark.parametrize("mutation", ["identity", "port", "dependency"])
def test_service_manifest_disagreement_fails_read_only_projection_check(
    tmp_path: Path,
    mutation: str,
    live_inventory,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Mutate a real service.yaml, not the expected output or a mocked parser."""
    for source in (ROOT / "packages").glob("*/src/*/*.yaml"):
        destination = tmp_path / source.relative_to(ROOT)
        destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source, destination)
    support = tmp_path / "registry/support/v1.json"
    support.parent.mkdir(parents=True)
    shutil.copyfile(ROOT / "registry/support/v1.json", support)
    shutil.copyfile(ROOT / "pyproject.toml", tmp_path / "pyproject.toml")
    monkeypatch.setattr(sys, "path", list(sys.path))
    monkeypatch.setattr(generator, "ROOT", tmp_path)
    # Reuse cached unrelated inventories so this test exercises real topology_docs
    # and write_outputs drift detection without rebuilding CLI/HTTP/settings 9 times.
    cli_cached = live_inventory(generator.cli_docs)
    http_cached = live_inventory(generator.http_docs)
    helpers_cached = live_inventory(generator.helpers_docs)
    support_cached = live_inventory(generator.support_docs)
    pkg_support_cached = live_inventory(generator.package_support_docs)
    compat_cached = generator.compatibility_surface(ROOT, cli_cached[0], http_cached[0])
    monkeypatch.setattr(generator, "cli_docs", lambda _root: cli_cached)
    monkeypatch.setattr(generator, "settings_docs", lambda _root: ({"models": []}, "# Settings\n"))
    monkeypatch.setattr(generator, "http_docs", lambda _root: http_cached)
    monkeypatch.setattr(generator, "helpers_docs", lambda _root: helpers_cached)
    monkeypatch.setattr(generator, "support_docs", lambda _root: support_cached)
    monkeypatch.setattr(generator, "package_support_docs", lambda _root: pkg_support_cached)
    monkeypatch.setattr(
        generator, "compatibility_surface", lambda _root, _cli, _http: compat_cached
    )
    assert generator.main([]) == 0
    assert generator.main(["--check"]) == 0
    target = tmp_path / "docs/reference/generated/service-topology.json"
    original = target.read_text(encoding="utf-8")
    manifest_path = tmp_path / "packages/phlo-api/src/phlo_api/service.yaml"
    manifest = yaml.safe_load(manifest_path.read_text(encoding="utf-8"))
    if mutation == "identity":
        # Rename both ends so the graph remains valid. Only projection drift fails.
        manifest["name"] = "phlo-api-renamed"
        for dependent in tmp_path.glob("packages/*/src/*/*.yaml"):
            text = dependent.read_text(encoding="utf-8")
            if dependent != manifest_path and "- phlo-api\n" in text:
                dependent.write_text(
                    text.replace("- phlo-api\n", "- phlo-api-renamed\n"), encoding="utf-8"
                )
    elif mutation == "port":
        manifest["compose"]["ports"] = ["${PHLO_API_PORT:-4000}:4001"]
    else:
        manifest["depends_on"].append("trino")
    manifest_path.write_text(yaml.safe_dump(manifest), encoding="utf-8")
    with pytest.raises(SystemExit) as failure:
        generator.main(["--check"])
    assert failure.value.code == 1
    assert "docs/reference/generated/service-topology.json" in capsys.readouterr().err
    assert target.read_text(encoding="utf-8") == original


def test_service_port_default_disagreement_is_not_generated_away(tmp_path: Path) -> None:
    manifest_path = tmp_path / "packages/provider/src/provider/service.yaml"
    manifest_path.parent.mkdir(parents=True)
    manifest_path.write_text(
        "name: example\ncompose:\n  ports: ['${EXAMPLE_PORT:-4100}:80']\n"
        "env_vars:\n  EXAMPLE_PORT:\n    default: 4200\n",
        encoding="utf-8",
    )
    with pytest.raises(ValueError, match="EXAMPLE_PORT default disagrees"):
        generator.topology_docs(tmp_path)


def test_migrated_settings_inventory_is_complete(live_inventory) -> None:
    """Every original supported read and explicitly discovered dynamic key is documented."""
    original = json.loads((ROOT / "tests/tooling/phlo_env_reads_inventory.json").read_text())
    internal = json.loads((ROOT / "tests/tooling/phlo_env_reads_allowlist.json").read_text())
    supported = {key for keys in original.values() for key in keys} - {
        key for keys in internal.values() for key in keys
    }
    supported |= {
        "PHLO_AUTH_JWT_SECRET",
        "PHLO_AUTH_JWT_ISSUER",
        "PHLO_AUTH_JWT_AUDIENCE",
        "PHLO_AUTH_JWT_JWKS_URL",
        "PHLO_AUTH_JWT_GROUPS_CLAIM",
        "PHLO_AUTH_JWT_CA_FILE",
        "PHLO_AUTH_JWT_LEEWAY",
        "PHLO_AUTH_JWT_JWKS_CACHE_TTL_SECONDS",
        "PHLO_AUTH_JWT_REFRESH_MIN_INTERVAL_SECONDS",
        "PHLO_AUTH_JWT_ALLOW_INSECURE_HTTP",
        "PHLO_DAGSTER_OIDC_LEEWAY_SECONDS",
        "PHLO_DAGSTER_OIDC_JWKS_CACHE_TTL_SECONDS",
        "PHLO_DAGSTER_OIDC_REFRESH_MIN_INTERVAL_SECONDS",
        "PHLO_DAGSTER_OIDC_REQUIRED",
        "PHLO_PROMOTION_PROD_WORKTREE",
        "PHLO_PROMOTION_STAGING_WORKTREE",
        "PHLO_PROMOTION_PROD_REF",
        "PHLO_PROMOTION_STAGING_REF",
        "PHLO_PROMOTION_DAGSTER_LOCATION",
        "PHLO_V1_PREVIEW_TRINO_PASSWORD_PROD",
        "PHLO_V1_PREVIEW_TRINO_PASSWORD_STAGING",
        "PHLO_REGISTRY_DB_URL",
        "PHLO_LINEAGE_DB_URL",
        "PHLO_DBT_INCLUDE_COMPILED_SQL_IN_DESCRIPTION",
        "PHLO_DBT_COMPILED_SQL_MAX_BYTES",
        "PHLO_MCP_READ_ONLY",
        "PHLO_OBSERVE_PRETTY",
        "PHLO_OBSERVE_PRETTY_VERBOSE",
        "PHLO_OBSERVE_ENABLED",
        "PHLO_LOG_LEVEL",
        "PHLO_SERVICE_NONCE_DB_URL",
    }
    settings, markdown = live_inventory(generator.settings_docs)
    aliases = set()
    for model in settings["models"]:
        assert model["status"] == "introspected", model
        for field in model["fields"]:
            aliases.update(field["environment_names"])
    assert not supported - aliases
    markdown_names = {
        name
        for row in markdown.splitlines()
        if row.startswith("| `")
        for name in re.findall(r"`([^`]+)`", row.split("|")[1])
    }
    assert not supported - markdown_names


def test_supported_phlo_environment_names_have_one_declaring_owner(live_inventory) -> None:
    settings, _ = live_inventory(generator.settings_docs)
    owners = {}
    for model in settings["models"]:
        assert model["status"] == "introspected", model
        for field in model["fields"]:
            for name in field["environment_names"]:
                if not name.startswith("PHLO_"):
                    continue
                owner = (model["package"], model["class"], field["name"])
                assert name not in owners, (name, owners.get(name), owner)
                owners[name] = owner
    assert owners["PHLO_ENVIRONMENT"] == ("phlo", "Settings", "phlo_environment")
    assert owners["PHLO_LOG_LEVEL"] == ("phlo", "Settings", "phlo_log_level")
    assert owners["PHLO_LINEAGE_DB_URL"] == ("phlo", "LineageDatabaseSettings", "lineage_db_url")


def test_settings_inventory_distinguishes_inheritance_from_duplicate_declarations(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    (tmp_path / "pyproject.toml").write_text('[project]\nname = "fixture-owner"\n')
    source = tmp_path / "src"
    source.mkdir()
    module_path = source / "settings_owner_fixture.py"
    module_path.write_text(
        """
from pydantic import Field
from pydantic_settings import BaseSettings

class Owner(BaseSettings):
    flag: bool = Field(False, validation_alias="PHLO_OWNER_FIXTURE")

class Inherited(Owner, BaseSettings):
    pass

class DuplicateOwner(BaseSettings):
    other_flag: bool = Field(True, validation_alias="PHLO_OWNER_FIXTURE")
"""
    )
    spec = importlib.util.spec_from_file_location("settings_owner_fixture", module_path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    monkeypatch.setitem(sys.modules, spec.name, module)
    monkeypatch.syspath_prepend(str(source))
    spec.loader.exec_module(module)

    settings, _ = generator.settings_docs(tmp_path)
    models = {model["class"]: model for model in settings["models"]}
    assert all(model["status"] == "introspected" for model in models.values())
    assert models["Inherited"]["fields"] == []
    assert models["Inherited"]["inherited_fields"] == {"flag": "settings_owner_fixture.Owner"}
    # A genuine second declaration must remain visible to the uniqueness audit.
    declarations = [
        (model["class"], field["name"], field["default"])
        for model in settings["models"]
        for field in model["fields"]
        if "PHLO_OWNER_FIXTURE" in field["environment_names"]
    ]
    assert declarations == [("DuplicateOwner", "other_flag", True), ("Owner", "flag", False)]


def test_helpers_page_shows_a_call_without_types_or_addresses() -> None:
    data, page = generator.helpers_docs(ROOT)

    assert "- `query_scalar(sql)`: Execute a query expected to return one scalar value." in page
    assert " at 0x" not in page
    assert data["helper_count"] == page.count("\n- `")


def test_settings_page_lists_what_only_a_container_reads(live_inventory) -> None:
    data, page = live_inventory(generator.settings_docs)

    settings = {item["name"]: item for item in data["service_settings"]}
    assert settings["KAFKA_CLUSTER_ID"]["service"] == "kafka"
    assert "| `KAFKA_CLUSTER_ID` | KRaft cluster id" in page
    # The default of a secret is a placeholder at best, so the page does not show one.
    assert all(item["default"] is None for item in settings.values() if item["secret"])
