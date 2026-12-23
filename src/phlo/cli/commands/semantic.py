"""``phlo semantic``: check, explore, query and publish the project's semantic layer.

Definitions live in ``semantic/*.yml``. ``validate`` and ``list`` read them;
``compile`` prints the SQL a query becomes on the selected query engine;
``query`` runs it through that engine's read-only path (inside the
service that declares ``client_of: [query_engine]``, where the engine's
credentials are); ``publish`` hands the layer to every installed BI tool that takes
semantic models.

Wired into the phlo CLI command tree by src/phlo/cli/main.py.
"""

from __future__ import annotations

import asyncio
import json
import subprocess
import sys
from pathlib import Path
from typing import Any

import click

from phlo.cli.contract import PhloCommand, PhloGroup
from phlo.cli.output import echo_forwarded_json, json_envelope


@click.group("semantic", cls=PhloGroup)
def semantic_group() -> None:
    """Metrics and dimensions defined once in semantic/*.yml, served everywhere."""


def _layer(output_json: bool) -> Any:
    from phlo.semantic.definitions import project_semantic_layer
    from phlo.semantic.errors import SemanticError

    try:
        layer = project_semantic_layer(Path.cwd())
    except SemanticError as exc:
        _fail(str(exc), output_json, "invalid_definition")
    if layer is None:
        _fail(
            "This project has no semantic layer: add semantic models and metrics in semantic/*.yml.",
            output_json,
            "not_configured",
        )
    return layer


def _fail(message: str, output_json: bool, reason: str) -> None:
    if output_json:
        click.echo(json_envelope(errors=[message], status="error", reason_code=reason))
    else:
        click.echo(f"Error: {message}", err=True)
    sys.exit(1)


@semantic_group.command("validate", cls=PhloCommand)
@click.option("--json", "output_json", is_flag=True, help="Emit a structured command result.")
def validate_cmd(output_json: bool = False) -> None:
    """Check every definition in semantic/ and that each metric compiles."""
    from phlo.semantic.compiler import SemanticCompiler, SemanticQuery
    from phlo.semantic.errors import SemanticError

    layer = _layer(output_json)
    compiler = SemanticCompiler(layer)
    for metric in layer.metrics:
        try:
            compiler.compile(SemanticQuery(metrics=(metric.name,)))
        except SemanticError as exc:
            _fail(f"metric {metric.name!r}: {exc}", output_json, "invalid_definition")
    summary = {
        "files": list(layer.sources),
        "models": len(layer.models),
        "metrics": len(layer.metrics),
    }
    if output_json:
        click.echo(json_envelope(data=summary))
    else:
        click.echo(
            f"Semantic layer is valid: {summary['models']} model(s), "
            f"{summary['metrics']} metric(s) in {len(layer.sources)} file(s)."
        )


@semantic_group.command("list", cls=PhloCommand)
@click.option("--json", "output_json", is_flag=True, help="Emit a structured command result.")
def list_cmd(output_json: bool = False) -> None:
    """List metrics and the dimensions they can be grouped by."""
    from phlo.semantic.compiler import available_dimensions

    layer = _layer(output_json)
    dimensions = available_dimensions(layer)
    if output_json:
        click.echo(json_envelope(data={**layer.to_dict(), "dimensions": dimensions}))
        return
    click.echo("Metrics:")
    for metric in layer.metrics:
        description = f"  {metric.description}" if metric.description else ""
        click.echo(f"  {metric.name} ({metric.type}){description}")
    click.echo("Dimensions:")
    for name in dimensions:
        click.echo(f"  {name}")


def _query_options(function: Any) -> Any:
    options = [
        click.option("--metric", "-m", "metrics", multiple=True, help="A metric to compute."),
        click.option("--by", "-b", "dimensions", multiple=True, help="A dimension to group by."),
        click.option("--where", "-w", multiple=True, help="A filter on dimensions."),
        click.option("--having", multiple=True, help="A filter on the result's columns."),
        click.option(
            "--order-by", multiple=True, help="Order by a result column; -name for descending."
        ),
        click.option("--limit", type=click.IntRange(min=0), default=None, help="Rows to return."),
        click.option("--sql", default=None, help="A semantic SELECT … FROM semantic.metrics."),
        click.option("--env", default=None, help="Environment to read (default: the project's)."),
        click.option("--engine", default=None, help="Query engine (default: the selected one)."),
        click.option(
            "--json", "output_json", is_flag=True, help="Emit a structured command result."
        ),
    ]
    for option in reversed(options):
        function = option(function)
    return function


def _query(layer: Any, kwargs: dict[str, Any]) -> Any:
    from phlo.semantic.compiler import SemanticQuery
    from phlo.semantic.sql import parse_semantic_sql

    if kwargs.get("sql"):
        query = parse_semantic_sql(kwargs["sql"], layer)
        if query is None:
            raise click.UsageError("--sql must read FROM semantic.metrics")
        return query
    return SemanticQuery(
        metrics=tuple(kwargs["metrics"]),
        dimensions=tuple(kwargs["dimensions"]),
        where=tuple(kwargs["where"]),
        having=tuple(kwargs["having"]),
        order_by=tuple(kwargs["order_by"]),
        limit=kwargs["limit"],
    )


@semantic_group.command("compile", cls=PhloCommand)
@_query_options
@click.option(
    "--dialect",
    default=None,
    help="SQL dialect to write (default: the selected query engine's).",
)
def compile_cmd(dialect: str | None, **kwargs: Any) -> None:
    """Print the SQL a semantic query becomes."""
    from phlo.semantic.compiler import SemanticCompiler
    from phlo.semantic.errors import SemanticError

    output_json = kwargs["output_json"]
    layer = _layer(output_json)
    try:
        if dialect is None:
            from phlo.application.discovery import discover_capabilities
            from phlo.capabilities.read_only_query import ReadOnlyQueryUnavailable
            from phlo.capabilities.resolver import resolve_read_only_query

            discover_capabilities()
            try:
                dialect = resolve_read_only_query(kwargs["engine"])[1].sql_dialect
            except ReadOnlyQueryUnavailable as exc:
                raise click.UsageError(f"{exc} Pass --dialect to compile anyway.") from exc
        compiled = SemanticCompiler(layer).compile(_query(layer, kwargs), dialect)
    except SemanticError as exc:
        _fail(str(exc), output_json, "invalid_query")
    if output_json:
        click.echo(
            json_envelope(
                data={
                    "sql": compiled.sql,
                    "dialect": compiled.dialect,
                    "columns": [column.__dict__ for column in compiled.columns],
                }
            )
        )
    else:
        click.echo(compiled.sql)


def _query_client_service(phlo_dir: Path) -> str | None:
    """Name the generated service that holds the query engine's client credentials.

    Services declare ``client_of: [query_engine]`` in their manifest; the first
    one the project renders runs the query, so no service name is hard-coded.
    """
    import yaml

    from phlo.plugins.discovery.services import ServiceDiscovery
    from phlo.yaml_reader import load_yaml

    try:
        compose = load_yaml((phlo_dir / "docker-compose.yml").read_text(encoding="utf-8"))
    except (OSError, yaml.YAMLError):
        return None
    rendered = set((compose or {}).get("services") or {})
    clients = sorted(
        name
        for name, definition in ServiceDiscovery().discover().items()
        if "query_engine" in definition.client_of and name in rendered
    )
    return clients[0] if clients else None


def _run_in_service(argv: list[str]) -> int | None:
    """Run ``phlo semantic query --local`` in the query engine's client service."""
    from phlo.cli.commands.services.utils import ensure_phlo_dir
    from phlo.cli.infrastructure.compose import compose_base_cmd, host_identity_exec_args
    from phlo.cli.infrastructure.utils import get_project_name
    from phlo.plugins.compose.secret_env import with_secret_env

    try:
        phlo_dir = ensure_phlo_dir()
    except (SystemExit, click.ClickException):
        return None
    service = _query_client_service(phlo_dir)
    if not service:
        return None
    command = [
        *compose_base_cmd(phlo_dir=phlo_dir, project_name=get_project_name()),
        "exec",
        "-T",
        *host_identity_exec_args(service),
        service,
        *with_secret_env(["phlo", "semantic", "query", "--local", *argv]),
    ]
    try:
        if "--json" not in argv:
            return subprocess.run(command, check=False).returncode
        # Relay the child's result through this process, so its JSON document
        # is this command's result rather than bytes written past it.
        completed = subprocess.run(command, check=False, capture_output=True, text=True)
    except FileNotFoundError:
        return None
    echo_forwarded_json(completed.stdout or "", completed.stderr or "")
    return completed.returncode


@semantic_group.command("query", cls=PhloCommand)
@_query_options
@click.option(
    "--local", is_flag=True, help="Run in this process instead of the query engine client service."
)
def query_cmd(local: bool, **kwargs: Any) -> None:
    """Run a semantic query on the selected query engine and print the rows."""
    if not local:
        status = _run_in_service(_forwarded_args(kwargs))
        if status is not None:
            sys.exit(status)
    from phlo.application.discovery import discover_capabilities
    from phlo.capabilities.read_only_query import ReadOnlyQueryInvalid, ReadOnlyQueryUnavailable
    from phlo.semantic.errors import SemanticError
    from phlo.semantic.run import resolve_semantic_engine, run_semantic_query

    output_json = kwargs["output_json"]
    layer = _layer(output_json)
    discover_capabilities()
    try:
        engine = resolve_semantic_engine(kwargs["env"], kwargs["engine"])
        compiled, result = asyncio.run(run_semantic_query(layer, _query(layer, kwargs), engine))
    except SemanticError as exc:
        _fail(str(exc), output_json, "invalid_query")
    except ReadOnlyQueryInvalid as exc:
        _fail(str(exc), output_json, "invalid_query")
    except ReadOnlyQueryUnavailable as exc:
        _fail(str(exc), output_json, "engine_unavailable")
    if output_json:
        click.echo(
            json_envelope(
                data={
                    "engine": engine.name,
                    "env": engine.env,
                    "sql": compiled.sql,
                    "columns": result["columns"],
                    "rows": _jsonable(result["rows"]),
                    "has_more": result["has_more"],
                },
            )
        )
        return
    names = [column["name"] for column in result["columns"]]
    click.echo("\t".join(names))
    for row in result["rows"]:
        click.echo("\t".join("" if row.get(name) is None else str(row.get(name)) for name in names))
    if result.get("has_more"):
        click.echo("(more rows; raise --limit to see them)", err=True)


def _forwarded_args(kwargs: dict[str, Any]) -> list[str]:
    argv: list[str] = []
    for name, flag in (
        ("metrics", "--metric"),
        ("dimensions", "--by"),
        ("where", "--where"),
        ("having", "--having"),
        ("order_by", "--order-by"),
    ):
        for value in kwargs[name]:
            argv += [flag, value]
    for name, flag in (
        ("limit", "--limit"),
        ("sql", "--sql"),
        ("env", "--env"),
        ("engine", "--engine"),
    ):
        if kwargs.get(name) is not None:
            argv += [flag, str(kwargs[name])]
    if kwargs["output_json"]:
        argv.append("--json")
    return argv


@semantic_group.command("publish", cls=PhloCommand)
@click.option("--sink", default=None, help="Publish to this BI tool only.")
@click.option("--dry-run", is_flag=True, help="Report what would change; change nothing.")
@click.option("--json", "output_json", is_flag=True, help="Emit a structured command result.")
def publish_cmd(sink: str | None, dry_run: bool, output_json: bool = False) -> None:
    """Publish semantic models as datasets in every installed BI tool."""
    from phlo.semantic.sinks import SemanticSinkUnavailable, semantic_sinks

    layer = _layer(output_json)
    sinks = semantic_sinks()
    if sink is not None:
        if sink not in sinks:
            _fail(
                f"No BI tool named {sink!r} takes semantic models "
                f"(installed: {', '.join(sorted(sinks)) or 'none'}).",
                output_json,
                "sink_not_installed",
            )
        sinks = {sink: sinks[sink]}
    if not sinks:
        _fail(
            "No installed BI tool takes semantic models. Add one, for example: "
            "phlo services add superset",
            output_json,
            "sink_not_installed",
        )
    reports = []
    errors = []
    for name, provider in sinks.items():
        try:
            reports.append(provider.publish(layer, dry_run=dry_run).to_dict())
        except SemanticSinkUnavailable as exc:
            errors.append(f"{name}: {exc}")
    if output_json:
        click.echo(json_envelope(data={"reports": reports}, errors=errors))
    else:
        for report in reports:
            verb = "would publish" if report["dry_run"] else "published"
            click.echo(
                f"{report['sink']} ({report.get('target') or 'default'}): {verb} "
                f"{len(report['created'])} new, {len(report['updated'])} updated, "
                f"{len(report['removed'])} removed dataset(s)"
            )
            for item in report["skipped_metrics"]:
                click.echo(
                    f"  skipped metric {item['metric']} on {item['model']}: {item['reason']}"
                )
        for error in errors:
            click.echo(f"Error: {error}", err=True)
    if errors:
        sys.exit(1)


def _jsonable(value: Any) -> Any:
    """Engine values (dates, decimals) as JSON values."""
    return json.loads(json.dumps(value, default=str))
