"""Tests the lineage CLI: asset name resolution against lineage graph
nodes and the show-lineage output."""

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
    import json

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
    import json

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
    import json

    manifest = tmp_path / "manifest.json"
    manifest.write_text("{}")

    class Store:
        def __init__(self, _connection_string: str) -> None:
            pass

        def record_column_lineage(self, mappings):
            return len(mappings)

    monkeypatch.setattr(
        "phlo_lineage.cli_lineage.enforce_surface_mutation_authorization", lambda *a, **k: None
    )
    monkeypatch.setattr(
        "phlo_lineage.dbt_column_lineage.extract_column_lineage", lambda _data: [object(), object()]
    )
    monkeypatch.setattr(
        "phlo_lineage.store.resolve_lineage_db_url_with_postgres_fallback",
        lambda: "postgresql://lineage",
    )
    monkeypatch.setattr("phlo_lineage.store.LineageStore", Store)

    result = CliRunner().invoke(
        lineage_group, ["column", "import-dbt", "--manifest", str(manifest), "--json"]
    )

    assert result.exit_code == 0, result.output
    assert json.loads(result.output)["data"] == {"imported": 2}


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
