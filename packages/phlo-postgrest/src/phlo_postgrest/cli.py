"""PostgREST CLI commands for phlo.

This module defines the Click-based CLI commands for managing PostgREST,
including view generation from dbt models.

Commands:
    postgrest: Main command group for PostgREST operations.
    generate-views: Generate API views from dbt models.
    reload-schema: Make PostgREST read its list of tables again.

Example:
    $ phlo postgrest generate-views --apply --schema api
    $ phlo postgrest reload-schema

"""

import click
from phlo.cli import show
from phlo.cli.output import echo_json, json_option, user_error
from phlo.logging import get_logger

from phlo_postgrest.hooks import reload_schema
from phlo_postgrest.views import generate_views

logger = get_logger(__name__)


@click.group()
def postgrest():
    """PostgREST API management commands.

    Choose which dbt models the REST API serves and to whom, and refresh its
    list of tables.

    Subcommands:
        generate-views: Create API views from dbt models.
        reload-schema: Make PostgREST read its list of tables again.

    Example:
        $ phlo postgrest --help
        $ phlo postgrest generate-views --output views.sql

    """


@postgrest.command(name="generate-views")
@click.option(
    "--output",
    type=click.Path(),
    help="Output file path (default: stdout)",
)
@click.option(
    "--apply",
    is_flag=True,
    help="Apply views directly to database",
)
@click.option(
    "--diff",
    is_flag=True,
    help="Show diff of changes only",
)
@click.option(
    "--models",
    type=str,
    help="Filter models by pattern (e.g., mrt_*)",
)
@click.option(
    "--schema",
    default="api",
    help="API schema name (default: api)",
)
@json_option
def generate_postgrest_views(
    output_json: bool,
    output: str | None,
    apply: bool,
    diff: bool,
    models: str | None,
    schema: str,
):
    """Generate PostgREST API views from dbt models.

    Parses dbt manifest.json to discover models and generates CREATE VIEW
    statements that expose them through PostgREST's REST API. Can output
    to file (--output), stdout (default), apply directly to the database
    (--apply), or show a diff of changes without applying (--diff). Models
    can be filtered by glob pattern (e.g., 'mrt_*', 'stg_*'); views are
    written to the target schema (default: 'api').

    A model's dbt tags say who may read its view: `public` is everyone,
    `analyst` the roles analyst and admin, `admin` only admin. A view without
    one of these tags is served to nobody. Missing roles are created.

    Raises: click.ClickException when view generation or database application fails.

    Example:
        $ phlo postgrest generate-views
        $ phlo postgrest generate-views --apply --models mrt_*
        $ phlo postgrest generate-views --diff --output views.sql
    """
    logger.info(
        "postgrest_generate_views_started",
        output=output,
        apply=apply,
        diff=diff,
        model_filter=models,
        schema=schema,
    )
    try:
        result = generate_views(
            output=output,
            apply=apply,
            diff=diff,
            models=models,
            api_schema=schema,
            verbose=not output_json,
        )

        if output_json:
            echo_json(
                {
                    "applied": apply,
                    "output": output,
                    "schema": schema,
                    "sql": result if not apply and not output else None,
                }
            )
        elif not apply and not output:
            show.raw(result)
        logger.info(
            "postgrest_generate_views_completed", applied=apply, output_written=bool(output)
        )

    except Exception as e:
        logger.exception("postgrest_generate_views_failed", error=str(e))
        raise user_error(
            "could not generate PostgREST views",
            details={"Schema": schema},
            run="phlo postgrest generate-views --help",
        ) from e


@postgrest.command(name="reload-schema")
@json_option
def reload_postgrest_schema_cmd(output_json):
    """Reload PostgREST's schema cache after migrations or table creation."""
    logger.info("postgrest_reload_schema_started")
    try:
        reload_schema()
    except Exception as e:
        logger.exception("postgrest_reload_schema_failed", error=str(e))
        raise user_error(
            "could not reload PostgREST schema cache",
            run="phlo services status",
        ) from e
    if output_json:
        echo_json({"reload_requested": True})
    else:
        show.done("Asked PostgREST to read the schema again")
    logger.info("postgrest_reload_schema_completed")
