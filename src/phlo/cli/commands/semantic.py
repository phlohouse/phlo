"""``phlo semantic``: check, explore, query and publish the project's semantic layer.

Definitions live in ``domains/*/metrics/*.yml``. ``validate`` and ``list`` read them;
``compile`` prints the SQL a query becomes on the selected query engine;
``query`` runs it through that engine's read-only path (inside the
service that declares ``client_of: [query_engine]``, where the engine's
credentials are); ``publish`` hands the layer to every installed BI tool that takes
semantic models.

Wired into the phlo CLI command tree by src/phlo/cli/main.py.
"""

from __future__ import annotations

import asyncio
import sys
from pathlib import Path
from typing import Any, NoReturn

import click

from phlo.cli import show
from phlo.cli.commands._query_client import run_in_query_client
from phlo.cli.contract import PhloCommand, PhloGroup
from phlo.cli.output import json_envelope, only_looks, user_error


@click.group("semantic", cls=PhloGroup)
def semantic_group() -> None:
    """Metrics and dimensions defined once in domains/*/metrics/*.yml, served everywhere."""


def _layer(output_json: bool) -> Any:
    from phlo.semantic.definitions import project_semantic_layer
    from phlo.semantic.errors import SemanticError

    try:
        layer = project_semantic_layer(Path.cwd())
    except SemanticError as exc:
        _fail(str(exc), output_json, "invalid_definition")
    if layer is None:
        _fail(
            "This project has no semantic layer: add semantic models and metrics in domains/*/metrics/*.yml.",
            output_json,
            "not_configured",
        )
    return layer


def _fail(message: str, output_json: bool, reason: str) -> NoReturn:
    if not output_json:
        raise user_error(message, reason_code=reason)
    show.raw(json_envelope(errors=[message], status="error", reason_code=reason))
    sys.exit(1)


@semantic_group.command("validate", cls=PhloCommand)
@click.option("--json", "output_json", is_flag=True, help="Emit a structured command result.")
def validate_cmd(output_json: bool = False) -> None:
    """Check every definition, that each metric compiles, and the graphs chosen for Home."""
    from phlo.exceptions import PhloConfigError
    from phlo.home_graphs import check_graphs
    from phlo.semantic.compiler import check_metrics
    from phlo.semantic.errors import SemanticError

    layer = _layer(output_json)
    try:
        check_metrics(layer)
        check_graphs(Path.cwd(), layer)
    except PhloConfigError as exc:
        _fail(" ".join([f"{exc.message}.", *exc.suggestions]), output_json, "invalid_definition")
    except SemanticError as exc:
        _fail(str(exc), output_json, "invalid_definition")
    summary = {
        "files": list(layer.sources),
        "models": len(layer.models),
        "metrics": len(layer.metrics),
    }
    if output_json:
        show.raw(json_envelope(data=summary))
    else:
        show.done(
            "The semantic layer is valid",
            [
                ("Models", summary["models"]),
                ("Metrics", summary["metrics"]),
                ("Files", len(layer.sources)),
            ],
        )


@semantic_group.command("list", cls=PhloCommand)
@click.option("--json", "output_json", is_flag=True, help="Emit a structured command result.")
def list_cmd(output_json: bool = False) -> None:
    """List metrics and the dimensions they can be grouped by."""
    from phlo.semantic.compiler import available_dimensions

    layer = _layer(output_json)
    dimensions = available_dimensions(layer)
    if output_json:
        show.raw(json_envelope(data={**layer.to_dict(), "dimensions": dimensions}))
        return
    show.table(
        ("Metric", "Type", "About"),
        [(metric.name, metric.type, metric.description) for metric in layer.metrics],
        empty="There are no metrics yet.",
    )
    if dimensions:
        show.line()
        show.facts([("Split by", ", ".join(dimensions))])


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
        parts = ("metrics", "dimensions", "where", "having", "order_by", "limit")
        if any(kwargs[part] not in ((), None) for part in parts):
            raise click.UsageError("Give either --sql, or metrics and the options for them.")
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
@only_looks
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
        show.raw(
            json_envelope(
                data={
                    "sql": compiled.sql,
                    "dialect": compiled.dialect,
                    "columns": [column.__dict__ for column in compiled.columns],
                }
            )
        )
    else:
        show.raw(compiled.sql)


@semantic_group.command("query", cls=PhloCommand)
@_query_options
@click.option(
    "--local", is_flag=True, help="Run in this process instead of the query engine client service."
)
@only_looks
def query_cmd(local: bool, **kwargs: Any) -> None:
    """Run a semantic query on the selected query engine and print the rows."""
    if not local:
        status = run_in_query_client(["semantic", "query"], _forwarded_args(kwargs))
        if status is not None:
            sys.exit(status)
    from phlo.application.discovery import discover_capabilities
    from phlo.capabilities.read_only_query import ReadOnlyQueryInvalid, ReadOnlyQueryUnavailable
    from phlo.orchestrators.results import json_safe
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
        show.raw(
            json_envelope(
                data={
                    "engine": engine.name,
                    "env": engine.env,
                    "sql": compiled.sql,
                    "columns": result["columns"],
                    "rows": json_safe(result["rows"]),
                    "has_more": result["has_more"],
                },
            )
        )
        return
    names = [column["name"] for column in result["columns"]]
    rows = [
        ["" if row.get(name) is None else str(row.get(name)) for name in names]
        for row in result["rows"]
    ]
    if show.at_a_terminal():
        show.table(names, rows)
    else:
        # For another program: a tab between values, whatever is in them.
        show.raw("\n".join("\t".join(row) for row in [names, *rows]))
    if result.get("has_more"):
        show.note("There are more rows: --limit shows them.", err=True)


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
        show.raw(json_envelope(data={"reports": reports}, errors=errors))
    else:
        for report in reports:
            tried = report["dry_run"]
            facts = [
                ("New", show.count(len(report["created"]), "dataset")),
                ("Updated", show.count(len(report["updated"]), "dataset")),
                ("Removed", show.count(len(report["removed"]), "dataset")),
                (
                    "Skipped",
                    "\n".join(
                        f"{item['metric']} on {item['model']}: {item['reason']}"
                        for item in report["skipped_metrics"]
                    )
                    or None,
                ),
            ]
            where = f"{report['sink']} ({report.get('target') or 'default'})"
            show.answer(
                "✓",
                f"{'This would publish' if tried else 'Published'} the metrics to {where}",
                facts,
            )
        if errors:
            raise user_error("the metrics were not published everywhere", details=errors)
    if errors:
        sys.exit(1)
