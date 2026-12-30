"""Pipeline management commands.

create scaffolds a pipeline through the lazily resolved authoring provider and
prints next steps; check validates pipeline and schema files, optionally
emitting JSON.
Imported by src/phlo/cli/main.py and phlo_api.api.authoring (the pipeline authoring API).
Validates pipeline files through phlo.pipeline_validation and schema files
through the pipeline_validation capability.
"""

from __future__ import annotations

import io
from contextlib import nullcontext, redirect_stdout
from pathlib import Path
from typing import TYPE_CHECKING, Any

import click

from phlo.application.discovery import discover_capabilities
from phlo.capabilities.resolver import resolve_capability
from phlo.cli.output import json_envelope, prompt_missing, user_error
from phlo.logging import get_logger
from phlo.pipeline_authoring import (
    PipelineCreateResult,
    PipelineRequestError,
    create_pipeline_with_provider,
)
from phlo.pipeline_validation import (
    PipelineCheck,
    PipelineValidationError,
    check_pipeline_file,
    findings_text,
    validate_pipeline_file,
)
from phlo.project_layout import DOMAINS, INGEST, SCHEMAS

if TYPE_CHECKING:
    from phlo.capabilities.interfaces import PipelineValidator

logger = get_logger(__name__)


@click.group(name="pipeline")
def pipeline_group() -> None:
    """Manage pipelines."""


def _print_next_steps(steps: list[str]) -> None:
    """Print the next commands for a generated ingestion pipeline."""
    click.echo("\nNext steps:")
    for index, step in enumerate(steps, start=1):
        click.echo(f"  {index}. {step}")


def _infer_schema_path(pipeline_path: Path) -> Path | None:
    """Infer a domain schema path from a pipeline path."""
    parts = pipeline_path.parts
    if DOMAINS not in parts:
        return None
    # domains/<domain>/ingest/<table>.py
    at = parts.index(DOMAINS)
    if parts[at + 2 : at + 3] != (INGEST,):
        return None
    return Path(*parts[: at + 2], SCHEMAS)


def _asset_key_from_pipeline_path(pipeline_path: Path) -> str:
    """Infer a provider-neutral asset key hint from a pipeline file path."""
    return pipeline_path.stem


def _validate_pipeline_file(path: str) -> PipelineCheck:
    """Validate a pipeline file with every ingestion provider it uses."""
    try:
        return validate_pipeline_file(Path(path))
    except PipelineValidationError as exc:
        raise user_error(
            "pipeline is not valid",
            details=findings_text(exc.check.errors),
            run=f"phlo pipeline check {path}",
        ) from exc


def _resolve_pipeline_validator() -> PipelineValidator:
    """Resolve the installed schema validation capability."""
    discover_capabilities()
    resolution = resolve_capability("pipeline_validation")
    if resolution is None:
        raise user_error(
            "pipeline_validation capability is unavailable",
            details=["Install a package that supplies pipeline validation."],
            run="uv add phlo-pandera",
        )
    return resolution.provider


def _validate_schema_file(path: str) -> None:
    """Validate a schema file through the resolved validation capability."""
    validator = _resolve_pipeline_validator()
    try:
        validator.validate_schema_file(Path(path))
    except click.ClickException:
        raise
    except Exception as exc:
        raise click.ClickException(f"Schema validation failed for {path}: {exc}") from exc


def _create_pipeline(
    *,
    pipeline_type: str = "ingestion",
    domain: str,
    table: str,
    unique_key: str,
    cron: str,
    api_base_url: str | None = None,
    fields: list[str] | None = None,
    provider: str | None = None,
    source_kind: str | None = None,
) -> PipelineCreateResult:
    """Create a pipeline scaffold through the active pipeline authoring provider."""
    return create_pipeline_with_provider(
        project_root=Path.cwd(),
        pipeline_type=pipeline_type,
        domain=domain,
        table=table,
        unique_key=unique_key,
        cron=cron,
        api_base_url=api_base_url or None,
        fields=fields or [],
        provider=provider,
        source_kind=source_kind,
    )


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
    help="Cron schedule: five fields with numbers, such as '0 6 * * 1'",
)
@click.option(
    "--api-base-url",
    default="",
    help="REST API base URL, for --source-kind rest-api",
)
@click.option(
    "--field",
    "fields",
    multiple=True,
    help="Additional schema field (name:type, name:type?, name:type!)",
)
@click.option("--provider", help="The installed package that writes the pipeline.")
@click.option(
    "--source-kind",
    type=click.Choice(["rest-api", "partitioned-sql"]),
    default="rest-api",
    show_default=True,
    help="Which kind of source to start from, for packages that have several.",
)
@click.option("--json", "output_json", is_flag=True, help="Emit machine-readable JSON.")
def create_pipeline_cmd(
    pipeline_type: str,
    domain: str | None,
    table: str | None,
    unique_key: str | None,
    cron: str,
    api_base_url: str,
    fields: tuple[str, ...],
    provider: str | None,
    source_kind: str,
    output_json: bool,
) -> None:
    """Create the files of a new pipeline."""
    if api_base_url and source_kind == "partitioned-sql":
        raise click.UsageError("--api-base-url applies to --source-kind rest-api.")
    domain, table, unique_key = prompt_missing(
        "create a pipeline",
        [
            (domain, "Domain name", "--domain"),
            (table, "Table name", "--table"),
            (unique_key, "Unique key field", "--unique-key"),
        ],
    )
    logger.info(
        "pipeline_create_started",
        pipeline_type=pipeline_type,
        domain=domain,
        table=table,
        field_count=len(fields),
    )
    if not output_json:
        click.echo(f"\nCreating {pipeline_type} pipeline for {domain}.{table}...\n")

    try:
        if pipeline_type == "ingestion":
            result = _create_pipeline(
                pipeline_type=pipeline_type,
                domain=domain,
                table=table,
                unique_key=unique_key,
                cron=cron,
                api_base_url=api_base_url or None,
                fields=list(fields),
                provider=provider,
                source_kind=source_kind,
            )

            if output_json:
                click.echo(json_envelope(data=result.__dict__))
            else:
                click.echo("Created files:\n")
                for file_path in result.files:
                    click.echo(f"  - {file_path}")

                _print_next_steps(result.next_steps)
            logger.info(
                "pipeline_create_succeeded",
                pipeline_type=pipeline_type,
                domain=domain,
                table=table,
                file_count=len(result.files),
            )
    except Exception as exc:
        logger.exception(
            "pipeline_create_failed",
            pipeline_type=pipeline_type,
            domain=domain,
            table=table,
            error=str(exc),
        )
        details = {"Pipeline": pipeline_type, "data product": f"{domain}.{table}"}
        if isinstance(exc, PipelineRequestError | FileExistsError):
            # The user can fix these (a field type, a cron, --provider); say what is wrong.
            details["Reason"] = str(exc)
        raise user_error(
            "could not create pipeline",
            details=details,
            run="phlo pipeline create --help",
        ) from exc


def _check_one_pipeline(file: Path) -> dict[str, Any] | None:
    """Check one pipeline file and, when it is valid, the schema it infers.

    None for a file that holds something else, such as schemas.
    """
    check = check_pipeline_file(file)
    if check.no_pipeline:
        return None
    errors = findings_text(check.errors)
    schema_path = _infer_schema_path(file)
    has_schema = bool(schema_path and schema_path.exists())
    schema_validated = False
    if check.valid and has_schema:
        try:
            _validate_schema_file(str(schema_path))
            schema_validated = True
        except click.ClickException as exc:
            errors.append(exc.format_message())
        except Exception as exc:
            errors.append(f"Schema validation failed for {schema_path}: {exc}")
    return {
        "pipeline_path": str(file),
        "valid": check.valid and not errors,
        "providers": list(check.providers),
        "schema_path": str(schema_path) if has_schema else None,
        "schema_validated": schema_validated,
        "errors": errors,
        "warnings": findings_text(check.warnings),
    }


def _check_pipeline_directory(directory: Path, output_json: bool) -> None:
    """Check every pipeline file under a directory, reporting each one."""
    files = sorted(f for f in directory.rglob("*.py") if not f.name.startswith("__"))
    if not files:
        raise user_error(
            f"no pipeline files in {directory}",
            run="phlo pipeline create",
        )
    results = []
    others = []
    for file in files:
        # Imports and validators may print; keep that out of a JSON answer.
        with redirect_stdout(io.StringIO()) if output_json else nullcontext():
            result = _check_one_pipeline(file)
        if result is None:
            others.append(str(file))
            if not output_json:
                click.echo(f"No ingestion pipeline: {file}")
            continue
        results.append(result)
        if output_json:
            continue
        state = "valid" if result["valid"] else "not valid"
        providers = f" ({', '.join(result['providers'])})" if result["providers"] else ""
        click.echo(f"Pipeline {state}: {file}{providers}")
        for error in result["errors"]:
            click.echo(f"  Error: {error}")
        for warning in result["warnings"]:
            click.echo(f"  Warning: {warning}")
        if result["schema_validated"]:
            click.echo(f"  Schema valid: {result['schema_path']}")
    invalid = [result["pipeline_path"] for result in results if not result["valid"]]
    if output_json:
        click.echo(
            json_envelope(
                data={"valid": not invalid, "files": results, "others": others},
                errors=[f"Pipeline is not valid: {path}" for path in invalid],
            )
        )
        if invalid:
            raise SystemExit(1)
        return
    if invalid:
        raise user_error(
            f"{len(invalid)} of {len(results)} pipeline files are not valid",
            run=f"phlo pipeline check {invalid[0]}",
        )
    click.echo(
        "The pipeline file is valid."
        if len(results) == 1
        else f"All {len(results)} pipeline files are valid."
        if results
        else "There is no ingestion pipeline to check yet."
    )


@pipeline_group.command("check")
@click.argument("pipeline_file", type=click.Path())
@click.option("--json", "output_json", is_flag=True, help="Emit machine-readable JSON.")
def check_pipeline_cmd(pipeline_file: str, output_json: bool) -> None:
    """Check a pipeline and its schema before you run it.

    Pass a directory to check every pipeline file under it.

    Examples:
        phlo pipeline check domains/weather/ingest/observations.py
        phlo pipeline check domains/weather/
    """
    pipeline_path = Path(pipeline_file)
    if not pipeline_path.exists():
        raise user_error(
            "pipeline file not found",
            missing=str(pipeline_path),
            run="phlo pipeline create",
        )
    if pipeline_path.is_dir():
        _check_pipeline_directory(pipeline_path, output_json)
        return

    schema_path = _infer_schema_path(pipeline_path)

    if output_json:
        with redirect_stdout(io.StringIO()):
            check = _validate_pipeline_file(str(pipeline_path))
    else:
        check = _validate_pipeline_file(str(pipeline_path))

    if not output_json:
        click.echo(f"Pipeline valid: {pipeline_path} ({', '.join(check.providers)})")
        for warning in findings_text(check.warnings):
            click.echo(f"  Warning: {warning}")

    # Only providers that validate rows against a schema file generate one;
    # a pipeline without it (Sling, files) is still complete.
    schema_validated = False
    if schema_path and schema_path.exists():
        try:
            if output_json:
                with redirect_stdout(io.StringIO()):
                    _validate_schema_file(str(schema_path))
            else:
                _validate_schema_file(str(schema_path))
        except click.ClickException:
            raise
        except Exception as exc:
            raise click.ClickException(
                f"Schema validation failed for {schema_path}: {exc}"
            ) from exc
        schema_validated = True
        if not output_json:
            click.echo(f"Schema valid: {schema_path}")

    asset_keys = list(check.asset_keys)
    asset_key = asset_keys[0] if asset_keys else _asset_key_from_pipeline_path(pipeline_path)
    payload = {
        "valid": True,
        "pipeline_path": str(pipeline_path),
        "schema_path": str(schema_path) if schema_path and schema_path.exists() else None,
        "schema_validated": schema_validated,
        "providers": list(check.providers),
        "asset_keys": asset_keys,
        "warnings": findings_text(check.warnings),
        "asset_key": asset_key,
        "next_command": f"phlo run {asset_key}",
    }
    if output_json:
        click.echo(json_envelope(data=payload))
    else:
        click.echo(f"Next: phlo run {asset_key}")
