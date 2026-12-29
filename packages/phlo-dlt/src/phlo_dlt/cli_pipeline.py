"""Pipeline management commands.

This module provides CLI commands for creating and managing DLT-based
pipelines. It implements the ``phlo pipeline`` command group with
subcommands for scaffolding new ingestion pipelines.

Command Groups:
    - ``pipeline``: Main pipeline management group
    - ``pipeline create``: Create new ingestion pipeline scaffold

Command Options:
    --type: Pipeline type (currently only "ingestion")
    --domain: Domain name (e.g., weather, stripe)
    --table: Table name for the ingestion
    --unique-key: Field name for deduplication
    --cron: Cron schedule expression
    --api-base-url: REST API base URL (optional)
    --field: Additional schema fields (repeatable)

Generated Files:
    For each pipeline, creates three files:
    1. ``domains/{domain}/schemas.py``: Pandera schema definition
    2. ``domains/{domain}/ingest/{table}.py``: Ingestion asset
    3. ``tests/test_{domain}_{table}.py``: Unit tests

See Also:
    - :mod:`phlo_dlt.scaffold`: Scaffolding implementation
    - :mod:`phlo_dlt.cli_plugin`: Plugin that exposes these commands
    - Click documentation: https://click.palletsprojects.com/

Example:
    ```bash
    # Create a new ingestion pipeline
    phlo pipeline create --domain weather --table observations --unique-key id

    # With additional fields
    phlo pipeline create \
        --domain weather \
        --table observations \
        --unique-key station_id \
        --field temperature:float \
        --field humidity:float \
        --field recorded_at:datetime
    ```

"""

from __future__ import annotations

import click
from phlo.cli.output import prompt_missing, user_error
from phlo.logging import get_logger

logger = get_logger(__name__)


@click.group(name="pipeline")
def pipeline_group() -> None:
    """Manage pipelines.

    Command group for pipeline operations including creation,
    listing, and management of ingestion and transformation pipelines.

    Subcommands:
        create: Create a new pipeline scaffold

    Example:
        ```bash
        phlo pipeline --help
        phlo pipeline create --help
        ```

    """


def _print_ingestion_next_steps(files: list[str], *, table: str) -> None:
    """Print the next commands for a generated ingestion pipeline."""
    schema_file = files[0]
    pipeline_file = files[1]
    test_file = files[2] if len(files) > 2 else None

    click.echo("\nNext steps:")
    click.echo(f"  1. Review schema: {schema_file}")
    click.echo(f"  2. Review pipeline: {pipeline_file}")
    if test_file:
        click.echo(f"  3. Run generated tests: uv run pytest {test_file} -q")
        click.echo(f"  4. Run: phlo run dlt_{table} --partition YYYY-MM-DD")
        click.echo("  5. Inspect status: phlo status")
    else:
        click.echo(f"  3. Run: phlo run dlt_{table} --partition YYYY-MM-DD")
        click.echo("  4. Inspect status: phlo status")


@pipeline_group.command("create")
@click.option(
    "--type",
    "pipeline_type",
    type=click.Choice(["ingestion"]),
    default="ingestion",
    show_default=True,
    help="Type of pipeline to create (ingestion only)",
)
@click.option("--domain", help="Domain name (e.g., weather, stripe, github); asked if missing")
@click.option("--table", help="Table name for ingestion; asked if missing")
@click.option(
    "--unique-key",
    help="Field name for deduplication (e.g., id, _id); asked if missing",
)
@click.option(
    "--cron",
    default="0 */1 * * *",
    show_default=True,
    help="Cron schedule expression",
)
@click.option(
    "--api-base-url",
    default="",
    help="REST API base URL",
)
@click.option(
    "--field",
    "fields",
    multiple=True,
    help="Additional schema field (name:type, name:type?, name:type!)",
)
def create_pipeline_cmd(
    pipeline_type: str,
    domain: str | None,
    table: str | None,
    unique_key: str | None,
    cron: str,
    api_base_url: str,
    fields: tuple[str, ...],
) -> None:
    """Create a pipeline scaffold.

    Generates the initial file structure for a new DLT ingestion pipeline:
    - Pandera schema in domains/{domain}/schemas.py
    - Ingestion asset in domains/{domain}/ingest/{table}.py
    - Unit tests in tests/test_{domain}_{table}.py

    Example:
        ```bash
        # Interactive mode (prompts for all values)
        phlo pipeline create

        # Non-interactive with all options
        phlo pipeline create \
            --type ingestion \
            --domain weather \
            --table observations \
            --unique-key station_id \
            --cron "0 */6 * * *" \
            --api-base-url "https://api.weather.com/v1" \
            --field temperature:float \
            --field humidity:float

        # Nullable and required fields
        phlo pipeline create \
            --domain users \
            --table profiles \
            --unique-key user_id \
            --field middle_name:str? \
            --field email:str!
        ```
    """
    from phlo_dlt.scaffold import create_ingestion_pipeline

    domain, table, unique_key = prompt_missing(
        "create a pipeline",
        [
            (domain, "Domain name", "--domain"),
            (table, "Table name", "--table"),
            (unique_key, "Unique key field", "--unique-key"),
        ],
    )
    logger.debug(
        "dlt_pipeline_create_started",
        pipeline_type=pipeline_type,
        domain=domain,
        table=table,
        field_count=len(fields),
    )
    click.echo(f"\nCreating {pipeline_type} pipeline for {domain}.{table}...\n")

    try:
        if pipeline_type == "ingestion":
            files = create_ingestion_pipeline(
                domain=domain,
                table_name=table,
                unique_key=unique_key,
                cron=cron,
                api_base_url=api_base_url or None,
                fields=list(fields),
            )

            click.echo("Created files:\n")
            for file_path in files:
                click.echo(f"  - {file_path}")

            _print_ingestion_next_steps(files, table=table)
            logger.info(
                "dlt_pipeline_create_succeeded",
                pipeline_type=pipeline_type,
                domain=domain,
                table=table,
                file_count=len(files),
            )
    except Exception as exc:
        logger.exception(
            "dlt_pipeline_create_failed",
            pipeline_type=pipeline_type,
            domain=domain,
            table=table,
            error=str(exc),
        )
        raise user_error(
            "could not create pipeline",
            details={
                "Pipeline": pipeline_type,
                "Table": f"{domain}.{table}",
            },
            run="phlo pipeline create --help",
        ) from exc
