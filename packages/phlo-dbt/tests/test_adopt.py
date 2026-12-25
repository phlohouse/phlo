"""`phlo dbt adopt` and `phlo dbt portability` on a project written for Snowflake."""

from __future__ import annotations

import json
import shutil
from pathlib import Path
from types import SimpleNamespace

import pytest
import yaml
from click.testing import CliRunner

from phlo_dbt import adopt as adopt_module
from phlo_dbt import cli_adopt
from phlo_dbt.adopt import AdoptError, adopt_project, detect_source_dialect, read_project_config

FIXTURE = Path(__file__).parent / "fixtures" / "snowflake_shop"


@pytest.fixture(autouse=True)
def no_engine_function_lists(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(cli_adopt, "known_functions", lambda dialect: frozenset())


@pytest.fixture
def lakehouse(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    root = tmp_path / "lakehouse"
    root.mkdir()
    (root / "phlo.yaml").write_text("name: lakehouse\n", encoding="utf-8")
    monkeypatch.setenv("PHLO_PROJECT_PATH", str(root))
    monkeypatch.chdir(root)
    monkeypatch.setattr(
        cli_adopt, "enforce_surface_mutation_authorization", lambda *args, **kwargs: None
    )
    return root


def _adopt(tmp_path: Path, **kwargs: object) -> tuple[Path, object]:
    destination = tmp_path / "workflows" / "transforms" / "dbt"
    report = adopt_project(FIXTURE, destination, read="snowflake", write="trino", **kwargs)
    return destination, report


def test_source_dialect_comes_from_the_projects_own_profile() -> None:
    config = read_project_config(FIXTURE)
    detected = detect_source_dialect(FIXTURE, config, env={})
    assert detected is not None
    assert (detected.adapter, detected.schema) == ("snowflake", "marts")


def test_copy_leaves_out_build_output_and_credentials(tmp_path: Path) -> None:
    destination, _ = _adopt(tmp_path)
    assert (destination / "dbt_project.yml").is_file()
    assert (destination / "seeds" / "regions.csv").is_file()
    assert not (destination / "profiles.yml").exists()
    assert not (destination / "target").exists()
    # The original project is never changed.
    assert "+database: ANALYTICS" in (FIXTURE / "dbt_project.yml").read_text(encoding="utf-8")


def test_warehouse_databases_are_removed_keeping_comments(tmp_path: Path) -> None:
    destination, report = _adopt(tmp_path)
    project = (destination / "dbt_project.yml").read_text(encoding="utf-8")
    assert "+database" not in project
    assert project.startswith("# A small dbt project written for Snowflake")
    sources_text = (destination / "models" / "staging" / "_sources.yml").read_text(encoding="utf-8")
    assert "# Raw tables loaded by Fivetran into Snowflake." in sources_text
    sources = yaml.safe_load(sources_text)["sources"]
    assert all("database" not in entry for entry in sources)
    # A database key that opened a list item hands its dash to the next key.
    assert sources[1]["name"] == "payments"
    schema = yaml.safe_load(
        (destination / "models" / "marts" / "schema.yml").read_text(encoding="utf-8")
    )
    assert schema["models"][0]["config"] == {"cluster_by": ["customer_id"]}
    assert any("_sources.yml" in edit for edit in report.edits)


def test_source_schema_points_every_source_at_one_schema(tmp_path: Path) -> None:
    destination, report = _adopt(tmp_path, source_schema="raw")
    sources = yaml.safe_load(
        (destination / "models" / "staging" / "_sources.yml").read_text(encoding="utf-8")
    )["sources"]
    assert [entry["schema"] for entry in sources] == ["raw", "raw"]
    assert report.sources == ["raw.customers", "raw.orders", "raw.payments"]


def test_sql_is_ported_where_safe_and_listed_where_not(tmp_path: Path) -> None:
    destination, report = _adopt(tmp_path)
    assert sorted(report.ported) == [
        "models/marts/customers.sql",
        "models/marts/orders_incremental.sql",
        "models/staging/stg_orders.sql",
        "models/staging/stg_payments.sql",
    ]
    staged = (destination / "models" / "staging" / "stg_orders.sql").read_text(encoding="utf-8")
    assert "CAST(customer_id AS INTEGER)" in staged
    assert "{{ source('shop', 'orders') }}" in staged
    incremental = (destination / "models" / "marts" / "orders_incremental.sql").read_text(
        encoding="utf-8"
    )
    assert "incremental_strategy='merge'" in incremental
    assert "{% if is_incremental() %}" in incremental
    by_hand = {(issue.source, issue.reason.split(",")[0]) for issue in report.hand_port}
    assert ("dbt_project.yml (on-run-start)", "Trino cannot parse it") in by_hand
    assert any(source == "models/marts/order_statuses.sql" for source, _ in by_hand)
    assert any("snowflake_warehouse" in note for note in report.notes)
    assert any("cluster_by" in note for note in report.notes)


def test_dry_run_writes_nothing(tmp_path: Path) -> None:
    destination = tmp_path / "dest"
    report = adopt_project(FIXTURE, destination, read="snowflake", write="trino", dry_run=True)
    assert not destination.exists()
    assert report.ported


def test_no_port_checks_without_rewriting(tmp_path: Path) -> None:
    destination, report = _adopt(tmp_path, port=False)
    assert report.ported == []
    assert (destination / "models" / "staging" / "stg_orders.sql").read_text(encoding="utf-8") == (
        FIXTURE / "models" / "staging" / "stg_orders.sql"
    ).read_text(encoding="utf-8")
    assert any(issue.source == "models/staging/stg_orders.sql" for issue in report.hand_port)


def test_an_occupied_destination_is_refused(tmp_path: Path) -> None:
    destination = tmp_path / "dest"
    destination.mkdir()
    (destination / "dbt_project.yml").write_text("name: other\n", encoding="utf-8")
    with pytest.raises(AdoptError, match="already has files"):
        adopt_project(FIXTURE, destination, read="snowflake", write="trino")


def test_a_folder_without_dbt_project_is_refused(tmp_path: Path) -> None:
    with pytest.raises(AdoptError, match="not a dbt project"):
        adopt_project(tmp_path, tmp_path / "dest", read="snowflake", write="trino")


def test_cli_adopts_into_the_default_project_folder(lakehouse: Path) -> None:
    result = CliRunner().invoke(cli_adopt.adopt_cmd, [str(FIXTURE), "--to", "trino", "--json"])
    assert result.exit_code == 0, result.output
    payload = json.loads(result.stdout)["data"]
    assert payload["from"] == "snowflake" and payload["to"] == "trino"
    assert (lakehouse / "workflows" / "transforms" / "dbt" / "dbt_project.yml").is_file()


def test_cli_uses_the_lakehouse_dialect(lakehouse: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(cli_adopt, "lakehouse_dialect", lambda: "duckdb")
    result = CliRunner().invoke(cli_adopt.adopt_cmd, [str(FIXTURE), "--dry-run"])
    assert result.exit_code == 0, result.output
    assert "Snowflake SQL, run on DuckDB" in result.output


def test_cli_needs_from_when_no_profile_names_the_warehouse(
    lakehouse: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    project = tmp_path / "noprofile"
    shutil.copytree(FIXTURE, project)
    (project / "profiles.yml").unlink()
    monkeypatch.setattr(adopt_module.Path, "home", lambda: tmp_path / "home")
    monkeypatch.delenv("DBT_PROFILES_DIR", raising=False)
    result = CliRunner().invoke(cli_adopt.adopt_cmd, [str(project), "--to", "trino"])
    assert result.exit_code != 0
    assert "Pass --from" in result.output


def test_cli_refuses_outside_a_phlo_project(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("PHLO_PROJECT_PATH", str(tmp_path))
    result = CliRunner().invoke(cli_adopt.adopt_cmd, [str(FIXTURE), "--to", "trino"])
    assert result.exit_code != 0
    assert "not a phlo project" in result.output


def test_portability_checks_several_engines(tmp_path: Path) -> None:
    models = tmp_path / "models"
    models.mkdir()
    (models / "a.sql").write_text("select a, count(*) as n from t group by all\n")
    result = CliRunner().invoke(
        cli_adopt.portability_cmd,
        [str(models), "--from", "duckdb", "--to", "trino", "--to", "snowflake"],
    )
    assert result.exit_code == 1
    assert "Trino: 1 statement(s) to change" in result.output
    assert "Snowflake: all 1 SQL file(s) run unchanged." in result.output


def test_portability_of_compiled_sql_accepts_the_database_dbt_writes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Compiled SQL always names a database; only one that a person chose is a problem."""
    compiled = tmp_path / "target" / "compiled"
    compiled.mkdir(parents=True)
    node = {"database": "lake", "config": {"database": None}}
    manifest = {"nodes": {"model.shop.orders": node}}
    (tmp_path / "target" / "manifest.json").write_text(json.dumps(manifest))
    (compiled / "orders.sql").write_text('select id from "lake"."raw"."orders"\n')
    monkeypatch.setattr(
        "phlo_dbt.settings.get_settings", lambda: SimpleNamespace(dbt_project_path=tmp_path)
    )
    command = ["--compiled", "--from", "duckdb", "--to", "duckdb"]

    accepted = CliRunner().invoke(cli_adopt.portability_cmd, command)
    (compiled / "orders.sql").write_text("select id from other.raw.orders\n")
    refused = CliRunner().invoke(cli_adopt.portability_cmd, command)

    assert accepted.exit_code == 0, accepted.output
    assert refused.exit_code == 1
    assert "names a database directly" in refused.output


def test_portability_json(tmp_path: Path) -> None:
    (tmp_path / "a.sql").write_text("select 1 as x\n")
    result = CliRunner().invoke(
        cli_adopt.portability_cmd,
        [str(tmp_path), "--from", "snowflake", "--to", "trino", "--json"],
    )
    assert result.exit_code == 0, result.output
    payload = json.loads(result.stdout)
    assert payload["status"] == "success"
    assert payload["data"]["issues"] == {"trino": []}


def test_lakehouse_dialect_follows_the_engine_dbt_runs_on(monkeypatch: pytest.MonkeyPatch) -> None:
    import phlo.application.discovery as discovery
    import phlo.capabilities as capabilities

    import phlo_dbt.runtime_config as runtime_config

    class Config:
        engine_type = "clickhouse"

    class Resolution:
        metadata: dict[str, str] = {}

    monkeypatch.setattr(discovery, "discover_capabilities", lambda: None)
    monkeypatch.setattr(runtime_config, "resolve_dbt_runtime_config", lambda: Config())
    monkeypatch.setattr(capabilities, "resolve_capability", lambda *args, **kwargs: Resolution())
    assert cli_adopt.lakehouse_dialect() == "clickhouse"
    Resolution.metadata = {"sql_dialect": "postgres"}
    assert cli_adopt.lakehouse_dialect() == "postgres"


def test_models_named_like_source_tables_get_their_own_schema(tmp_path: Path) -> None:
    destination, report = _adopt(
        tmp_path, source_schema="raw", model_schema="raw", profile_schema="marts"
    )
    customers = (destination / "models" / "marts" / "customers.sql").read_text(encoding="utf-8")
    assert customers.endswith("\n{{ config(schema='marts') }}\n")
    # Only the clashing model moves; the project block and other models are untouched.
    project = (destination / "dbt_project.yml").read_text(encoding="utf-8")
    assert "+schema" not in yaml.safe_load(project)["models"]["snowflake_shop"]
    staging = (destination / "models" / "staging" / "stg_orders.sql").read_text(encoding="utf-8")
    assert "schema=" not in staging
    assert "# the Snowflake database" not in project  # its line went with +database
    assert project.startswith("# A small dbt project written for Snowflake")
    assert any(
        "customers.sql: gets custom schema marts, so it builds in raw_marts" in edit
        for edit in report.edits
    )


def test_models_in_another_schema_than_the_sources_are_left_alone(tmp_path: Path) -> None:
    destination, _ = _adopt(tmp_path, model_schema="raw", profile_schema="marts")
    customers = (destination / "models" / "marts" / "customers.sql").read_text(encoding="utf-8")
    assert "schema=" not in customers


def _shop_copy(tmp_path: Path) -> Path:
    source = tmp_path / "shop"
    shutil.copytree(FIXTURE, source)
    return source


def _adopt_copy(source: Path, tmp_path: Path) -> tuple[Path, object]:
    destination = tmp_path / "adopted"
    report = adopt_project(
        source,
        destination,
        read="snowflake",
        write="trino",
        source_schema="raw",
        model_schema="raw",
        profile_schema="marts",
    )
    return destination, report


def test_a_folder_schema_already_keeps_a_model_apart(tmp_path: Path) -> None:
    source = _shop_copy(tmp_path)
    project = source / "dbt_project.yml"
    project.write_text(
        project.read_text(encoding="utf-8").replace(
            "      +transient: false\n", "      +transient: false\n      +schema: mart\n"
        ),
        encoding="utf-8",
    )
    destination, report = _adopt_copy(source, tmp_path)
    customers = (destination / "models" / "marts" / "customers.sql").read_text(encoding="utf-8")
    assert "config(schema=" not in customers
    assert not any("gets custom schema" in edit for edit in report.edits)


def test_a_model_config_or_properties_schema_keeps_a_model_apart(tmp_path: Path) -> None:
    source = _shop_copy(tmp_path)
    model = source / "models" / "marts" / "customers.sql"
    model.write_text("{{ config(schema='mart') }}\n" + model.read_text(encoding="utf-8"))
    _, report = _adopt_copy(source, tmp_path)
    assert not any("gets custom schema" in edit for edit in report.edits)

    source = _shop_copy(tmp_path / "again")
    properties = source / "models" / "marts" / "schema.yml"
    document = yaml.safe_load(properties.read_text(encoding="utf-8"))
    for entry in document["models"]:
        if entry["name"] == "customers":
            entry.setdefault("config", {})["schema"] = "mart"
    properties.write_text(yaml.safe_dump(document), encoding="utf-8")
    _, report = _adopt_copy(source, tmp_path / "again")
    assert not any("gets custom schema" in edit for edit in report.edits)


def test_seeds_named_like_source_tables_get_a_properties_file(tmp_path: Path) -> None:
    source = _shop_copy(tmp_path)
    (source / "seeds" / "regions.csv").rename(source / "seeds" / "orders.csv")
    destination, report = _adopt_copy(source, tmp_path)
    written = yaml.safe_load(
        (destination / "seeds" / "_phlo_adopt_seeds.yml").read_text(encoding="utf-8")
    )
    assert written["seeds"] == [{"name": "orders", "config": {"schema": "marts"}}]
    assert any(
        "seeds orders get custom schema marts, so it builds in raw_marts" in edit
        for edit in report.edits
    )


@pytest.mark.parametrize(
    ("call", "expected"),
    [
        (
            "{{ config(database='ANALYTICS', materialized='table') }}",
            "{{ config(materialized='table') }}",
        ),
        (
            "{{ config(materialized='table', database=\"ANALYTICS\") }}",
            "{{ config(materialized='table') }}",
        ),
        (
            "{{ config(\n    target_database='ANALYTICS',\n    materialized='table'\n) }}",
            "{{ config(\n    materialized='table'\n) }}",
        ),
        ("{{ config(a='1', database='X', b='2') }}", "{{ config(a='1', b='2') }}"),
        (
            "{{ config(database=env_var('DBT_DATABASE', 'A,B'), materialized='table') }}",
            "{{ config(materialized='table') }}",
        ),
        (
            "{{ config(materialized='table', target_database=var('warehouse_db')) }}",
            "{{ config(materialized='table') }}",
        ),
        ("{{ config(database=target.database) }}", "{{ config() }}"),
    ],
)
def test_database_is_removed_from_config_in_any_position(
    tmp_path: Path, call: str, expected: str
) -> None:
    source = _shop_copy(tmp_path)
    model = source / "models" / "marts" / "order_statuses.sql"
    model.write_text(call + "\nselect 1 as id\n", encoding="utf-8")
    destination, report = _adopt_copy(source, tmp_path)
    adopted = (destination / "models" / "marts" / "order_statuses.sql").read_text(encoding="utf-8")
    assert adopted.startswith(expected)
    assert any("removed the warehouse database from config()" in edit for edit in report.edits)


def test_cli_note_names_a_destination_outside_the_lakehouse(
    lakehouse: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    existing = lakehouse / "workflows" / "transforms" / "dbt"
    shutil.copytree(FIXTURE, existing)
    outside = tmp_path / "elsewhere"
    result = CliRunner().invoke(
        cli_adopt.adopt_cmd, [str(FIXTURE), "--into", str(outside), "--json"]
    )
    assert result.exit_code == 0, result.output
    notes = json.loads(result.stdout)["data"]["notes"]
    assert any(f"DBT_PROJECT_DIRS=workflows/transforms/dbt,{outside.resolve()}" in n for n in notes)


def test_a_model_that_would_replace_its_source_table_is_refused() -> None:
    from phlo.exceptions import PhloCapabilitySetupError

    from phlo_dbt.assets import refuse_models_over_sources

    manifest = {
        "sources": {
            "source.p.shop.customers": {"database": "lake", "schema": "raw", "name": "customers"}
        },
        "nodes": {
            "model.p.customers": {
                "resource_type": "model",
                "name": "customers",
                "database": "lake",
                "schema": "RAW",
                "alias": "customers",
                "config": {"materialized": "table"},
            },
            "model.p.other": {
                "resource_type": "model",
                "name": "other",
                "database": "lake",
                "schema": "raw",
                "config": {"materialized": "table"},
            },
        },
    }
    with pytest.raises(PhloCapabilitySetupError, match="model customers writes lake.raw.customers"):
        refuse_models_over_sources(manifest, Path("p"))
    manifest["nodes"]["model.p.customers"]["schema"] = "raw_marts"
    refuse_models_over_sources(manifest, Path("p"))


def test_hooks_in_properties_and_model_config_are_checked(tmp_path: Path) -> None:
    source = _shop_copy(tmp_path)
    model = source / "models" / "marts" / "order_statuses.sql"
    model.write_text(
        "{{ config(post_hook=\"alter session set query_tag = 'x'\", materialized='table') }}\n"
        "select 1 as id\n",
        encoding="utf-8",
    )
    properties = source / "models" / "marts" / "schema.yml"
    document = yaml.safe_load(properties.read_text(encoding="utf-8"))
    document["models"][0].setdefault("config", {})["pre-hook"] = [
        "alter session set timezone = 'UTC'"
    ]
    properties.write_text(yaml.safe_dump(document), encoding="utf-8")
    _, report = _adopt_copy(source, tmp_path)
    sources = [issue.source for issue in report.hand_port]
    assert "models/marts/order_statuses.sql (post_hook)" in sources
    assert "models/marts/schema.yml (pre-hook)" in sources


def _write_properties(path: Path, models: list[dict[str, object]]) -> None:
    path.write_text(yaml.safe_dump({"version": 2, "models": models}), encoding="utf-8")


def test_incremental_config_in_properties_keeps_the_old_strategy(tmp_path: Path) -> None:
    source = _shop_copy(tmp_path)
    model = source / "models" / "marts" / "orders_incremental.sql"
    model.write_text("select order_id, status from {{ ref('stg_orders') }}\n", encoding="utf-8")
    _write_properties(
        source / "models" / "marts" / "incremental.yml",
        [
            {
                "name": "orders_incremental",
                "config": {"materialized": "incremental", "unique_key": "order_id"},
            }
        ],
    )
    destination, report = _adopt_copy(source, tmp_path)
    adopted = (destination / "models" / "marts" / "orders_incremental.sql").read_text(
        encoding="utf-8"
    )
    assert adopted.startswith("{{ config(incremental_strategy='merge') }}\n")
    assert "models/marts/orders_incremental.sql" in report.ported


def test_a_strategy_in_properties_is_not_overridden(tmp_path: Path) -> None:
    source = _shop_copy(tmp_path)
    _write_properties(
        source / "models" / "marts" / "incremental.yml",
        [{"name": "orders_incremental", "config": {"incremental_strategy": "delete+insert"}}],
    )
    destination, report = _adopt_copy(source, tmp_path)
    adopted = (destination / "models" / "marts" / "orders_incremental.sql").read_text(
        encoding="utf-8"
    )
    assert "incremental_strategy" not in adopted
    assert not any("incremental_strategy" in issue.reason for issue in report.hand_port)


def test_nested_jinja_inside_config_stays_in_the_call(tmp_path: Path) -> None:
    source = _shop_copy(tmp_path)
    model = source / "models" / "marts" / "order_statuses.sql"
    model.write_text(
        "{{ config(post_hook=\"delete from {{ ref('stg_orders') }} where 1 = 0\", "
        "database='ANALYTICS', materialized='table') }}\n"
        "select 1 as id\n",
        encoding="utf-8",
    )
    destination, report = _adopt_copy(source, tmp_path)
    adopted = (destination / "models" / "marts" / "order_statuses.sql").read_text(encoding="utf-8")
    assert adopted.startswith(
        "{{ config(post_hook=\"delete from {{ ref('stg_orders') }} where 1 = 0\", "
        "materialized='table') }}\n"
    )
    assert not [issue for issue in report.hand_port if "order_statuses" in issue.source]


def test_a_replaced_source_schema_keeps_its_comment(tmp_path: Path) -> None:
    source = _shop_copy(tmp_path)
    sources = source / "models" / "staging" / "_sources.yml"
    sources.write_text(
        sources.read_text(encoding="utf-8").replace(
            "schema: SHOP", "schema: SHOP  # warehouse schema"
        ),
        encoding="utf-8",
    )
    destination, report = _adopt_copy(source, tmp_path)
    text = (destination / "models" / "staging" / "_sources.yml").read_text(encoding="utf-8")
    assert "schema: raw  # warehouse schema" in text
    assert not any("without its comments" in note for note in report.notes)


def test_a_seed_with_properties_gets_its_schema_there(tmp_path: Path) -> None:
    source = _shop_copy(tmp_path)
    (source / "seeds" / "regions.csv").rename(source / "seeds" / "orders.csv")
    (source / "seeds" / "properties.yml").write_text(
        "version: 2\n\nseeds:\n  - name: orders # documented seed\n    columns:\n"
        "      - name: id\n",
        encoding="utf-8",
    )
    destination, report = _adopt_copy(source, tmp_path)
    text = (destination / "seeds" / "properties.yml").read_text(encoding="utf-8")
    assert "# documented seed" in text
    seed = yaml.safe_load(text)["seeds"][0]
    assert seed["config"] == {"schema": "marts"} and seed["columns"] == [{"name": "id"}]
    assert not (destination / "seeds" / "_phlo_adopt_seeds.yml").exists()
    assert any(
        "seed orders gets custom schema marts, so it builds in raw_marts" in edit
        for edit in report.edits
    )


def test_an_alias_in_properties_is_the_relation_checked(tmp_path: Path) -> None:
    source = _shop_copy(tmp_path)
    _write_properties(
        source / "models" / "marts" / "alias.yml",
        [{"name": "order_statuses", "config": {"alias": "orders"}}],
    )
    destination, report = _adopt_copy(source, tmp_path)
    adopted = (destination / "models" / "marts" / "order_statuses.sql").read_text(encoding="utf-8")
    assert adopted.endswith("{{ config(schema='marts') }}\n")
    assert any("source table orders" in edit for edit in report.edits)


def test_the_new_schema_never_lands_on_a_source_schema(tmp_path: Path) -> None:
    source = _shop_copy(tmp_path)
    sources = source / "models" / "staging" / "_sources.yml"
    document = yaml.safe_load(sources.read_text(encoding="utf-8"))
    document["sources"].append({"name": "other", "schema": "shop_analytics", "tables": []})
    sources.write_text(yaml.safe_dump(document), encoding="utf-8")
    destination = tmp_path / "adopted"
    report = adopt_project(
        source, destination, read="snowflake", write="trino", model_schema="shop"
    )
    customers = (destination / "models" / "marts" / "customers.sql").read_text(encoding="utf-8")
    assert customers.endswith("{{ config(schema='analytics_2') }}\n")
    assert report.edits


def test_an_override_macro_means_the_custom_schema_is_used_as_written(tmp_path: Path) -> None:
    source = _shop_copy(tmp_path)
    (source / "macros").mkdir()
    (source / "macros" / "schemas.sql").write_text(
        "{% macro generate_schema_name(custom, node) %}{{ custom or target.schema }}{% endmacro %}\n",
        encoding="utf-8",
    )
    model = source / "models" / "marts" / "customers.sql"
    model.write_text("{{ config(schema='raw') }}\n" + model.read_text(encoding="utf-8"))
    destination, _ = _adopt_copy(source, tmp_path)
    customers = (destination / "models" / "marts" / "customers.sql").read_text(encoding="utf-8")
    # dbt applies config() calls in order, so the added one comes last and wins.
    assert customers.index("config(schema='raw')") < customers.index("config(schema='marts')")
    assert customers.endswith("{{ config(schema='marts') }}\n")


def test_cli_checks_clashes_in_the_federated_schema(
    lakehouse: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from phlo_dbt import adopt as adopt_api

    shutil.copytree(FIXTURE, lakehouse / "workflows" / "transforms" / "dbt")
    seen: dict[str, object] = {}
    original = adopt_api.adopt_project

    def spy(*args: object, **kwargs: object) -> object:
        seen.update(kwargs)
        return original(*args, **kwargs)

    monkeypatch.setattr(cli_adopt, "adopt_project", spy)
    result = CliRunner().invoke(
        cli_adopt.adopt_cmd,
        [str(FIXTURE), "--into", "workflows/transforms/shop", "--to", "trino", "--json"],
    )
    assert result.exit_code == 0, result.output
    # Federation is not configured yet, so both possible schemas are checked.
    assert seen["model_schema"] == ["raw", "snowflake_shop_raw"]


@pytest.mark.parametrize(
    ("activated", "shared", "expected"),
    [
        (["workflows/transforms/dbt"], False, ["raw"]),
        (["workflows/transforms/other", "workflows/transforms/dbt"], False, ["shop_raw"]),
        (["workflows/transforms/other", "workflows/transforms/dbt"], True, ["raw"]),
    ],
)
def test_model_schemas_follow_the_runtime_federation(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    activated: list[str],
    shared: bool,
    expected: list[str],
) -> None:
    from types import SimpleNamespace

    from phlo_dbt import settings as dbt_settings

    fake = SimpleNamespace(
        dbt_query_schema="raw",
        dbt_shared_schema=shared,
        dbt_project_paths=[tmp_path / path for path in activated],
    )
    monkeypatch.setattr(dbt_settings, "get_settings", lambda: fake)
    destination = tmp_path / "workflows" / "transforms" / "dbt"
    assert cli_adopt._model_schemas("shop", destination, others=False) == expected


def test_inherited_incremental_settings_fill_an_emptied_config(tmp_path: Path) -> None:
    source = _shop_copy(tmp_path)
    model = source / "models" / "marts" / "orders_incremental.sql"
    model.write_text(
        "{{ config(database='ANALYTICS') }}\nselect order_id from {{ ref('stg_orders') }}\n",
        encoding="utf-8",
    )
    _write_properties(
        source / "models" / "marts" / "incremental.yml",
        [
            {
                "name": "orders_incremental",
                "config": {"materialized": "incremental", "unique_key": "order_id"},
            }
        ],
    )
    destination, _ = _adopt_copy(source, tmp_path)
    adopted = (destination / "models" / "marts" / "orders_incremental.sql").read_text(
        encoding="utf-8"
    )
    assert adopted.startswith("{{ config(incremental_strategy='merge') }}\n")


def test_cli_portability_reports_hooks_in_config_and_yaml(
    lakehouse: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from types import SimpleNamespace

    from phlo_dbt import settings as dbt_settings

    project = lakehouse / "workflows" / "transforms" / "dbt"
    shutil.copytree(FIXTURE, project)
    model = project / "models" / "marts" / "order_statuses.sql"
    model.write_text(
        "{{ config(post_hook=\"alter session set timezone = 'UTC'\") }}\nselect 1 as id\n",
        encoding="utf-8",
    )
    monkeypatch.setattr(
        dbt_settings, "get_settings", lambda: SimpleNamespace(dbt_project_path=project)
    )
    result = CliRunner().invoke(
        cli_adopt.portability_cmd, ["--from", "snowflake", "--to", "trino", "--json"]
    )
    assert result.exit_code == 1
    sources = [issue["source"] for issue in json.loads(result.stdout)["data"]["issues"]["trino"]]
    assert any(source.endswith("order_statuses.sql (post_hook)") for source in sources)
    assert "dbt_project.yml (on-run-start)" in sources


def test_a_failed_adoption_leaves_nothing_behind(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def broken(*args: object, **kwargs: object) -> None:
        raise AdoptError("seed properties could not be edited")

    monkeypatch.setattr(adopt_module, "_separate_models", broken)
    destination = tmp_path / "workflows" / "transforms" / "dbt"
    with pytest.raises(AdoptError):
        adopt_project(FIXTURE, destination, read="snowflake", write="trino", model_schema="raw")
    assert not destination.exists()
    assert list(destination.parent.iterdir()) == []
    monkeypatch.undo()
    adopt_project(FIXTURE, destination, read="snowflake", write="trino", model_schema="raw")
    assert (destination / "dbt_project.yml").is_file()


def test_yaml_with_jinja_is_reported_not_skipped(tmp_path: Path) -> None:
    source = _shop_copy(tmp_path)
    (source / "models" / "marts" / "jinja.yml").write_text(
        "version: 2\nmodels:\n{% if target.type == 'snowflake' %}\n  - name: customers\n"
        "{% endif %}\n",
        encoding="utf-8",
    )
    _, report = _adopt_copy(source, tmp_path)
    assert any("models/marts/jinja.yml is not plain YAML" in note for note in report.notes)


def test_cli_notes_a_destination_phlo_will_not_find(lakehouse: Path) -> None:
    result = CliRunner().invoke(
        cli_adopt.adopt_cmd,
        [str(FIXTURE), "--into", "analytics/dbt", "--to", "trino", "--json"],
    )
    assert result.exit_code == 0, result.output
    notes = json.loads(result.stdout)["data"]["notes"]
    assert any("DBT_PROJECT_DIR=analytics/dbt" in note for note in notes)


def test_hook_lists_with_sql_entries_are_checked(tmp_path: Path) -> None:
    source = _shop_copy(tmp_path)
    project = source / "dbt_project.yml"
    project.write_text(
        project.read_text(encoding="utf-8").replace(
            "on-run-start:\n  - \"alter session set timezone = 'UTC'\"",
            "on-run-start:\n  - sql: \"alter session set query_tag = 'x'\"\n    transaction: true",
        ),
        encoding="utf-8",
    )
    _, report = _adopt_copy(source, tmp_path)
    assert "dbt_project.yml (on-run-start)" in [issue.source for issue in report.hand_port]


def test_trimmed_config_loses_its_database(tmp_path: Path) -> None:
    source = _shop_copy(tmp_path)
    model = source / "models" / "marts" / "order_statuses.sql"
    model.write_text(
        "{{- config(database='ANALYTICS', materialized='table') -}}\nselect 1 as id\n",
        encoding="utf-8",
    )
    destination, _ = _adopt_copy(source, tmp_path)
    adopted = (destination / "models" / "marts" / "order_statuses.sql").read_text(encoding="utf-8")
    assert adopted.startswith("{{- config(materialized='table') -}}")


def test_portability_lists_property_files_it_cannot_read(tmp_path: Path) -> None:
    source = _shop_copy(tmp_path)
    (source / "models" / "marts" / "jinja.yml").write_text(
        "models:\n{% if target.type == 'snowflake' %}\n  - name: customers\n{% endif %}\n",
        encoding="utf-8",
    )
    issues = adopt_module.project_hook_issues(
        source, read_project_config(source), read="snowflake", write="trino"
    )
    assert "models/marts/jinja.yml" in [issue.source for issue in issues]
