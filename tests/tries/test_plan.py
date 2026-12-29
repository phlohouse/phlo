"""A try runs the model and what its change reaches, and nothing that writes elsewhere."""

from __future__ import annotations

import pytest

from phlo.exceptions import PhloConfigError
from phlo.tries import plan_try
from tests.tries.conftest import model


def test_downstream_models_run_in_order_and_unrelated_ones_do_not() -> None:
    assets = [
        model("totals", "daily", "clean"),
        model("daily", "clean"),
        model("clean", "source"),
        model("other", "source"),
    ]

    plan = plan_try(assets, "clean")

    assert plan.keys == ["clean", "daily", "totals"]
    assert plan.not_run == ()


def test_an_asset_that_did_not_declare_support_is_left_out_with_its_readers() -> None:
    assets = [
        model("clean"),
        model("export", "clean", private=False),
        model("after_export", "export"),
    ]

    plan = plan_try(assets, "clean")

    assert plan.keys == ["clean"]
    assert plan.not_run == ("export",)


def test_the_model_itself_must_declare_support() -> None:
    with pytest.raises(PhloConfigError, match="cannot run on a private copy"):
        plan_try([model("load", private=False)], "load")


def test_a_short_name_finds_a_namespaced_asset_but_never_guesses_between_two() -> None:
    assert plan_try([model("shop.clean")], "clean").model == "shop.clean"
    assert plan_try([model("shop.clean"), model("web.clean")], "shop/clean").model == "shop.clean"
    with pytest.raises(PhloConfigError, match="shop.clean, web.clean"):
        plan_try([model("shop.clean"), model("web.clean")], "clean")
    with pytest.raises(PhloConfigError, match="no asset called 'nope'"):
        plan_try([model("clean")], "nope")


def test_several_models_are_planned_as_one_try() -> None:
    assets = [
        model("totals", "daily", "refunds"),
        model("refunds", "source"),
        model("daily", "source"),
        model("other", "source"),
    ]

    plan = plan_try(assets, "daily", "refunds", "daily")

    assert plan.models == ("daily", "refunds")
    assert sorted(plan.keys[:2]) == ["daily", "refunds"]
    assert plan.keys[2:] == ["totals"]
