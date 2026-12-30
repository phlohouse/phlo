"""Which domain a table is in, from its load, from what it is made of, or as someone said."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

import pytest

from phlo.capabilities.specs import AssetSpec
from phlo.domains import Placed, domains, domains_of_specs, same_domain

if TYPE_CHECKING:
    from pathlib import Path


def _load(key: str, group: str, **more: Any) -> Placed:
    return Placed(key, group=group, **more)


def _model(key: str, *inputs: str, group: str | None = "gold", **more: Any) -> Placed:
    return Placed(key, group=group, inputs=inputs, **more)


LOADS = [_load("orders", "shop"), _load("glucose", "diabetes")]


def test_a_table_is_in_the_domain_of_what_it_is_made_from() -> None:
    found = domains(
        [*LOADS, _model("daily", "orders"), _model("weekly", "daily"), _model("range", "glucose")]
    )
    assert found == {
        "orders": "Shop",
        "daily": "Shop",
        "weekly": "Shop",
        "glucose": "Diabetes",
        "range": "Diabetes",
    }


def test_a_table_of_two_domains_is_in_neither() -> None:
    both = _model("both", "orders", "glucose")
    assert "both" not in domains([*LOADS, both])
    # What is made from it draws on two domains as well, also beside a table of one of them.
    assert "after" not in domains([*LOADS, both, _model("after", "both", "orders")])
    # The folder it stands in can say which.
    named = _model("both", "orders", "glucose", group="diabetes")
    assert domains([*LOADS, named])["both"] == "Diabetes"


def test_a_folder_that_names_no_stage_says_it() -> None:
    assert domains([*LOADS, _model("a", "orders", group="finance")])["a"] == "Finance"
    assert domains([*LOADS, _model("a", "orders", group="Diabetes")])["a"] == "Diabetes"
    assert domains([_model("a", group="gold.finance")])["a"] == "Finance"


@pytest.mark.parametrize("group", ["raw", "Silver", "sling", "", None])
def test_a_stage_or_a_tool_is_no_domain(group: str | None) -> None:
    load = Placed("a", group=group, tools=frozenset({"sling"}))
    assert domains([load, _model("b", "a")]) == {}


def test_what_someone_said_wins_and_goes_on_to_what_is_made_from_it() -> None:
    said = _load("orders", "shop", said="Web Shop", declared="retail")
    found = domains([said, _load("carts", "web_shop"), _model("daily", "orders", "carts")])
    # One domain goes by one name, as the person wrote it.
    assert set(found.values()) == {"Web Shop"}
    assert domains([_load("orders", "shop", declared="retail")]) == {"orders": "Retail"}
    assert same_domain("web_shop", "Web Shop")


def test_tables_that_read_each_other_end() -> None:
    ring = [_model("a", "c", "orders"), _model("b", "a"), _model("c", "b"), _model("d", "d")]
    found = domains([*LOADS, *ring])
    assert (found["a"], found.get("d")) == ("Shop", None)


def test_a_long_chain_is_followed_to_its_start() -> None:
    chain = [_model(f"m{number}", f"m{number + 1}") for number in range(3000)]
    assert domains([*chain, _load("m3000", "shop")])["m0"] == "Shop"


def test_the_project_s_own_assets(tmp_path: Path) -> None:
    (tmp_path / "descriptions").mkdir()
    (tmp_path / "descriptions/glucose.yml").write_text("table: raw.glucose\ndomain: Health\n")
    specs = [
        AssetSpec("orders", "shop", None, tags={"asset_type": "ingestion"}),
        AssetSpec("glucose", "raw", None, metadata={"phlo/relation": "raw.glucose"}),
        AssetSpec("range", "gold", None, deps=["glucose"]),
        AssetSpec("rates", "raw", None, metadata={"domain": "finance"}),
    ]
    assert domains_of_specs(tmp_path, specs) == {
        "orders": "Shop",
        "glucose": "Health",
        "range": "Health",
        "rates": "Finance",
    }
