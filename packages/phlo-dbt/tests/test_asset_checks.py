"""Tests dbt-test to Dagster asset-check translation.

Same-type tests and relationships attached to one model must map to distinct,
stable asset check names so specs and run results refer to the same identity.
"""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from phlo_dbt.asset_checks import (
    dbt_asset_check_index,
    dbt_asset_check_names,
    dbt_asset_check_specs,
    dbt_asset_outcomes,
    extract_dbt_asset_checks,
    seeds_read_by_tests,
)
from phlo_dbt.translator import DbtSpecTranslator


def test_dbt_test_specs_and_results_share_unique_attached_node_identity() -> None:
    """Same-type tests and relationships use distinct names on their owning model."""
    manifest = {
        "nodes": {
            "model.retail.sales_facts": {"name": "sales_facts", "resource_type": "model"},
            "model.retail.product_dimension": {
                "name": "product_dimension",
                "resource_type": "model",
            },
            "test.retail.not_null_sales_facts_line_id": {
                "name": "not_null_sales_facts_line_id",
                "resource_type": "test",
                "test_metadata": {"name": "not_null"},
                "depends_on": {"nodes": ["model.retail.sales_facts"]},
            },
            "test.retail.not_null_sales_facts_net_amount": {
                "name": "not_null_sales_facts_net_amount",
                "resource_type": "test",
                "test_metadata": {"name": "not_null"},
                "depends_on": {"nodes": ["model.retail.sales_facts"]},
            },
            "test.retail.relationships_sales_facts_product_id": {
                "name": "relationships_sales_facts_product_id",
                "resource_type": "test",
                "test_metadata": {"name": "relationships"},
                "attached_node": "model.retail.sales_facts",
                "depends_on": {
                    "nodes": ["model.retail.product_dimension", "model.retail.sales_facts"]
                },
            },
        }
    }
    run_results = {
        "results": [
            {"unique_id": unique_id, "status": "pass"}
            for unique_id in (
                "test.retail.not_null_sales_facts_line_id",
                "test.retail.not_null_sales_facts_net_amount",
                "test.retail.relationships_sales_facts_product_id",
            )
        ]
    }

    translator = DbtSpecTranslator()
    specs = dbt_asset_check_specs(manifest, translator=translator)
    results = extract_dbt_asset_checks(
        run_results, manifest, translator=translator, partition_key="2025-01-01"
    )

    expected_names = {
        "dbt__not_null__sales_facts__not_null_sales_facts_line_id",
        "dbt__not_null__sales_facts__not_null_sales_facts_net_amount",
        "dbt__relationships__sales_facts__relationships_sales_facts_product_id",
    }
    assert {(spec.asset_key, spec.name) for spec in specs} == {
        ("sales_facts", name) for name in expected_names
    }
    assert {(result.asset_key, result.check_name) for result in results} == {
        ("sales_facts", name) for name in expected_names
    }
    assert dbt_asset_check_names(manifest, asset_key="sales_facts", translator=translator) == [
        "not_null_sales_facts_line_id",
        "not_null_sales_facts_net_amount",
        "relationships_sales_facts_product_id",
    ]
    assert (
        dbt_asset_check_names(manifest, asset_key="product_dimension", translator=translator) == []
    )


def test_check_index_keeps_selector_duplicates_and_spec_order() -> None:
    """Invalid owners are skipped; fallback ownership and spec dedup stay independent."""
    manifest = {
        "nodes": {
            "model.p.a": {"resource_type": "model", "name": "a"},
            "seed.p.b": {"resource_type": "seed", "name": "b"},
            "snapshot.p.c": {"resource_type": "snapshot", "name": "c"},
            "test.p.first": {
                "name": " repeated ",
                "test_metadata": {"name": "unique"},
                "depends_on": {"nodes": ["seed.p.b", "model.p.a"]},
            },
            "test.p.seed": {
                "name": "seed_test",
                "tags": ["warn"],
                "test_metadata": {"name": "unique"},
                "depends_on": {"nodes": ["seed.p.b"]},
            },
            "test.p.duplicate": {
                "name": " repeated ",
                "tags": ["warn"],
                "test_metadata": {"name": "unique"},
                "attached_node": "model.p.a",
            },
            "test.p.unnamed": {"attached_node": "snapshot.p.c"},
            "test.p.empty": {"name": "", "attached_node": "model.p.a"},
            "test.p.whitespace": {"name": " ", "attached_node": "seed.p.b"},
            "test.p.fallback": {
                "name": "fallback",
                "attached_node": "model.p.missing",
                "depends_on": {"nodes": ["snapshot.p.c"]},
            },
            "test.p.missing": {"name": "missing", "attached_node": "model.p.missing"},
            "test.p.invalid": [],
            "test.p.bad_deps": {"depends_on": []},
        }
    }
    translator = DbtSpecTranslator(key_prefix="p")
    specs, names = dbt_asset_check_index(manifest, translator=translator)
    assert names == {
        "p.a": (" repeated ", " repeated "),
        "p.b": ("seed_test", " "),
        "p.c": ("fallback",),
    }
    assert [spec.asset_key for spec in specs] == ["p.a", "p.b", "p.c", "p.a", "p.b", "p.c"]
    assert specs[0].blocking is True
    assert specs[1].blocking is False
    for key, selectors in names.items():
        assert list(selectors) == dbt_asset_check_names(
            manifest, asset_key=key, translator=translator
        )
    assert specs == dbt_asset_check_specs(manifest, translator=translator)


def _unit_test_manifest() -> dict:
    return {
        "nodes": {
            "model.p.a": {"name": "a", "resource_type": "model"},
            "model.p.b": {"name": "b", "resource_type": "model"},
        },
        "unit_tests": {
            "unit_test.p.a.a_doubles": {
                "name": "a_doubles",
                "model": "a",
                "depends_on": {"nodes": ["model.p.a"]},
            },
            "unit_test.p.b.orphan": {"name": "orphan", "model": "missing"},
        },
    }


def test_unit_tests_are_selected_with_their_model() -> None:
    _, names = dbt_asset_check_index(_unit_test_manifest(), translator=DbtSpecTranslator())
    assert names == {"a": ("unit_test:a_doubles",)}
    assert dbt_asset_check_names(
        _unit_test_manifest(), asset_key="a", translator=DbtSpecTranslator()
    ) == ["unit_test:a_doubles"]


def test_a_failed_model_carries_dbts_own_message_and_a_built_one_its_rows() -> None:
    from types import SimpleNamespace

    from phlo_dbt.asset_checks import dbt_asset_outcomes

    outcomes = dbt_asset_outcomes(
        {
            "results": [
                {
                    "unique_id": "model.p.a",
                    "status": "error",
                    "message": "\x1b[31mDatabase Error\x1b[0m in model a\n  Column 'x' not found",
                },
                {
                    "unique_id": "model.p.b",
                    "status": "success",
                    "execution_time": 1.5,
                    "adapter_response": {"rows_affected": 4684},
                },
            ]
        },
        _unit_test_manifest() | {"unit_tests": {}},
        selected=frozenset({"a", "b"}),
        translator=DbtSpecTranslator(),
        runtime=SimpleNamespace(partition_key=None, run_id="r"),
        target="dev",
        error="dbt build failed with exit code 1",
    )

    assert outcomes["a"][-1].metadata["dbt_metadata"]["error"] == (
        "Database Error in model a: Column 'x' not found"
    )
    built = outcomes["b"][-1].metadata
    assert (built["rows_out"], built["transform_duration_ms"]) == (4684, 1500)


def test_a_seed_that_cannot_be_loaded_says_why_and_how_to_replace_its_table() -> None:
    from types import SimpleNamespace

    from phlo_dbt.asset_checks import dbt_asset_outcomes

    said = "Runtime Error in seed countries (seeds/countries.csv)\n  Invalid Input\n  More"

    def reason(tags: dict[str, str]) -> str:
        outcomes = dbt_asset_outcomes(
            {"results": [{"unique_id": "seed.p.c", "status": "error", "message": said}]},
            {"nodes": {"seed.p.c": {"name": "countries", "resource_type": "seed"}}},
            selected=frozenset({"countries"}),
            translator=DbtSpecTranslator(),
            runtime=SimpleNamespace(partition_key=None, run_id="r", tags=tags),
            target="dev",
            error="dbt build failed",
        )
        return outcomes["countries"][-1].metadata["dbt_metadata"]["error"]

    first = "Runtime Error in seed countries (seeds/countries.csv): Invalid Input"
    assert reason({}).splitlines() == [
        f"{first} If the columns of the file changed, replace the table with "
        "`phlo materialize countries --full-refresh`",
        "  More",
    ]
    assert reason({"phlo/full_refresh_asset": "countries"}) == f"{first}\n  More"


def test_a_failing_unit_test_fails_its_model() -> None:
    from types import SimpleNamespace

    from phlo_dbt.asset_checks import dbt_asset_outcomes

    run_results = {
        "results": [
            {
                "unique_id": "unit_test.p.a.a_doubles",
                "status": "fail",
                "message": "\x1b[32mactual\x1b[0m differs from expected\n",
            },
            {"unique_id": "model.p.a", "status": "skipped"},
            {"unique_id": "model.p.b", "status": "success"},
        ]
    }
    outcomes = dbt_asset_outcomes(
        run_results,
        _unit_test_manifest(),
        selected=frozenset({"a", "b"}),
        translator=DbtSpecTranslator(),
        runtime=SimpleNamespace(partition_key=None, run_id="r"),
        target="dev",
        error="dbt invocation failed",
    )
    (failed,) = outcomes["a"]
    assert failed.status == "failure"
    assert failed.metadata["dbt_metadata"]["error"] == (
        "dbt unit test a_doubles failed: actual differs from expected"
    )
    assert outcomes["b"][-1].status == "success"


def test_a_failed_data_test_shows_its_rows(monkeypatch) -> None:
    from types import SimpleNamespace

    from phlo_dbt import asset_checks

    monkeypatch.setattr(
        asset_checks, "failed_rows", lambda sql, _root: [{"id": 7}] if sql == "select 7" else []
    )
    check = SimpleNamespace(
        check_name="not_null_id",
        metadata={"status": "fail", "failed_count": 12, "query_or_sql": "select 7"},
    )

    text = asset_checks._failure_text({"status": "success"}, [check], [])

    assert text is not None
    assert text.endswith("\nRows that failed not_null_id (first 1 of 12):\n  id=7")


def _outcomes(manifest: dict, results: list[dict], selected: set[str]) -> dict:
    return dbt_asset_outcomes(
        run_results={"results": results},
        manifest=manifest,
        selected=frozenset(selected),
        translator=DbtSpecTranslator(),
        runtime=SimpleNamespace(partition_key=None, run_id="run"),
        target="dev",
        error=None,
    )


@pytest.mark.parametrize("tags", [[], ["blocking"]])
def test_a_test_that_dbt_only_warns_about_blocks_only_with_the_tag(tags) -> None:
    manifest = {
        "nodes": {
            "model.p.orders": {"resource_type": "model", "name": "orders"},
            "test.p.not_null": {
                "resource_type": "test",
                "name": "not_null_orders_id",
                "config": {"severity": "warn"},
                "tags": tags,
                "test_metadata": {"name": "not_null"},
                "attached_node": "model.p.orders",
            },
        }
    }

    (spec,) = dbt_asset_check_specs(manifest, translator=DbtSpecTranslator())
    outcomes = _outcomes(
        manifest,
        [
            {"unique_id": "model.p.orders", "status": "success"},
            {"unique_id": "test.p.not_null", "status": "warn", "failures": 1},
        ],
        {"orders"},
    )

    (check,) = [item for item in outcomes["orders"] if hasattr(item, "passed")]
    (built,) = [item for item in outcomes["orders"] if not hasattr(item, "passed")]
    assert spec.blocking is bool(tags)
    assert (check.passed, check.severity) == (False, spec.severity)
    assert built.status == ("failure" if tags else "success")


def test_an_ephemeral_model_succeeds_without_a_dbt_result() -> None:
    manifest = {
        "nodes": {
            "model.p.eph": {
                "resource_type": "model",
                "name": "eph",
                "config": {"materialized": "ephemeral"},
            }
        }
    }

    result = _outcomes(manifest, [], {"eph"})["eph"][-1]

    assert (result.status, result.metadata["dbt_status"]) == ("success", "ephemeral")


def _model(name: str, *reads: str, kind: str = "model") -> dict:
    return {"resource_type": kind, "name": name, "depends_on": {"nodes": list(reads)}}


def test_a_test_of_two_models_belongs_to_the_one_built_last() -> None:
    """It fails when it runs after the first one, before the other is there."""
    manifest = {
        "nodes": {
            "model.p.stg": _model("stg"),
            "model.p.mid": _model("mid", "model.p.stg"),
            "model.p.mart": _model("mart", "model.p.mid"),
            "test.p.totals": _model("totals", "model.p.stg", "model.p.mart", kind="test"),
        }
    }

    (spec,) = dbt_asset_check_specs(manifest, translator=DbtSpecTranslator())

    assert spec.asset_key == "mart"


def test_seeds_that_a_models_tests_read_are_known() -> None:
    manifest = {
        "nodes": {
            "seed.p.countries": _model("countries", kind="seed"),
            "model.p.orders": _model("orders"),
            "test.p.related": {
                **_model("related", "seed.p.countries", "model.p.orders", kind="test"),
                "attached_node": "model.p.orders",
            },
            "test.p.of_seed": {
                **_model("of_seed", "seed.p.countries", kind="test"),
                "attached_node": "seed.p.countries",
            },
        }
    }

    assert seeds_read_by_tests(manifest, translator=DbtSpecTranslator()) == {
        "orders": ["countries"]
    }
