"""phlo follows columns through the SQL that dbt will run, before dbt runs it."""

from __future__ import annotations

import json
import os
from pathlib import Path
from types import SimpleNamespace

import pytest
from phlo.exceptions import PhloConfigError
from phlo.model_columns import followed

from phlo_dbt import project_queries, transformer
from phlo_dbt.column_lineage import extract_column_lineage
from phlo_dbt.model_queries import project_variables, queries_in
from phlo_dbt.plugin import DbtTransformationProvider
from phlo_dbt.project_queries import model_queries

_MACROS = {
    "macro.shop.masked": {
        "package_name": "shop",
        "name": "masked",
        "macro_sql": "{% macro masked(column) %}md5({{ column }}){% endmacro %}",
    },
    "macro.dbt.type_string": {
        "package_name": "dbt",
        "name": "type_string",
        "macro_sql": (
            "{% macro type_string() %}"
            "{{ return(adapter.dispatch('type_string', 'dbt')()) }}{% endmacro %}"
        ),
    },
    "macro.dbt.default__type_string": {
        "package_name": "dbt",
        "name": "default__type_string",
        "macro_sql": "{% macro default__type_string() %}varchar{% endmacro %}",
    },
}


def _model(name: str, sql: str, *reads: str, schema: str = "silver", **more) -> dict:
    columns = more.pop("columns", ())
    return {
        "resource_type": "model",
        "unique_id": f"model.shop.{name}",
        "package_name": "shop",
        "schema": schema,
        "name": name,
        "raw_code": sql,
        "depends_on": {"nodes": list(reads)},
        "columns": {column: {} for column in columns},
        **more,
    }


def _manifest(*models: dict) -> dict:
    return {
        "metadata": {"adapter_type": "duckdb", "project_name": "shop"},
        "macros": _MACROS,
        "sources": {
            "source.shop.raw.customers": {
                "resource_type": "source",
                "unique_id": "source.shop.raw.customers",
                "schema": "raw",
                "name": "customers",
                "source_name": "raw",
                "identifier": "customers",
                "columns": {"id": {}, "Email": {}},
            }
        },
        "nodes": {model["unique_id"]: model for model in models},
    }


_SOURCE = "source.shop.raw.customers"
_CUSTOMERS = "{{ source('raw', 'customers') }}"


def _pairs(manifest: dict) -> set[tuple[str, str]]:
    return {
        (
            f"{one['source_asset']}.{one['source_column']}",
            f"{one['target_asset']}.{one['target_column']}",
        )
        for one in extract_column_lineage(manifest)
    }


def _why(sql: str, *reads: str, **more) -> str | None:
    [query] = queries_in(_manifest(_model("it", sql, *(reads or (_SOURCE,)), **more)))
    return followed(query).why


def test_a_renamed_column_keeps_its_origin() -> None:
    manifest = _manifest(
        _model("contacts", f"select id, lower(email) as contact from {_CUSTOMERS}", _SOURCE),
        _model(
            "letters",
            "select 'Dear ' || contact as greeting from {{ ref('contacts') }}",
            "model.shop.contacts",
            schema="gold",
        ),
    )
    assert _pairs(manifest) == {
        ("raw.customers.id", "silver.contacts.id"),
        ("raw.customers.Email", "silver.contacts.contact"),
        ("silver.contacts.contact", "gold.letters.greeting"),
    }


def test_a_star_brings_the_columns_that_are_known() -> None:
    everything = _model("everything", f"select * from {_CUSTOMERS}", _SOURCE)
    assert _pairs(_manifest(everything)) == {
        ("raw.customers.id", "silver.everything.id"),
        ("raw.customers.Email", "silver.everything.email"),
    }


def test_the_sql_of_a_model_without_a_table_is_part_of_its_readers() -> None:
    step = _model(
        "step",
        f"select email as mail from {_CUSTOMERS}",
        _SOURCE,
        config={"materialized": "ephemeral"},
    )
    reader = _model("out", "select mail as m from {{ ref('step') }}", "model.shop.step")
    assert _pairs(_manifest(step, reader)) == {("raw.customers.Email", "silver.out.m")}


def test_macros_and_settings_are_filled_in() -> None:
    manifest = _manifest(
        _model(
            "it",
            "{{ config(materialized='table') }}{% set names = ['email'] %}select "
            "{% for name in names %}{{ masked(name) }} as {{ name }}_key, {% endfor %}"
            "cast(email as {{ dbt.type_string() }}) as {{ var('called') }} "
            f"from {_CUSTOMERS}",
            _SOURCE,
        )
    )
    [query] = queries_in(manifest, {"shop": {"called": "mail"}})
    made = followed(query).made
    assert made is not None
    assert set(made.columns) == {"email_key", "mail"}


def test_both_ways_to_run_an_incremental_model_count() -> None:
    manifest = _manifest(
        _model(
            "it",
            "select {% if is_incremental() %}email{% else %}id{% endif %} as x "
            f"from {_CUSTOMERS} {{% if is_incremental() %}}where id > 1{{% endif %}}",
            _SOURCE,
        )
    )
    assert {source for source, _ in _pairs(manifest)} == {
        "raw.customers.id",
        "raw.customers.Email",
    }


@pytest.mark.parametrize(
    ("sql", "why"),
    [
        (
            "{% set found = run_query('select 1') %}select {{ found.columns[0] }} as x from a",
            "what is in the database",
        ),
        ("select {{ not_a_macro(1) }} as x", "not_a_macro"),
        ("select {{ env_var('NOT_SET_ANYWHERE') }} as x", "NOT_SET_ANYWHERE"),
        ("{{ exceptions.raise_compiler_error('no') }}", "one of its macros reports"),
        ("", "no SQL"),
    ],
)
def test_what_phlo_cannot_fill_in_is_said(sql: str, why: str) -> None:
    assert why in str(_why(sql))


def test_a_python_model_is_followed_by_name() -> None:
    model = _model("scores", "def model(dbt, session): ...", _SOURCE, language="python")
    model["columns"] = {"id": {}, "score": {}}
    manifest = _manifest(model)
    [query] = queries_in(manifest)
    assert followed(query).why == "it is written in Python"
    [mapping] = extract_column_lineage(manifest)
    assert mapping == {
        "source_asset": "raw.customers",
        "source_column": "id",
        "target_asset": "silver.scores",
        "target_column": "id",
        "source_type": "dbt_heuristic",
    }


def _project(root: Path, manifest: dict | None) -> Path:
    (root / "dbt_project.yml").write_text("name: shop\nvars: {called: mail}\n")
    (root / "target").mkdir(exist_ok=True)
    if manifest is not None:
        (root / "target/manifest.json").write_text(json.dumps(manifest))
    return root


def test_a_manifest_that_cannot_be_read_is_an_error(tmp_path: Path) -> None:
    (tmp_path / "manifest.json").write_text("{")
    with pytest.raises(PhloConfigError, match="not a manifest that dbt wrote"):
        DbtTransformationProvider().get_column_lineage(tmp_path / "manifest.json")


def test_models_are_read_again_only_when_they_changed(tmp_path: Path) -> None:
    project = _project(tmp_path, _manifest(_model("a", f"select id from {_CUSTOMERS}", _SOURCE)))
    first = model_queries([project])
    assert model_queries([project]) is first

    _project(tmp_path, _manifest(_model("b", f"select email from {_CUSTOMERS}", _SOURCE)))
    os.utime(tmp_path / "target/manifest.json", (1, 1))
    assert [one.table for one in model_queries([project])] == ["silver.b"]


def test_models_that_dbt_cannot_read_are_an_error(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def broken(*_args, problems: list[str], **_more) -> bool:
        problems.append("a bracket is missing")
        return False

    monkeypatch.setattr(transformer, "ensure_compiled", broken)
    monkeypatch.setattr(project_queries, "ensure_compiled", broken)
    with pytest.raises(PhloConfigError, match="a bracket is missing"):
        model_queries([_project(tmp_path, None)])
    with pytest.raises(ValueError, match="a bracket is missing"):
        transformer.read_models(tmp_path, tmp_path)
    assert project_variables(tmp_path / "elsewhere") == {}


def test_a_build_first_has_the_engine_hide_what_labels_hide(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    order: list[str] = []
    monkeypatch.setattr(
        transformer, "follow_labels_before_build", lambda read_models: order.append("rules")
    )
    build = transformer.DbtTransformer(
        context=None,
        logger=SimpleNamespace(**dict.fromkeys(("info", "debug", "warning", "error"), print)),
        project_dir=_project(tmp_path, None),
        profiles_dir=tmp_path,
        dbt_executable="dbt",
    )
    monkeypatch.setattr(build, "_profiles_for", lambda *_args: tmp_path)

    def run(*_args):
        order.append("build")
        raise RuntimeError("enough")

    monkeypatch.setattr(build, "_run_build", run)
    assert build.run_transform().status == "failure"
    assert order == ["rules", "build"]
