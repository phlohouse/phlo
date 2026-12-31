"""CLI commands for lineage visualization and analysis.

This module implements the complete lineage CLI command group using Click and
Rich for formatting. It provides commands for:
    - Displaying lineage trees (ASCII visualization)
    - Exporting to various formats (DOT, Mermaid, JSON)
    - Impact analysis (downstream dependency counting)
    - Status overview (graph statistics)
    - Column-level lineage import and querying

Command Structure:
    lineage
    ├── show          Display ASCII tree for an asset
    ├── export        Export to external formats
    ├── impact        Analyze downstream impact
    ├── status        Show graph statistics
    └── column
        ├── import-dbt  Import from dbt manifest
        ├── upstream    Query upstream columns
        └── downstream  Query downstream columns

Asset Name Resolution:
    Commands accepting asset names implement fuzzy matching:
    1. Exact match on asset key
    2. Replace "/" with "." and retry
    3. Suffix matching on path segments
    4. List all candidates if ambiguous

Example:
    >>> # Display lineage for an asset
    $ phlo lineage inspect orders
    $ phlo lineage inspect orders --direction upstream --depth 2
    >>>
    >>> # Export to Graphviz
    $ phlo lineage export orders --format dot --output lineage.dot
    >>>
    >>> # Check impact before changes
    $ phlo lineage impact silver.stg_orders

Dependencies:
    - click: Command-line interface framework
    - rich: Terminal formatting and styling
    - phlo_lineage.graph: Lineage graph operations
    - phlo_lineage.store: Database operations

"""

from __future__ import annotations

import json
import re
from collections import Counter
from pathlib import Path

import click
from phlo.cli import show
from phlo.cli.authorization_wrappers import enforce_surface_mutation_authorization
from phlo.cli.output import echo_json, json_option, user_error

from phlo_lineage import get_lineage_graph
from phlo_lineage.authorization import get_lineage_adapter
from phlo_lineage.graph import type_label


def _resolve_asset_name(graph, asset_name: str) -> tuple[str | None, list[str]]:
    """Resolve a user-provided asset name to a known graph asset key.

    Multi-stage resolution strategy:
    1. Exact match on asset_name
    2. Normalized match ("/" replaced with ".")
    3. "dlt_" prefix stripping ("dlt_orders" matches raw table "orders")
    4. Suffix matching on path segments (handles partial paths)

    Returns a (resolved_name, matches) tuple: resolved_name is None when the
    name is ambiguous or unmatched; matches lists candidate keys for
    disambiguation hints. Matching is case-sensitive.

    Example:
        >>> graph = LineageGraph()
        >>> graph.add_asset("silver.stg_orders")
        >>> graph.add_asset("bronze.raw_orders")
        >>>
        >>> name, matches = _resolve_asset_name(graph, "stg_orders")
        >>> print(name)  # "silver.stg_orders"
        >>>
        >>> name, matches = _resolve_asset_name(graph, "orders")
        >>> print(name)  # None (ambiguous)
        >>> print(matches)  # ["bronze.raw_orders", "silver.stg_orders"]

    Note:
        This is an internal helper function.
    """
    if asset_name in graph.assets:
        return asset_name, [asset_name]

    normalized = asset_name.replace("/", ".")
    if normalized in graph.assets:
        return normalized, [normalized]

    if asset_name.startswith("dlt_"):
        raw_table = asset_name.removeprefix("dlt_")
        dlt_matches = [
            name for name in graph.assets if name == raw_table or name.split(".")[-1] == raw_table
        ]
        if len(dlt_matches) == 1:
            return dlt_matches[0], dlt_matches
        # A run also records the source under the table's bare name: the asset is the table.
        tables = [name for name in dlt_matches if "." in name]
        if len(tables) == 1:
            return tables[0], tables
        if dlt_matches:
            return None, dlt_matches

    query_segments = [seg for seg in re.split(r"[./]", asset_name) if seg]
    matches: list[str] = []
    for name in graph.assets:
        name_segments = [seg for seg in re.split(r"[./]", name) if seg]
        if (
            len(name_segments) >= len(query_segments)
            and name_segments[-len(query_segments) :] == query_segments
        ):
            matches.append(name)

    if len(matches) == 1:
        return matches[0], matches

    return None, matches


@click.group(name="lineage")
def lineage_group():
    """Asset dependency and lineage visualization commands.

    This command group provides tools for exploring data lineage:
    - Visualize dependencies as ASCII trees
    - Export to external formats (Graphviz, Mermaid, JSON)
    - Analyze impact of changes
    - Query column-level lineage

    The lineage graph is loaded from the persistent store on first access
    and cached for the duration of the CLI session.

    Example:
        $ phlo lineage inspect orders
        $ phlo lineage export orders --format dot -o lineage.dot
        $ phlo lineage impact silver.stg_orders

    Quick Start:
        1. Ensure lineage database is configured (LINEAGE_DB_URL)
        2. Run pipeline to populate lineage graph
        3. Use 'phlo lineage status' to verify graph population
        4. Explore with 'phlo lineage inspect <asset>'

    """


@lineage_group.command(name="inspect")
@click.argument("asset_name")
@click.option(
    "--direction",
    type=click.Choice(["upstream", "downstream", "both"]),
    default="both",
    help="Direction to show (default: both)",
)
@click.option(
    "--depth",
    type=int,
    default=None,
    help="Maximum depth to traverse",
)
@click.option("--json", "output_json", is_flag=True, help="Return a structured result.")
def show_lineage(asset_name: str, direction: str, depth: int | None, output_json: bool) -> None:
    """Display asset dependencies in ASCII tree format.

    Shows upstream dependencies (sources) and/or downstream dependents
    (assets that depend on this one) in a visual tree structure. direction
    selects upstream only, downstream only, or both (default); depth caps
    traversal depth when given.

    Fuzzy Matching:
        The asset_name argument supports partial matching:
        - Exact: "silver.stg_orders"
        - Short: "stg_orders" (matches "silver.stg_orders")
        - Slash: "bronze/orders" (matches "bronze.orders")

        If multiple assets match, candidates are displayed for selection.

    Visual Indicators:
        - [upstream] / [downstream]: Section labels
        - ✓: Asset with status="success"
        - ✗: Asset with status="warning" or "failure"
        - (ingestion), (transform), (publish): Asset type annotations

    Examples:
        $ phlo lineage inspect orders
        $ phlo lineage inspect orders --direction upstream
        $ phlo lineage inspect orders --direction downstream --depth 2
        $ phlo lineage inspect silver.stg_orders --depth 3

    Exit Codes:
        0: Success
        1: Asset not found or ambiguous
    """
    graph = get_lineage_graph()

    resolved_name, matches = _resolve_asset_name(graph, asset_name)
    if not resolved_name:
        raise user_error(
            f"asset '{asset_name}' not found in the lineage graph",
            details={"Candidates": ", ".join(sorted(matches or graph.assets))},
            run="phlo lineage status",
            reason_code="asset_not_found",
        )

    if output_json:
        show.raw(
            json.dumps(
                {
                    "asset": resolved_name,
                    "direction": direction,
                    "depth": depth,
                    "tree": graph.to_ascii_tree(resolved_name, direction=direction, depth=depth),
                }
            )
        )
        return

    # Generate ASCII tree
    tree = graph.to_ascii_tree(resolved_name, direction=direction, depth=depth)

    name, *below = tree.splitlines()
    show.heading(name, f"up to {show.count(depth, 'step')} away" if depth else None)
    show.raw(
        "\n".join(below) or f"Nothing leads to {name} or is built from it, as far as phlo knows."
    )


@lineage_group.command(name="export")
@click.argument("asset_name")
@click.option(
    "--format",
    type=click.Choice(["dot", "mermaid", "json"]),
    default="dot",
    help="Export format",
)
@click.option(
    "--output",
    type=Path,
    required=True,
    help="Output file path",
)
@json_option
def export_lineage(output_json: bool, asset_name: str, format: str, output: Path) -> None:
    """Export one asset's lineage to external visualization formats.

    Writes the asset with everything it is built from and everything built
    from it: dot renders via Graphviz, mermaid embeds in markdown, and json
    gives machine-readable serialization.

    Format Details:
        dot:
            Graphviz DOT language. Render with:
            $ dot -Tpng lineage.dot -o lineage.png
            $ dot -Tsvg lineage.dot -o lineage.svg

        mermaid:
            Mermaid.js flowchart syntax. Embed in markdown:
            ```mermaid
            graph TD
            ...
            ```

        json:
            Structured data with assets and edges. Schema:
            {
              "assets": {"name": {"type": "...", "status": "..."}},
              "edges": {"source": ["target1", "target2"]}
            }

    Examples:
        $ phlo lineage export orders --format dot --output lineage.dot
        $ phlo lineage export orders --format mermaid --output lineage.md
        $ phlo lineage export orders --format json --output lineage.json

        $ dot -Tpng lineage.dot -o lineage.png

    Exit Codes:
        0: Success
        1: Empty graph, or asset not found or ambiguous
    """
    graph = get_lineage_graph()

    if not graph.assets:
        raise user_error(
            "Lineage graph is empty",
            run="phlo lineage status",
            reason_code="lineage_empty",
        )

    resolved_name, matches = _resolve_asset_name(graph, asset_name)
    if not resolved_name:
        raise user_error(
            f"asset '{asset_name}' not found in the lineage graph",
            details={"Candidates": ", ".join(sorted(matches or graph.assets))},
            run="phlo lineage status",
            reason_code="asset_not_found",
        )
    graph = graph.around(resolved_name)

    # Export based on format
    if format == "dot":
        content = graph.to_dot()
    elif format == "mermaid":
        content = graph.to_mermaid()
    elif format == "json":
        content = graph.to_json()
    else:
        raise user_error(f"Unknown format: {format}", run="phlo lineage export --help")

    # Write to file
    with output.open("w") as f:
        f.write(content)

    if output_json:
        echo_json({"asset": resolved_name, "format": format, "written": str(output)})
        return

    commands = {
        "dot": [(f"dot -Tpng {output} -o lineage.png", "draw it with Graphviz")],
    }.get(format, [])
    show.done(f"Wrote the lineage of {resolved_name}", [("File", output)], next=commands)


@lineage_group.command(name="impact")
@click.argument("asset_name")
@click.option("--json", "output_json", is_flag=True, help="Return a structured result.")
def analyze_impact(asset_name: str, output_json: bool) -> None:
    """Analyze downstream impact of an asset.

    Calculates the scope of potential impact if the specified asset were
    to fail or change. This is useful for:
    - Pre-deployment impact assessment
    - Incident scope evaluation
    - Change management pipelines

    Metrics Reported:
        - Directly Affected: Assets with direct dependency (depth=1)
        - Indirectly Affected: Transitively dependent assets
        - Publishing Assets Affected: Whether any "publish" type assets impacted
        - Affected Assets: Complete list with types

    Warning:
        A warning is displayed if any "publish" type assets are affected,
        as this indicates potential external impact.

    Examples:
        $ phlo lineage impact orders
        $ phlo lineage impact stg_orders
        $ phlo lineage impact silver.stg_orders

    Exit Codes:
        0: Analysis complete (regardless of impact level)
        1: Asset not found
    """
    graph = get_lineage_graph()

    resolved_name, matches = _resolve_asset_name(graph, asset_name)
    if not resolved_name:
        raise user_error(
            f"asset '{asset_name}' not found in the lineage graph",
            details={"Candidates": ", ".join(sorted(matches or graph.assets))},
            run="phlo lineage status",
            reason_code="asset_not_found",
        )

    impact = graph.get_impact(resolved_name)
    if output_json:
        show.raw(
            json.dumps(
                {
                    "asset": resolved_name,
                    "directly_affected": impact["direct_count"],
                    "indirectly_affected": impact["indirect_count"],
                    "publishing_affected": bool(impact["publishing_affected"]),
                    "affected_assets": [
                        {
                            "name": name,
                            "type": graph.assets[name].asset_type if name in graph.assets else None,
                        }
                        for name in sorted(impact["affected_assets"])
                    ],
                }
            )
        )
        return

    affected = sorted(impact["affected_assets"])
    if not affected:
        show.done(f"Nothing else is built from {resolved_name}")
        return
    published = impact["publishing_affected"]
    show.answer(
        "!" if published else "✓",
        f"A change of {resolved_name} reaches {show.count(len(affected), 'asset')}",
        [
            ("Directly", impact["direct_count"]),
            ("Through others", impact["indirect_count"]),
            ("Published data", "changes too" if published else "stays the same"),
        ],
    )
    show.line()
    for name in affected:
        found = graph.assets.get(name)
        show.line(f"  {name}{type_label(found) if found else ''}")


@lineage_group.command(name="status")
@click.option("--json", "output_json", is_flag=True, help="Return a structured result.")
def lineage_status(output_json: bool) -> None:
    """Show lineage graph status and statistics.

    Displays summary statistics about the current lineage graph:
    - Total number of assets
    - Total number of dependency edges
    - Distribution by asset type
    - Distribution by materialization status

    Use this command to verify that the lineage graph is populated
    and to get a high-level view of the data landscape.

    Statistics Shown:
        - Total Assets: Count of unique asset nodes
        - Total Dependencies: Sum of all edges
        - Assets by Type: Breakdown of ingestion/transform/publish
        - Assets by Status: Breakdown of success/warning/failure

    Examples:
        $ phlo lineage status

    Exit Codes:
        0: Always succeeds (empty graph is valid status)

    """
    graph = get_lineage_graph()

    # Statistics
    asset_count = len(graph.assets)
    edge_count = sum(len(targets) for targets in graph.edges.values())

    if output_json:
        by_type: dict[str, int] = {}
        by_status: dict[str, int] = {}
        for asset in graph.assets.values():
            by_type[asset.asset_type] = by_type.get(asset.asset_type, 0) + 1
            by_status[asset.status] = by_status.get(asset.status, 0) + 1
        show.raw(
            json.dumps(
                {
                    "assets": asset_count,
                    "dependencies": edge_count,
                    "assets_by_type": dict(sorted(by_type.items())),
                    "assets_by_status": dict(sorted(by_status.items())),
                }
            )
        )
        return

    def counted(counts: dict[str, int]) -> str | None:
        # Only unknown ones say nothing.
        if not set(counts) - {"unknown"}:
            return None
        return ", ".join(f"{count} {name}" for name, count in sorted(counts.items()))

    show.heading(f"{show.count(asset_count, 'asset')} in the lineage graph")
    show.line()
    show.facts(
        [
            ("Dependencies", edge_count),
            ("Types", counted(Counter(asset.asset_type for asset in graph.assets.values()))),
            ("States", counted(Counter(asset.status for asset in graph.assets.values()))),
        ]
    )


@lineage_group.group(name="column")
def column_group():
    """Column-level lineage commands.

        This subcommand group provides operations for importing and querying
    column-level lineage information:

        Commands:
            import-dbt: Import column mappings from dbt manifest.json
            upstream: Show upstream columns for an asset
            downstream: Show downstream columns for an asset

        Column lineage tracks data flow at the column level, showing which
        source columns contribute to which target columns through transformations.

    Examples:
            $ phlo lineage column import-dbt --manifest target/manifest.json
            $ phlo lineage column upstream silver.stg_orders --column order_id
            $ phlo lineage column downstream bronze.raw_orders

    """


def _require_lineage_db(connection_string: str | None) -> str:
    """Return the lineage database URL, or fail with how to configure one."""
    if not connection_string:
        raise user_error(
            "No lineage database configured",
            run="phlo services status postgres",
            reason_code="lineage_db_missing",
        )
    return connection_string


@column_group.command(name="import-dbt")
@click.option(
    "--manifest",
    type=click.Path(exists=True, dir_okay=False, path_type=Path),
    required=True,
    help="Path to dbt manifest.json",
)
@json_option
def import_dbt(output_json: bool, manifest: Path) -> None:
    """Import column lineage from a dbt manifest.json file.

    Extracts column-level lineage from dbt's compiled manifest (the
    target/manifest.json produced by dbt compile or build) using same-name
    heuristics: for each model, columns sharing a name with columns of models
    listed in depends_on.nodes get lineage mappings.

    This is a naming-based heuristic, not SQL parsing; column renames are
    not detected.

    Requirements:
        - dbt must have been compiled (dbt compile or dbt build)
        - Models must have columns defined in YAML or inferred by dbt
        - Lineage database must be configured

    Examples:
        $ phlo lineage column import-dbt --manifest target/manifest.json
        $ phlo lineage column import-dbt --manifest /path/to/manifest.json

    Exit Codes:
        0: Success (or no mappings found - not an error)
        1: Database not configured or file not found

    See Also:
        phlo_lineage.dbt_column_lineage for extraction logic.
    """
    enforce_surface_mutation_authorization("lineage.column.import-dbt", get_lineage_adapter)
    from phlo_lineage.dbt_column_lineage import extract_column_lineage
    from phlo_lineage.store import LineageStore, resolve_lineage_db_url_with_postgres_fallback

    with manifest.open() as f:
        manifest_data = json.load(f)

    mappings = extract_column_lineage(manifest_data)

    if not mappings:
        if output_json:
            echo_json({"imported": 0})
        else:
            show.line("The manifest names no columns that depend on others.")
        return

    connection_string = _require_lineage_db(resolve_lineage_db_url_with_postgres_fallback())

    store = LineageStore(connection_string)
    count = store.record_column_lineage(mappings)
    if output_json:
        echo_json({"imported": count})
        return
    show.done(
        f"Read where {show.count(count, 'column')} comes from"
        if count == 1
        else f"Read where {count} columns come from"
    )


@column_group.command(name="upstream")
@click.argument("asset")
@click.option("--column", default=None, help="Filter to a specific column")
@json_option
def column_upstream(output_json: bool, asset: str, column: str | None) -> None:
    """Show upstream column lineage for an asset.

    Queries the lineage database for columns that feed into the specified
    fully qualified asset; column optionally restricts output to one column.

    Output Format:
        Results are displayed as a Rich table with columns:
        - Source Asset: Upstream table/model name
        - Source Column: Column name in upstream asset
        - Target Column: Column name in this asset
        - Source Type: Origin of mapping (e.g., "dbt_heuristic")

    Examples:
        $ phlo lineage column upstream silver.stg_orders
        $ phlo lineage column upstream silver.stg_orders --column order_id
        $ phlo lineage column upstream gold.fct_orders --column customer_id

    Database Required:
        This command requires the lineage database to be configured.

    Exit Codes:
        0: Success (or no results found - not an error)
        1: Database not configured
    """
    from phlo_lineage.store import LineageStore, resolve_lineage_db_url_with_postgres_fallback

    connection_string = _require_lineage_db(resolve_lineage_db_url_with_postgres_fallback())

    store = LineageStore(connection_string)
    try:
        results = store.get_upstream_columns(asset, target_column=column)
    except Exception as exc:
        raise user_error(
            "could not query column lineage",
            details=["Check that the lineage database is running and reachable."],
            run="phlo services status postgres",
        ) from exc

    if output_json:
        echo_json(
            {
                "asset": asset,
                "upstream": [
                    {
                        "source_asset": r.source_asset,
                        "source_column": r.source_column,
                        "target_column": r.target_column,
                        "source_type": r.source_type,
                    }
                    for r in results
                ],
            }
        )
        return

    if not results:
        show.line(f"phlo knows no column that feeds {asset}.")
        return

    show.table(
        ("From asset", "From column", "Column", "Known from"),
        [(r.source_asset, r.source_column, r.target_column, r.source_type) for r in results],
    )


@column_group.command(name="downstream")
@click.argument("asset")
@click.option("--column", default=None, help="Filter to a specific column")
@json_option
def column_downstream(output_json: bool, asset: str, column: str | None) -> None:
    """Show downstream column lineage for an asset.

    Queries the lineage database for columns derived from the specified
    fully qualified asset; column optionally restricts output to one column.

    Output Format:
        Results are displayed as a Rich table with columns:
        - Target Asset: Downstream table/model name
        - Target Column: Column name in downstream asset
        - Source Column: Column name in this asset
        - Source Type: Origin of mapping (e.g., "dbt_heuristic")

    Examples:
        $ phlo lineage column downstream bronze.dlt_orders
        $ phlo lineage column downstream bronze.dlt_orders --column order_total
        $ phlo lineage column downstream silver.stg_customers --column customer_id

    Database Required:
        This command requires the lineage database to be configured.

    Exit Codes:
        0: Success (or no results found - not an error)
        1: Database not configured
    """
    from phlo_lineage.store import LineageStore, resolve_lineage_db_url_with_postgres_fallback

    connection_string = _require_lineage_db(resolve_lineage_db_url_with_postgres_fallback())

    store = LineageStore(connection_string)
    try:
        results = store.get_downstream_columns(asset, source_column=column)
    except Exception as exc:
        raise user_error(
            "could not query column lineage",
            details=["Check that the lineage database is running and reachable."],
            run="phlo services status postgres",
        ) from exc

    if output_json:
        echo_json(
            {
                "asset": asset,
                "downstream": [
                    {
                        "target_asset": r.target_asset,
                        "target_column": r.target_column,
                        "source_column": r.source_column,
                        "source_type": r.source_type,
                    }
                    for r in results
                ],
            }
        )
        return

    if not results:
        show.line(f"phlo knows no column that {asset} feeds.")
        return

    show.table(
        ("Asset", "Column", "From column", "Known from"),
        [(r.target_asset, r.target_column, r.source_column, r.source_type) for r in results],
    )


if __name__ == "__main__":
    lineage_group()
