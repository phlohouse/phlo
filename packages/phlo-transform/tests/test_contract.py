"""``phlo transform contract``: a contract from the columns a model has."""

import json
import tomllib
from pathlib import Path
from types import SimpleNamespace

import pytest
from click.testing import CliRunner

from phlo_transform import cli_plugin, contract
from phlo_transform.contract import contract_type
from phlo_transform.workspace import TransformWorkspace, WorkspaceModel

CONTRACT = "contracts/gold.daily_sales.toml"
BEFORE = '# Ours.\n[transform]\ndefault_materialization = "table"\n'


@pytest.fixture
def shop(tmp_path, monkeypatch):
    """A workspace with one model, whose city the engine has no type for."""
    (tmp_path / "phlo.toml").write_text(BEFORE, encoding="utf-8")
    model = WorkspaceModel(
        id="model://gold/daily_sales",
        name="gold.daily_sales",
        namespace="gold",
        materialization="table",
        target="lake.gold.daily_sales",
        version="1",
        path=None,
        tags=(),
        depends_on=(),
        sources=(),
    )
    workspace = TransformWorkspace(tmp_path, Path("engine"), (model,), (), ())
    columns = [
        {"name": "sold_on", "data_type": "DATE"},
        {"name": "city", "data_type": "UNKNOWN"},
        {"name": "tags", "data_type": "UNKNOWN"},
    ]
    monkeypatch.setattr(cli_plugin, "_settings", lambda: None)
    monkeypatch.setattr(cli_plugin, "_require_workspace", lambda _: workspace)
    monkeypatch.setattr(
        contract,
        "run_json",
        lambda *_, **__: ({"model": {"model": {"columns": columns}}}, None),
    )
    asked = []

    def query(argv, **_):
        asked.append(argv[-1])
        found = [{"name": "city", "type": "varchar(20)"}, {"name": "tags", "type": "json"}]
        return SimpleNamespace(stdout=json.dumps({"data": {"columns": found}}))

    monkeypatch.setattr(contract.subprocess, "run", query)
    return SimpleNamespace(root=tmp_path, asked=asked)


def run(*args):
    return CliRunner().invoke(cli_plugin.transform_group, ["contract", *args])


def test_it_adds_the_columns_and_keeps_the_rest(shop):
    result = run("daily_sales")

    assert result.exit_code == 0, result.output
    assert (shop.root / "phlo.toml").read_text(encoding="utf-8") == BEFORE
    text = (shop.root / CONTRACT).read_text(encoding="utf-8")
    assert tomllib.loads(text)["model"]["gold.daily_sales"] == {
        "contract": {"enforced": True},
        "columns": {"sold_on": {"type": "date"}, "city": {"type": "varchar"}, "tags": {}},
    }
    assert shop.asked == ["select * from gold.daily_sales"]
    assert "No type is known for: tags" in result.output


@pytest.mark.parametrize("built", [True, False])
def test_a_star_that_the_engine_cannot_read_takes_its_columns_from_the_table(
    shop, monkeypatch, built
):
    """The engine names `seen` only, since it does not know what is in raw.sales."""
    detail = {
        "columns": [{"name": "seen", "data_type": "DATE"}],
        "limitations": ["schema for source `raw.sales` is unknown"],
        "sql": "select *, current_date as seen from raw.sales",
    }
    monkeypatch.setattr(contract, "run_json", lambda *_, **__: ({"model": {"model": detail}}, None))
    found = [{"name": "city", "type": "varchar"}, {"name": "seen", "type": "date"}]
    answer = {"data": {"columns": found}} if built else {"data": None}
    monkeypatch.setattr(
        contract.subprocess,
        "run",
        lambda *_, **__: SimpleNamespace(stdout=json.dumps(answer)),
    )

    result = run("daily_sales", "--dry-run")

    if built:
        assert 'city = { type = "varchar" }\nseen = { type = "date" }' in result.output
    else:
        assert "nothing tells which columns" in result.output


def test_a_comment_at_the_end_stays_above_the_contract(shop):
    path = shop.root / CONTRACT
    path.parent.mkdir()
    path.write_text("# For finance.\n", encoding="utf-8")

    assert run("daily_sales").exit_code == 0

    added = path.read_text(encoding="utf-8")
    assert added.startswith('# For finance.\n[model."gold.daily_sales".contract]\n')


def test_a_dry_run_writes_nothing(shop):
    result = run("gold.daily_sales", "--dry-run")

    assert 'city = { type = "varchar" }' in result.output
    assert not (shop.root / CONTRACT).exists()


@pytest.mark.parametrize("file", ["phlo.toml", "contracts/sales/mine.toml"])
def test_a_contract_that_is_there_is_left_alone(shop, file):
    path = shop.root / file
    path.parent.mkdir(parents=True, exist_ok=True)
    mine = '[model."gold.daily_sales".columns]\nsold_on = { type = "date" }\n'
    path.write_text(mine, encoding="utf-8")

    result = run("gold.daily_sales")

    assert result.exit_code != 0
    assert "Columns that it leaves out: city, tags" in result.output
    assert f"take its lines out of {file} first" in result.output
    assert not (shop.root / CONTRACT).exists()
    assert path.read_text(encoding="utf-8") == mine


def test_an_unknown_model_is_an_error(shop):
    result = run("gold.nothing")

    assert result.exit_code != 0
    assert "there is no model called gold.nothing" in result.output


@pytest.mark.parametrize(
    ("name", "expected"),
    [
        ("DECIMAL(38,2)", "decimal"),
        ("numeric(4)", "decimal"),
        ("timestamp(6) with time zone", "timestamp with time zone"),
        ("TIMESTAMP", "timestamp"),
        ("array(varchar)", "array"),
        ("HUGEINT", None),
        ("UNKNOWN", None),
    ],
)
def test_types_are_spelled_the_engines_way(name, expected):
    assert contract_type(name) == expected
