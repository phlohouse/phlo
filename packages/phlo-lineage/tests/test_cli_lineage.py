"""Tests the lineage CLI: asset name resolution against lineage graph
nodes and the show-lineage output."""

import json
from types import SimpleNamespace

import pytest
from click.testing import CliRunner

from phlo_lineage.cli_lineage import _resolve_asset_name, lineage_group, show_lineage
from phlo_lineage.graph import LineageGraph, _build_lineage_from_store


def test_resolve_asset_name_maps_dlt_asset_to_raw_table_node() -> None:
    graph = LineageGraph()
    graph.add_asset("raw.orders")

    resolved_name, matches = _resolve_asset_name(graph, "dlt_orders")

    assert resolved_name == "raw.orders"
    assert matches == ["raw.orders"]


def test_resolve_asset_name_keeps_ambiguous_dlt_table_matches_unresolved() -> None:
    graph = LineageGraph()
    graph.add_asset("raw.orders")
    graph.add_asset("archive.orders")

    resolved_name, matches = _resolve_asset_name(graph, "dlt_orders")

    assert resolved_name is None
    assert sorted(matches) == ["archive.orders", "raw.orders"]


def test_a_dlt_asset_is_its_table_when_the_source_has_the_same_name(monkeypatch) -> None:
    graph = LineageGraph()
    graph.add_edge("orders", "raw.orders")

    assert _resolve_asset_name(graph, "dlt_orders") == ("raw.orders", ["raw.orders"])

    monkeypatch.setattr("phlo_lineage.cli_lineage.get_lineage_graph", lambda: graph)
    assert CliRunner().invoke(show_lineage, ["missing"]).exit_code == 1


def test_show_lineage_renders_direction_labels(monkeypatch) -> None:
    graph = LineageGraph()
    graph.add_edge("raw.orders", "stg_orders")
    monkeypatch.setattr("phlo_lineage.cli_lineage.get_lineage_graph", lambda: graph)

    result = CliRunner().invoke(show_lineage, ["dlt_orders", "--direction", "both"])

    assert result.exit_code == 0
    assert "[downstream]" in result.output


@pytest.mark.parametrize("direction", ["upstream", "downstream"])
def test_column_lineage_reports_database_failure(monkeypatch, direction: str) -> None:
    def failing(*_args, **_kwargs):
        raise RuntimeError("database down")

    class FailingStore:
        def __init__(self, _connection_string: str) -> None:
            pass

    setattr(FailingStore, f"get_{direction}_columns", failing)

    monkeypatch.setattr(
        "phlo_lineage.store.resolve_lineage_db_url_with_postgres_fallback",
        lambda: "postgresql://lineage",
    )
    monkeypatch.setattr("phlo_lineage.store.LineageStore", FailingStore)

    result = CliRunner().invoke(lineage_group, ["column", direction, "missing_asset"])

    assert result.exit_code != 0
    assert "could not query column lineage" in result.output
    assert "Check that the lineage database is running and reachable." in result.output
    assert "Run: phlo services status postgres" in result.output
    assert "Traceback" not in result.output


def _row(**fields):
    from types import SimpleNamespace

    return SimpleNamespace(source_type="dbt_heuristic", **fields)


@pytest.mark.parametrize("direction", ["upstream", "downstream"])
def test_column_lineage_json_lists_the_mappings(monkeypatch, direction: str) -> None:
    row = _row(
        source_asset="raw.orders",
        source_column="id",
        target_asset="stg.orders",
        target_column="order_id",
    )

    class Store:
        def __init__(self, _connection_string: str) -> None:
            pass

        def get_upstream_columns(self, *_args, **_kwargs):
            return [row]

        get_downstream_columns = get_upstream_columns

    monkeypatch.setattr(
        "phlo_lineage.store.resolve_lineage_db_url_with_postgres_fallback",
        lambda: "postgresql://lineage",
    )
    monkeypatch.setattr("phlo_lineage.store.LineageStore", Store)

    result = CliRunner().invoke(lineage_group, ["column", direction, "stg.orders", "--json"])

    assert result.exit_code == 0, result.output
    document = json.loads(result.output)["data"]
    assert document["asset"] == "stg.orders"
    assert document[direction][0]["target_column"] == "order_id"


@pytest.mark.parametrize("direction", ["upstream", "downstream"])
def test_column_lineage_without_a_database_is_an_error(monkeypatch, direction: str) -> None:
    monkeypatch.setattr(
        "phlo_lineage.store.resolve_lineage_db_url_with_postgres_fallback", lambda: None
    )

    result = CliRunner().invoke(lineage_group, ["column", direction, "stg.orders"])

    assert result.exit_code == 1
    assert "No lineage database configured" in result.output


def test_export_json_reports_the_written_file(monkeypatch, tmp_path) -> None:
    graph = LineageGraph()
    graph.add_edge("raw.orders", "stg_orders")
    monkeypatch.setattr("phlo_lineage.cli_lineage.get_lineage_graph", lambda: graph)
    target = tmp_path / "lineage.dot"

    result = CliRunner().invoke(
        lineage_group, ["export", "stg_orders", "--output", str(target), "--json"]
    )

    assert result.exit_code == 0, result.output
    assert json.loads(result.output)["data"]["written"] == str(target)
    assert target.exists()


def test_export_of_an_empty_graph_is_an_error(monkeypatch, tmp_path) -> None:
    monkeypatch.setattr("phlo_lineage.cli_lineage.get_lineage_graph", lambda: LineageGraph())

    result = CliRunner().invoke(
        lineage_group, ["export", "x", "--output", str(tmp_path / "out.dot")]
    )

    assert result.exit_code == 1
    assert "Lineage graph is empty" in result.output


def test_import_dbt_json_reports_the_count(monkeypatch, tmp_path) -> None:
    manifest = tmp_path / "manifest.json"
    manifest.write_text("{}")

    class Provider:
        def get_column_lineage(self, given):
            assert given == manifest
            return [{"source_column": "email"}, {"source_column": "phone"}]

    monkeypatch.setattr(
        "phlo_lineage.cli_lineage.entry_points",
        lambda group: [SimpleNamespace(load=lambda: Provider)],
    )
    monkeypatch.setattr(
        "phlo_lineage.cli_lineage.enforce_surface_mutation_authorization", lambda *a, **k: None
    )
    monkeypatch.setattr(
        "phlo_lineage.store.resolve_lineage_db_url_with_postgres_fallback",
        lambda: "postgresql://lineage",
    )
    monkeypatch.setattr(
        "phlo_lineage.lineage_sink.PhloLineageSink.record_column_lineage",
        lambda _self, mappings: len(mappings),
    )

    result = CliRunner().invoke(
        lineage_group, ["column", "import-dbt", "--manifest", str(manifest), "--json"]
    )

    assert result.exit_code == 0, result.output
    assert json.loads(result.output)["data"] == {"imported": 2}


def test_import_dbt_without_the_file_fails(monkeypatch, tmp_path) -> None:
    monkeypatch.setattr(
        "phlo_lineage.cli_lineage.enforce_surface_mutation_authorization", lambda *a, **k: None
    )
    missing = str(tmp_path / "manifest.json")
    result = CliRunner().invoke(lineage_group, ["column", "import-dbt", "--manifest", missing])
    assert result.exit_code == 1
    assert "There is no file" in result.output


def _shop_graph() -> LineageGraph:
    graph = LineageGraph()
    graph.add_edge("raw.events", "totals")
    graph.add_edge("totals", "report")
    graph.add_edge("raw.users", "people")
    graph.assets["totals"].status = "success"
    return graph


@pytest.mark.parametrize("file_format", ["dot", "mermaid", "json"])
def test_export_holds_only_the_named_asset_and_its_relatives(
    monkeypatch, tmp_path, file_format: str
) -> None:
    monkeypatch.setattr("phlo_lineage.cli_lineage.get_lineage_graph", _shop_graph)
    target = tmp_path / "out"

    result = CliRunner().invoke(
        lineage_group, ["export", "totals", "--format", file_format, "--output", str(target)]
    )

    assert result.exit_code == 0, result.output
    written = target.read_text()
    for name in ("raw.events", "totals", "report"):
        assert name in written
    assert "raw.users" not in written
    assert "people" not in written


def test_export_of_an_unknown_asset_is_an_error(monkeypatch, tmp_path) -> None:
    monkeypatch.setattr("phlo_lineage.cli_lineage.get_lineage_graph", _shop_graph)
    target = tmp_path / "out"

    result = CliRunner().invoke(lineage_group, ["export", "nothing", "--output", str(target)])

    assert result.exit_code != 0
    assert not target.exists()


def test_impact_counts_direct_and_indirect_assets() -> None:
    impact = _shop_graph().get_impact("raw.events")

    assert impact["direct_count"] == 1
    assert impact["indirect_count"] == 1


def test_mermaid_keeps_names_that_differ_only_in_punctuation_apart() -> None:
    graph = LineageGraph()
    graph.add_edge("raw.events", "raw_events")

    drawing = graph.to_mermaid()

    assert 'n0["raw.events"]' in drawing
    assert 'n1["raw_events"]' in drawing
    assert "n0 --> n1" in drawing


def test_tree_marks_only_a_known_status() -> None:
    tree = _shop_graph().to_ascii_tree("raw.events", direction="downstream")

    assert "[✓] totals" in tree
    assert "├── report" in tree
    assert "unknown" not in tree


def test_stored_lineage_joins_a_load_to_the_models_that_read_its_table(monkeypatch) -> None:
    class Store:
        def __init__(self, _connection_string: str) -> None:
            pass

        def list_asset_nodes(self) -> list[dict[str, object]]:
            names = ["events", "sha256:ab", "raw.events", "dlt_events", "clean_events"]
            return [{"asset_key": name} for name in names]

        def list_asset_edges(self) -> list[dict[str, object]]:
            read = {"tables_read": {"clean_events": {"dlt_events": ["raw.events"]}}}
            return [
                {"source_asset": "sha256:ab", "target_asset": "raw.events", "metadata": {}},
                {"source_asset": "events", "target_asset": "sha256:ab", "metadata": None},
                {"source_asset": "dlt_events", "target_asset": "clean_events", "metadata": read},
            ]

    monkeypatch.setattr("phlo_lineage.graph.LineageStore", Store)
    monkeypatch.setattr(
        "phlo_lineage.graph.resolve_lineage_db_url_with_postgres_fallback", lambda: "postgresql://x"
    )

    graph = _build_lineage_from_store()

    assert graph.get_upstream("clean_events") == {"raw.events", "dlt_events", "events"}
    assert graph.get_downstream("raw.events") == {"clean_events"}
    assert "sha256:ab" not in graph.assets


def _orders_graph() -> LineageGraph:
    graph = LineageGraph()
    graph.add_edge("raw.orders", "silver.stg_orders")
    graph.add_edge("silver.stg_orders", "gold.fct_orders")
    return graph


@pytest.fixture
def run(monkeypatch):
    """Run a lineage command over three tables."""
    graph = _orders_graph()
    graph.assets["gold.fct_orders"].asset_type = "publish"
    graph.assets["gold.fct_orders"].status = "failure"
    graph.assets["raw.orders"].asset_type = "ingestion"
    monkeypatch.setattr("phlo_lineage.cli_lineage.get_lineage_graph", lambda: graph)
    return lambda *arguments: CliRunner().invoke(lineage_group, list(arguments))


@pytest.mark.parametrize(
    ("given", "found"),
    [
        ("raw/orders", ("raw.orders", ["raw.orders"])),
        ("fct_orders", ("gold.fct_orders", ["gold.fct_orders"])),
        ("orders", (None, ["raw.orders", "old.orders"])),
        ("rders", (None, [])),
        ("dlt_nothing", (None, [])),
        ("shop.raw.orders", (None, [])),
    ],
)
def test_an_asset_is_found_by_the_end_of_its_name(given: str, found) -> None:
    graph = LineageGraph()
    for name in ("raw.orders", "old.orders", "gold.fct_orders"):
        graph.add_asset(name)

    assert _resolve_asset_name(graph, given) == found


def test_inspect_goes_as_far_as_it_is_told(run) -> None:
    near = json.loads(
        run("inspect", "raw.orders", "--direction", "downstream", "--depth", "1", "--json").stdout
    )
    far = json.loads(run("inspect", "raw.orders", "--json").stdout)

    assert (near["asset"], near["direction"], near["depth"]) == ("raw.orders", "downstream", 1)
    assert "silver.stg_orders" in near["tree"] and "gold.fct_orders" not in near["tree"]
    assert "gold.fct_orders" in far["tree"] and far["depth"] is None
    assert "raw.orders  up to 1 step away" in run("inspect", "raw.orders", "--depth", "1").output


@pytest.mark.parametrize("command", ["inspect", "impact"])
def test_a_name_that_fits_two_assets_or_none_says_so(run, command: str) -> None:
    from phlo_lineage import cli_lineage

    cli_lineage.get_lineage_graph().add_asset("old.orders")

    two = run(command, "orders")
    assert two.exit_code == 1
    assert "Candidates: " in two.output
    assert "raw.orders" in two.output and "old.orders" in two.output
    assert "silver.stg_orders" not in two.output
    none = run(command, "nothing")
    assert none.exit_code == 1 and "asset 'nothing' not found" in none.output
    program = run(command, "orders", "--json")
    assert program.exit_code == 1
    assert "asset 'orders' not found in the lineage graph" in program.output


def test_impact_tells_near_from_far_and_warns_of_published_data(run) -> None:
    said = json.loads(run("impact", "raw.orders", "--json").stdout)
    assert (said["directly_affected"], said["indirectly_affected"]) == (1, 1)
    assert said["publishing_affected"] is True
    assert {one["name"]: one["type"] for one in said["affected_assets"]} == {
        "gold.fct_orders": "publish",
        "silver.stg_orders": "unknown",
    }
    shown = run("impact", "raw.orders").output
    assert shown == (
        "! A change of raw.orders reaches 2 assets\n\n"
        "  Directly         1\n"
        "  Through others   1\n"
        "  Published data   changes too\n\n"
        "  gold.fct_orders (publish)\n"
        "  silver.stg_orders\n"
    )

    last = run("impact", "gold.fct_orders").output
    assert last == "✓ Nothing else is built from gold.fct_orders\n"


def test_status_counts_what_the_graph_holds(run, monkeypatch) -> None:
    graph = _orders_graph()
    said = json.loads(run("status", "--json").stdout)
    assert said["assets"] == len(graph.assets)
    assert said["dependencies"] == sum(map(len, graph.edges.values()))
    assert said["assets_by_type"] == {
        "ingestion": 1,
        "publish": 1,
        "unknown": len(graph.assets) - 2,
    }
    assert said["assets_by_status"] == {"failure": 1, "unknown": len(graph.assets) - 1}
    shown = run("status").output
    assert (
        shown
        == """\
3 assets in the lineage graph

  Dependencies   2
  Types          1 ingestion, 1 publish, 1 unknown
  States         1 failure, 2 unknown
"""
    )

    monkeypatch.setattr("phlo_lineage.cli_lineage.get_lineage_graph", _orders_graph)
    plain = run("status").output
    assert (
        plain
        == """\
3 assets in the lineage graph

  Dependencies   2
"""
    )


@pytest.fixture
def column_store(monkeypatch):
    """A store of column lineage, with the questions it was asked."""
    asked: list[tuple[str, str, str | None]] = []
    rows: list = []

    class Store:
        def __init__(self, _connection_string: str) -> None:
            pass

        def get_upstream_columns(self, asset, target_column=None):
            asked.append(("upstream", asset, target_column))
            return rows

        def get_downstream_columns(self, asset, source_column=None):
            asked.append(("downstream", asset, source_column))
            return rows

        def record_column_lineage(self, mappings):
            return len(mappings)

    monkeypatch.setattr(
        "phlo_lineage.store.resolve_lineage_db_url_with_postgres_fallback",
        lambda: "postgresql://lineage",
    )
    monkeypatch.setattr("phlo_lineage.store.LineageStore", Store)
    return asked, rows


@pytest.mark.parametrize("direction", ["upstream", "downstream"])
def test_column_lineage_is_a_table_for_a_person(run, column_store, direction: str) -> None:
    asked, rows = column_store
    nothing = run("column", direction, "stg.orders", "--column", "id")
    assert nothing.exit_code == 0 and "phlo knows no column that" in nothing.output
    assert asked == [(direction, "stg.orders", "id")]

    rows.append(
        _row(
            source_asset="raw.orders",
            source_column="raw_id",
            target_asset="stg.orders",
            target_column="order_id",
        )
    )
    shown = run("column", direction, "stg.orders").output
    other = "raw.orders" if direction == "upstream" else "stg.orders"
    columns = ("raw_id", "order_id") if direction == "upstream" else ("order_id", "raw_id")
    [line] = [line for line in shown.splitlines() if "dbt_heuristic" in line]
    assert line.split() == [
        other,
        *columns,
        "dbt_heuristic",
    ]


def test_a_manifest_without_columns_imports_nothing(run, column_store, monkeypatch, tmp_path):
    monkeypatch.setattr(
        "phlo_lineage.cli_lineage.enforce_surface_mutation_authorization", lambda *_: None
    )
    manifest = tmp_path / "manifest.json"
    manifest.write_text('{"nodes": {}}')
    command = ("column", "import-dbt", "--manifest", str(manifest))

    assert "The manifest names no columns that depend on others" in run(*command).output
    said = run(*command, "--json")
    assert said.exit_code == 0 and json.loads(said.stdout)["data"] == {"imported": 0}


def test_a_quote_in_a_name_does_not_end_the_name_in_graphviz() -> None:
    graph = LineageGraph()
    graph.add_edge('a"b', "c")

    assert r'"a\"b" -> "c";' in graph.to_dot()
    assert r'"a\"b" [label="a\"b"' in graph.to_dot()

    graph.add_edge("ends in \\", "two\nlines")
    assert r'"ends in \\" -> "two lines";' in graph.to_dot()
