"""CLI commands for Sling replication management.

This module implements the Click command-line interface for Sling replication
operations. It provides commands for running ad-hoc replications, listing
available connections, and discovering source streams from connections.

Commands:
    sling_group: Main command group for Sling operations.
    run_command: Execute a Sling replication.
    conns_command: List available Sling connections.
    discover_command: Discover available streams from a connection.

Functions:
    _resolve_target_object: Resolve the destination object for ad-hoc runs.
    _get_sling_binary: Return the Sling binary path.
    _run_sling_cli_command: Execute the Sling CLI and capture output.
    _parse_discovery_output: Parse Sling's ASCII table into JSON.
    _normalize_column_name: Normalize table headers for JSON output.
"""

from __future__ import annotations

import json
import subprocess
from pathlib import Path
from typing import Any

import click
from phlo.cli import show
from phlo.cli.authorization_wrappers import enforce_surface_mutation_authorization
from phlo.cli.output import command_failed_error, echo_json, json_option
from phlo.logging import get_logger

from phlo_sling.authorization import get_adapter as get_sling_adapter
from phlo_sling.connections import apply_sling_connection_env, target_bulk_options
from phlo_sling.settings import get_settings

logger = get_logger(__name__)


@click.group("sling")
def sling_group() -> None:
    """Sling replication commands.

    This command group provides operations for managing Sling-based data
    replications within the phlo platform. Commands include running
    replications, listing connections, and discovering source streams.
    """


@sling_group.command("run")
@click.option("--replication", "-r", type=click.Path(exists=True), help="Sling replication YAML.")
@click.option("--source", "-s", help="Source connection name.")
@click.option("--target", "-t", help="Target connection name.")
@click.option("--stream", help="Source stream (e.g., 'public.users').")
@click.option("--object", "target_object", help="Target object/table name.")
@click.option(
    "--mode",
    default=None,
    help="Replication mode. Defaults to SLING_DEFAULT_MODE when omitted.",
)
@json_option
def run_command(
    replication: str | None,
    source: str | None,
    target: str | None,
    stream: str | None,
    target_object: str | None,
    mode: str | None,
    output_json: bool,
) -> None:
    """Run a Sling replication.

    Execute a data replication using Sling. Either provide a replication
    YAML configuration file or specify source/target/stream parameters
    for ad-hoc execution.

    Raises: click.UsageError unless one of the two is given, and not both.
    """
    if replication and (source or target or stream or target_object or mode):
        raise click.UsageError(
            "The --replication file names its own connections, streams and mode; "
            "give no --source, --target, --stream, --object or --mode with it."
        )
    if not replication:
        if not (source and stream):
            raise click.UsageError("Provide --replication YAML or --source/--stream.")
        if not target:
            raise click.UsageError("Provide --target for ad-hoc runs.")

    enforce_surface_mutation_authorization("sling.run", get_sling_adapter)
    arguments: dict[str, Any]
    if replication:
        doing = f"Running replication from {replication}"
        arguments = {"replication": replication}
        answer: dict[str, Any] = {"replication": replication}
    else:
        doing = f"Replicating {stream} from {source}"
        answer = {
            "source": source,
            "stream": stream,
            "target": target,
            "object": _resolve_target_object(stream=str(stream), target_object=target_object),
            "mode": mode or get_settings().sling_default_mode,
        }
        arguments = {
            "src_conn": source,
            "src_stream": stream,
            "tgt_conn": target,
            "tgt_object": answer["object"],
            "mode": answer["mode"],
        }
    apply_sling_connection_env(names=[source, target, *_replication_connections(replication)])
    # Only now are the settings of a connection in phlo.yaml known.
    if not replication and (bulk := target_bulk_options(str(target))):
        arguments["tgt_options"] = bulk

    # Sling downloads its program when it is first imported, so everything else is settled by now.
    from phlo_sling.runtime import run_sling, sling_module

    show.note(doing, err=True)
    rows = run_sling(sling_module().Sling(**arguments))
    if output_json:
        echo_json({**answer, "rows": rows or 0})
        return
    show.done(
        f"Loaded {replication or answer['object']}",
        [("Rows", rows), ("From", source), ("To", target), ("Mode", answer.get("mode"))],
    )


@sling_group.command("connections")
@click.option("--auto/--no-auto", default=True, help="Include auto-discovered connections.")
@json_option
def conns_command(auto: bool, output_json: bool) -> None:
    """List available Sling connections.

    Shows auto-discovered connections from phlo capability metadata and any
    connections from explicit env.yaml files. This helps verify that phlo
    packages are properly configured and connections are available.
    """
    if output_json:
        echo_json(_connections_result(auto))
        return

    if auto:
        from phlo_sling.connections import resolve_phlo_connections

        connections = resolve_phlo_connections()
        if connections:
            show.heading("Of the project's services")
            show.table(
                ("Connection", "Kind", "Address"),
                [
                    (
                        name,
                        config.get("type", "unknown"),
                        config.get("host") or config.get("endpoint"),
                    )
                    for name, config in connections.items()
                ],
            )
            show.line()

        from phlo_sling.connections import project_connection_names

        declared = sorted(project_connection_names())
        if declared:
            show.heading("In phlo.yaml", "phlo connections list checks them")
            for name in declared:
                show.line(name)
            show.line()

    show.heading("Sling's own")
    try:
        result = _run_sling_cli_command(["conns", "list"])
        show.raw(result.stdout, nl=False)
    except Exception as exc:
        logger.warning("sling_native_connections_list_failed", error=str(exc), exc_info=True)
        show.warning("Sling did not list its own connections: sling conns list says why")


def _connections_result(auto: bool) -> dict[str, Any]:
    from phlo_sling.connections import project_connection_names, resolve_phlo_connections

    discovered = (
        {
            name: {
                "type": config.get("type", "unknown"),
                "host": config.get("host") or config.get("endpoint", ""),
            }
            for name, config in resolve_phlo_connections().items()
        }
        if auto
        else {}
    )
    native: str | None
    try:
        native = _run_sling_cli_command(["conns", "list"]).stdout
    except Exception as exc:
        logger.warning("sling_native_connections_list_failed", error=str(exc), exc_info=True)
        native = None
    return {
        "discovered": discovered,
        "declared": sorted(project_connection_names()) if auto else [],
        "native": native,
    }


@sling_group.command("discover")
@click.argument("connection")
@click.option("--schema", help="Filter by schema name.")
@click.option(
    "--json",
    "output_format",
    flag_value="json",
    default="table",
    help="Return a structured result.",
)
def discover_command(connection: str, schema: str | None, output_format: str) -> None:
    """Discover available streams from a Sling connection.

    Lists tables/views available in the source connection for use as
    stream_name in @phlo_sling_replication decorators. This is useful
    for exploring source databases before defining replications.

    Raises: click.ClickException if discovery fails.
    """
    apply_sling_connection_env(names=[connection])

    try:
        command = ["conns", "discover", connection]
        if schema:
            command.extend(["--pattern", f"{schema}.*"])

        result = _run_sling_cli_command(command)
        if output_format == "json":
            show.raw(json.dumps(_parse_discovery_output(result.stdout), indent=2))
            return

        show.heading(f"Streams of {connection}")
        show.raw(result.stdout, nl=False)
    except Exception as exc:
        logger.error(
            "sling_discovery_failed",
            connection=connection,
            schema=schema,
            output_format=output_format,
            error=str(exc),
            exc_info=True,
        )
        raise command_failed_error(
            "Sling discovery",
            details=[f"Connection: {connection}"],
            run="phlo sling connections",
        ) from exc


def _replication_connections(replication: str | None) -> list[str]:
    """The source and target connection names a replication YAML file names."""
    if not replication:
        return []
    from phlo.yaml_reader import load_yaml

    with Path(replication).open(encoding="utf-8") as handle:
        document = load_yaml(handle) or {}
    if not isinstance(document, dict):
        return []
    return [str(document[key]) for key in ("source", "target") if document.get(key)]


def _resolve_target_object(stream: str, target_object: str | None) -> str:
    """Resolve the destination object for an ad-hoc Sling run.

    Determines the target object name from the stream or explicit parameter.
    Rejects wildcards without explicit target specification.

    Raises: click.UsageError if stream contains wildcard without explicit target.
    """
    if target_object:
        return target_object
    if "*" in stream:
        raise click.UsageError("Provide --object when --stream uses a wildcard.")
    return stream


def _get_sling_binary() -> str:
    """Return the Sling binary path, honoring package settings.

    Checks for an override in settings first, then falls back to the
    bundled binary from the sling package.

    Raises: ImportError if sling package is not installed.
    """
    settings = get_settings()
    if settings.sling_binary_path:
        return settings.sling_binary_path

    from phlo_sling.runtime import sling_binary

    return sling_binary()


def _run_sling_cli_command(args: list[str]) -> subprocess.CompletedProcess[str]:
    """Execute the Sling CLI and return captured output.

    Runs a Sling CLI command with the specified arguments and captures
    stdout/stderr.

    Raises: subprocess.CalledProcessError if the command exits non-zero.
    """
    return subprocess.run(
        [_get_sling_binary(), *args],
        check=True,
        capture_output=True,
        text=True,
    )


def _parse_discovery_output(output: str) -> list[dict[str, str]]:
    """Parse Sling's ASCII discovery table into JSON-serializable rows.

    Converts the ASCII table output from Sling's discover command into
    a list of dictionaries suitable for JSON serialization.
    """
    lines = [line.rstrip() for line in output.splitlines() if line.strip()]
    table_lines = [line for line in lines if "|" in line]
    if len(table_lines) < 2:
        return []

    headers = [_normalize_column_name(part) for part in table_lines[0].split("|")]
    rows: list[dict[str, str]] = []
    for line in table_lines[1:]:
        values = [part.strip() for part in line.split("|")]
        if len(values) != len(headers):
            continue
        # Skip the ASCII table's dash-only separator rows.
        if all(set(value) <= {"-"} for value in values):
            continue
        rows.append(dict(zip(headers, values, strict=True)))

    return rows


def _normalize_column_name(value: str) -> str:
    """Normalize discovery table headers for JSON output.

    Converts column headers from Sling's table format to snake_case
    suitable for JSON keys.
    """
    return value.strip().lower().replace(" ", "_")
