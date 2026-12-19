"""Tests dbt profile generation from runtime configuration.

DbtRuntimeConfig must render a Trino (or engine-specific) profile payload and
the resolve/write helpers must produce a profiles.yaml the dbt CLI can target,
including target-name resolution and environment overrides.
"""

from __future__ import annotations

import socket
from types import SimpleNamespace

import pytest
import yaml

import phlo_dbt.runtime_config as runtime_config
from phlo_dbt.runtime_config import (
    DEFAULT_DBT_TARGET,
    DbtRuntimeConfig,
    ensure_dbt_profile,
    render_dbt_profile_yaml,
    resolve_dbt_profile_name,
    resolve_dbt_runtime_config,
    resolve_dbt_target_name,
    write_dbt_profile,
)


def test_dbt_runtime_config_to_profile_payload() -> None:
    config = DbtRuntimeConfig(
        target_name="ci",
        host="trino-ci",
        port=8090,
        catalog="iceberg_dev",
    )

    assert config.to_profile_payload() == {
        "phlo": {
            "target": "ci",
            "outputs": {
                "ci": {
                    "type": "trino",
                    "method": "none",
                    "user": "dagster",
                    "host": "trino-ci",
                    "port": 8090,
                    "catalog": "iceberg_dev",
                    "schema": "raw",
                    "http_scheme": "http",
                    "threads": 2,
                }
            },
        }
    }


def test_dbt_runtime_config_to_profile_payload_uses_engine_type() -> None:
    config = DbtRuntimeConfig(target_name="ci", engine_type="duckdb")

    assert config.to_profile_payload()["phlo"]["outputs"]["ci"]["type"] == "duckdb"


def test_resolve_dbt_target_name_prefers_explicit_target() -> None:
    runtime = SimpleNamespace(tags={"environment": "ci"}, dbt_query_password="")

    assert resolve_dbt_target_name(runtime, target="prod") == "prod"


@pytest.mark.parametrize(
    ("tags", "expected"),
    [
        ({"environment": "ci", "dbt_target": "legacy"}, "ci"),
        ({"dbt_target": "qa"}, "qa"),
    ],
    ids=["environment", "legacy-tag"],
)
def test_resolve_dbt_target_name(tags, expected) -> None:
    runtime = SimpleNamespace(
        run_id="run-1",
        partition_key=None,
        tags=tags,
        resources={},
        dbt_query_password="",
    )

    assert resolve_dbt_target_name(runtime) == expected


def test_resolve_dbt_target_name_defaults_without_tags() -> None:
    """A runtime context without routing or legacy tags resolves to the default target."""
    runtime = SimpleNamespace(
        run_id="run-1",
        partition_key=None,
        tags={},
        resources={},
    )

    assert resolve_dbt_target_name(runtime) == DEFAULT_DBT_TARGET


def test_resolve_dbt_runtime_config_uses_ref_aware_catalog() -> None:
    runtime = SimpleNamespace(
        run_id="run-1",
        partition_key=None,
        tags={"environment": "dev", "phlo/ref": "feature_orders"},
        resources={},
        dbt_query_password="",
    )

    config = resolve_dbt_runtime_config(runtime)

    assert config.target_name == "dev"
    assert config.catalog == "iceberg_feature_orders"


@pytest.mark.parametrize(
    ("tags", "expected"),
    [
        (
            {
                "environment": "dev",
                "phlo/wap_branch": "pipeline-run-run-1",
                "phlo/ref": "feature_orders",
            },
            "iceberg_pipeline-run-run-1",
        ),
        ({"phlo/wap_branch": "  ", "phlo/ref": "feature_orders"}, "iceberg_feature_orders"),
    ],
    ids=["wap-branch", "blank-branch"],
)
def test_resolve_dbt_runtime_config_catalog(tags, expected, monkeypatch) -> None:
    # Name the catalog without provisioning it on an installed query engine.
    monkeypatch.setattr(runtime_config, "resolve_capability", lambda *_args, **_kwargs: None)
    runtime = SimpleNamespace(
        run_id="run-1",
        partition_key=None,
        tags=tags,
        resources={},
        dbt_query_password="",
    )

    config = resolve_dbt_runtime_config(runtime)

    assert config.catalog == expected


def test_resolve_dbt_runtime_config_provisions_wap_catalog_on_query_engine(
    monkeypatch,
    tmp_path,
) -> None:
    class QueryEngine:
        def __init__(self) -> None:
            self.provisioned_refs: list[str] = []

        def provision_ref_query_catalog(self, ref: str) -> str:
            self.provisioned_refs.append(ref)
            return f"provisioned_{ref}"

        def drop_ref_query_catalog(self, ref: str) -> None:
            return None

    query_engine = QueryEngine()
    runtime = SimpleNamespace(
        run_id="run-1",
        partition_key=None,
        tags={"phlo/wap_branch": "pipeline-run-isolated"},
        resources={},
        dbt_query_password="",
    )
    monkeypatch.setattr(
        runtime_config,
        "resolve_capability",
        lambda capability_type, *, runtime: SimpleNamespace(provider=query_engine),
    )

    profile_path = ensure_dbt_profile(tmp_path / "profiles", runtime=runtime)
    payload = yaml.safe_load(profile_path.read_text(encoding="utf-8"))

    assert payload["phlo"]["outputs"]["dev"]["catalog"] == "provisioned_pipeline-run-isolated"
    assert query_engine.provisioned_refs == ["pipeline-run-isolated"]


def test_resolve_dbt_runtime_config_defaults_to_main_catalog() -> None:
    config = resolve_dbt_runtime_config()

    assert config.target_name == DEFAULT_DBT_TARGET
    assert config.engine_type == "trino"
    assert config.catalog == "iceberg"


def test_resolve_dbt_runtime_config_uses_project_profile_name(tmp_path, monkeypatch) -> None:
    project_dir = tmp_path / "workflows" / "transforms" / "dbt"
    project_dir.mkdir(parents=True)
    (project_dir / "dbt_project.yml").write_text(
        'name: "workshop_transforms"\nprofile: "workshop_transforms"\n',
        encoding="utf-8",
    )
    monkeypatch.setattr(
        runtime_config,
        "get_dbt_settings",
        lambda: SimpleNamespace(
            dbt_project_path=project_dir,
            dbt_query_catalog="iceberg",
            dbt_query_engine_type="trino",
            dbt_query_user="dagster",
            dbt_query_host="trino",
            dbt_query_port=8080,
            dbt_query_schema="raw",
            dbt_query_threads=2,
            dbt_query_http_scheme="http",
            dbt_query_auth_method="none",
            dbt_query_password="",
        ),
    )

    config = resolve_dbt_runtime_config()

    assert config.profile_name == "workshop_transforms"


def test_resolve_dbt_runtime_config_resolves_unreachable_trino_host(tmp_path, monkeypatch) -> None:
    phlo_dir = tmp_path / ".phlo"
    phlo_dir.mkdir()
    (phlo_dir / ".env.local").write_text("TRINO_PORT=18080\n")
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("TRINO_PORT", raising=False)
    runtime_config.get_dbt_settings.cache_clear()

    def raise_unresolvable(_host: str) -> str:
        raise socket.gaierror()

    monkeypatch.setattr("phlo.config.network.socket.gethostbyname", raise_unresolvable)
    # dbt's own Trino defaults, not an installed engine's cached endpoint.
    monkeypatch.setattr(runtime_config, "resolve_capability", lambda *_args, **_kwargs: None)

    config = resolve_dbt_runtime_config()

    assert config.host == "localhost"
    assert config.port == 18080
    runtime_config.get_dbt_settings.cache_clear()


def test_resolve_dbt_target_name_defaults_to_canonical_default() -> None:
    assert resolve_dbt_target_name() == DEFAULT_DBT_TARGET


def test_render_dbt_profile_yaml_returns_expected_yaml() -> None:
    config = DbtRuntimeConfig(target_name="ci", catalog="iceberg_feature_orders")

    payload = yaml.safe_load(render_dbt_profile_yaml(config))

    assert payload["phlo"]["target"] == "ci"
    assert payload["phlo"]["outputs"]["ci"]["catalog"] == "iceberg_feature_orders"


def test_write_dbt_profile_writes_profiles_file(tmp_path) -> None:
    config = DbtRuntimeConfig(target_name="dev")

    profile_path = write_dbt_profile(config, tmp_path / "profiles")

    assert profile_path.name == "profiles.yml"
    assert profile_path.exists()
    payload = yaml.safe_load(profile_path.read_text(encoding="utf-8"))
    assert payload["phlo"]["outputs"]["dev"]["host"] == "trino"


def test_ensure_dbt_profile_uses_runtime_target_and_ref(tmp_path) -> None:
    runtime = SimpleNamespace(
        run_id="run-1",
        partition_key=None,
        tags={"environment": "ci", "phlo/ref": "feature_orders"},
        resources={},
        dbt_query_password="",
    )

    profile_path = ensure_dbt_profile(tmp_path / "profiles", runtime=runtime)

    payload = yaml.safe_load(profile_path.read_text(encoding="utf-8"))
    assert payload["phlo"]["target"] == "ci"
    assert payload["phlo"]["outputs"]["ci"]["catalog"] == "iceberg_feature_orders"


def test_resolve_dbt_profile_name_prefers_project_declaration(tmp_path) -> None:
    project_dir = tmp_path / "workflows" / "transforms" / "dbt"
    project_dir.mkdir(parents=True)
    (project_dir / "dbt_project.yml").write_text(
        'name: "workshop_transforms"\nprofile: "workshop_transforms"\n',
        encoding="utf-8",
    )

    assert resolve_dbt_profile_name(project_dir) == "workshop_transforms"


def test_resolve_dbt_profile_name_falls_back_when_project_missing(tmp_path) -> None:
    assert resolve_dbt_profile_name(tmp_path / "missing") == "phlo"


def test_multi_project_resolves_per_project_schema(monkeypatch, tmp_path) -> None:
    """Multi-project activation isolates each domain in {project}_{schema}."""
    sales = tmp_path / "workflows" / "sales" / "transforms" / "dbt"
    finance = tmp_path / "workflows" / "finance" / "transforms" / "dbt"
    for project, name in ((sales, "sales_domain"), (finance, "finance_domain")):
        project.mkdir(parents=True)
        (project / "dbt_project.yml").write_text(f"name: {name}\nprofile: phlo\n", encoding="utf-8")
    monkeypatch.setenv("PHLO_PROJECT_PATH", str(tmp_path))
    monkeypatch.setenv("DBT_PROJECT_DIRS", f"{sales},{finance}")
    monkeypatch.delenv("DBT_SHARED_SCHEMA", raising=False)

    from phlo_dbt.runtime_config import resolve_dbt_runtime_config

    assert resolve_dbt_runtime_config(project_dir=sales).schema == "sales_domain_raw"
    assert resolve_dbt_runtime_config(project_dir=finance).schema == "finance_domain_raw"
    # The globally activated project (no explicit project_dir) keeps the
    # shared schema for backward compatibility.
    assert resolve_dbt_runtime_config().schema == "raw"


def test_shared_schema_flag_disables_per_project_isolation(monkeypatch, tmp_path) -> None:
    sales = tmp_path / "workflows" / "sales" / "transforms" / "dbt"
    finance = tmp_path / "workflows" / "finance" / "transforms" / "dbt"
    for project, name in ((sales, "sales_domain"), (finance, "finance_domain")):
        project.mkdir(parents=True)
        (project / "dbt_project.yml").write_text(f"name: {name}\nprofile: phlo\n", encoding="utf-8")
    monkeypatch.setenv("PHLO_PROJECT_PATH", str(tmp_path))
    monkeypatch.setenv("DBT_PROJECT_DIRS", f"{sales},{finance}")
    monkeypatch.setenv("DBT_SHARED_SCHEMA", "1")

    from phlo_dbt.runtime_config import resolve_dbt_runtime_config

    assert resolve_dbt_runtime_config(project_dir=sales).schema == "raw"


def test_single_project_keeps_shared_schema(monkeypatch, tmp_path) -> None:
    sales = tmp_path / "workflows" / "sales" / "transforms" / "dbt"
    sales.mkdir(parents=True)
    (sales / "dbt_project.yml").write_text("name: sales_domain\nprofile: phlo\n")
    monkeypatch.setenv("PHLO_PROJECT_PATH", str(tmp_path))
    monkeypatch.setenv("DBT_PROJECT_DIRS", str(sales))
    monkeypatch.delenv("DBT_SHARED_SCHEMA", raising=False)

    from phlo_dbt.runtime_config import resolve_dbt_runtime_config

    assert resolve_dbt_runtime_config(project_dir=sales).schema == "raw"


def test_dbt_profile_follows_the_project_query_engine(monkeypatch) -> None:
    """Without DBT_QUERY_* settings, dbt targets the project's query engine."""
    from phlo_dbt.settings import DbtSettings

    for name in ("DBT_QUERY_ENGINE_TYPE", "DBT_QUERY_HOST", "DBT_QUERY_PORT"):
        monkeypatch.delenv(name, raising=False)
    engine = SimpleNamespace(
        name="clickhouse", provider=object(), metadata={"host": "ch", "port": 8123}
    )
    monkeypatch.setattr(runtime_config, "resolve_capability", lambda *args, **kwargs: engine)
    monkeypatch.setattr(runtime_config, "get_dbt_settings", lambda: DbtSettings())

    config = resolve_dbt_runtime_config()
    assert (config.engine_type, config.host, config.port) == ("clickhouse", "ch", 8123)
    assert (
        config.to_profile_payload()[config.profile_name]["outputs"][config.target_name]["type"]
        == "clickhouse"
    )

    monkeypatch.setenv("DBT_QUERY_ENGINE_TYPE", "trino")
    config = resolve_dbt_runtime_config()
    assert config.engine_type == "trino"
    # Another engine's endpoint is never borrowed for an explicit adapter.
    assert (config.host, config.port) != ("ch", 8123)

    monkeypatch.setenv("DBT_QUERY_ENGINE_TYPE", "clickhouse")
    config = resolve_dbt_runtime_config()
    assert (config.engine_type, config.host, config.port) == ("clickhouse", "ch", 8123)


def test_engine_that_builds_its_own_dbt_output_owns_the_profile(monkeypatch) -> None:
    """An in-process engine (DuckDB) supplies its whole connection block."""
    from phlo_dbt.settings import DbtSettings

    for name in ("DBT_QUERY_ENGINE_TYPE", "DBT_QUERY_HOST", "DBT_QUERY_PORT"):
        monkeypatch.delenv(name, raising=False)
    calls: list[dict] = []

    class Engine:
        def dbt_profile_output(self, *, schema: str, threads: int | None = None) -> dict:
            calls.append({"schema": schema, "threads": threads})
            return {"type": "duckdb", "path": ":memory:", "schema": schema}

    engine = SimpleNamespace(name="duckdb", provider=Engine(), metadata={"in_process": True})
    monkeypatch.setattr(runtime_config, "resolve_capability", lambda *args, **kwargs: engine)
    monkeypatch.setattr(runtime_config, "get_dbt_settings", lambda: DbtSettings())

    config = resolve_dbt_runtime_config()
    output = config.to_profile_payload()[config.profile_name]["outputs"][config.target_name]
    assert output == {"type": "duckdb", "path": ":memory:", "schema": config.schema}
    assert calls and calls[0]["schema"] == config.schema

    # An explicit host for another engine still wins.
    monkeypatch.setenv("DBT_QUERY_ENGINE_TYPE", "trino")
    monkeypatch.setenv("DBT_QUERY_HOST", "trino")
    config = resolve_dbt_runtime_config()
    output = config.to_profile_payload()[config.profile_name]["outputs"][config.target_name]
    assert output["type"] == "trino"


def test_generated_profile_follows_an_engine_change(tmp_path) -> None:
    from phlo_dbt.runtime_config import DbtRuntimeConfig, write_dbt_profile

    path = write_dbt_profile(DbtRuntimeConfig(), tmp_path)
    assert yaml.safe_load(path.read_text())["phlo"]["outputs"]["dev"]["type"] == "trino"
    duck = DbtRuntimeConfig(
        engine_type="duckdb", engine_output={"type": "duckdb", "path": ":memory:"}
    )
    write_dbt_profile(duck, tmp_path)
    assert yaml.safe_load(path.read_text())["phlo"]["outputs"]["dev"]["type"] == "duckdb"


def test_users_own_profile_for_another_engine_is_kept(tmp_path) -> None:
    from phlo_dbt.runtime_config import DbtRuntimeConfig, write_dbt_profile

    own = "phlo:\n  target: dev\n  outputs:\n    dev:\n      type: clickhouse\n"
    (tmp_path / "profiles.yml").write_text(own)
    write_dbt_profile(DbtRuntimeConfig(), tmp_path)
    assert (tmp_path / "profiles.yml").read_text() == own


def test_unchanged_profile_keeps_its_mtime(tmp_path) -> None:
    import os

    from phlo_dbt.runtime_config import DbtRuntimeConfig, write_dbt_profile

    path = write_dbt_profile(DbtRuntimeConfig(), tmp_path)
    os.utime(path, (1, 1))
    write_dbt_profile(DbtRuntimeConfig(), tmp_path)
    assert path.stat().st_mtime == 1
    write_dbt_profile(DbtRuntimeConfig(schema="other"), tmp_path)
    assert path.stat().st_mtime > 1
