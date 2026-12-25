"""Workflow management commands.

create scaffolds a workflow through the lazily resolved authoring provider and
prints next steps; check validates workflow and schema files, optionally
emitting JSON.
Imported by src/phlo/cli/main.py and phlo_api.api.authoring (the workflow authoring API).
Validates workflow files through phlo.workflow_validation and schema files
through the workflow_validation capability.
"""

from __future__ import annotations

import io
from contextlib import nullcontext, redirect_stdout
from pathlib import Path
from typing import Any

import click

from phlo.application.discovery import discover_capabilities
from phlo.capabilities.interfaces import WorkflowValidator
from phlo.capabilities.resolver import resolve_capability
from phlo.cli.output import json_envelope, prompt_missing, user_error
from phlo.logging import get_logger
from phlo.workflow_authoring import (
    WorkflowCreateResult,
    WorkflowRequestError,
    create_workflow_with_provider,
)
from phlo.workflow_validation import (
    WorkflowCheck,
    WorkflowValidationError,
    check_workflow_file,
    findings_text,
    validate_workflow_file,
)

logger = get_logger(__name__)


@click.group(name="workflow")
def workflow_group() -> None:
    """Manage workflows."""


def _print_next_steps(steps: list[str]) -> None:
    """Print the next commands for a generated ingestion workflow."""
    click.echo("\nNext steps:")
    for index, step in enumerate(steps, start=1):
        click.echo(f"  {index}. {step}")


def _infer_schema_path(workflow_path: Path) -> Path | None:
    """Infer a domain schema path from a workflow path."""
    parts = workflow_path.parts
    if "workflows" not in parts or "ingestion" not in parts:
        return None
    workflows_index = parts.index("workflows")
    ingestion_index = parts.index("ingestion")
    if ingestion_index + 1 >= len(parts):
        return None
    domain = parts[ingestion_index + 1]
    root = Path(*parts[:workflows_index]) if workflows_index > 0 else Path()
    return root / "workflows" / "schemas" / f"{domain}.py"


def _asset_key_from_workflow_path(workflow_path: Path) -> str:
    """Infer a provider-neutral asset key hint from a workflow file path."""
    return workflow_path.stem


def _validate_workflow_file(path: str) -> WorkflowCheck:
    """Validate a workflow file with every ingestion provider it uses."""
    try:
        return validate_workflow_file(Path(path))
    except WorkflowValidationError as exc:
        raise user_error(
            "workflow is not valid",
            details=findings_text(exc.check.errors),
            run=f"phlo workflow check {path}",
        ) from exc


def _resolve_workflow_validator() -> WorkflowValidator:
    """Resolve the installed schema validation capability."""
    discover_capabilities()
    resolution = resolve_capability("workflow_validation")
    if resolution is None:
        raise user_error(
            "workflow_validation capability is unavailable",
            details=["Install a provider that supplies workflow validation."],
            run="uv add phlo-pandera",
        )
    return resolution.provider


def _validate_schema_file(path: str) -> None:
    """Validate a schema file through the resolved validation capability."""
    validator = _resolve_workflow_validator()
    try:
        validator.validate_schema_file(Path(path))
    except click.ClickException:
        raise
    except Exception as exc:
        raise click.ClickException(f"Schema validation failed for {path}: {exc}") from exc


def _create_workflow(
    *,
    workflow_type: str = "ingestion",
    domain: str,
    table: str,
    unique_key: str,
    cron: str,
    api_base_url: str | None = None,
    fields: list[str] | None = None,
    provider: str | None = None,
    source_kind: str | None = None,
) -> WorkflowCreateResult:
    """Create a workflow scaffold through the active workflow authoring provider."""
    return create_workflow_with_provider(
        project_root=Path.cwd(),
        workflow_type=workflow_type,
        domain=domain,
        table=table,
        unique_key=unique_key,
        cron=cron,
        api_base_url=api_base_url or None,
        fields=fields or [],
        provider=provider,
        source_kind=source_kind,
    )


@workflow_group.command("create")
@click.option(
    "--type",
    "workflow_type",
    type=click.Choice(["ingestion"]),
    default="ingestion",
    show_default=True,
    help="Type of workflow to create (ingestion only)",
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
@click.option("--provider", help="Workflow authoring provider capability to use.")
@click.option(
    "--source-kind",
    type=click.Choice(["rest-api", "partitioned-sql"]),
    default="rest-api",
    show_default=True,
    help="Source template style for providers that support multiple ingestion patterns.",
)
@click.option("--json", "output_json", is_flag=True, help="Emit machine-readable JSON.")
def create_workflow_cmd(
    workflow_type: str,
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
    """Create a workflow scaffold."""
    if api_base_url and source_kind == "partitioned-sql":
        raise click.UsageError("--api-base-url applies to --source-kind rest-api.")
    domain, table, unique_key = prompt_missing(
        "create a workflow",
        [
            (domain, "Domain name", "--domain"),
            (table, "Table name", "--table"),
            (unique_key, "Unique key field", "--unique-key"),
        ],
    )
    logger.info(
        "workflow_create_started",
        workflow_type=workflow_type,
        domain=domain,
        table=table,
        field_count=len(fields),
    )
    if not output_json:
        click.echo(f"\nCreating {workflow_type} workflow for {domain}.{table}...\n")

    try:
        if workflow_type == "ingestion":
            result = _create_workflow(
                workflow_type=workflow_type,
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
                "workflow_create_succeeded",
                workflow_type=workflow_type,
                domain=domain,
                table=table,
                file_count=len(result.files),
            )
    except Exception as exc:
        logger.exception(
            "workflow_create_failed",
            workflow_type=workflow_type,
            domain=domain,
            table=table,
            error=str(exc),
        )
        details = {"Workflow": workflow_type, "Dataset": f"{domain}.{table}"}
        if isinstance(exc, WorkflowRequestError | FileExistsError):
            # The user can fix these (a field type, a cron, --provider); say what is wrong.
            details["Reason"] = str(exc)
        raise user_error(
            "could not create workflow",
            details=details,
            run="phlo workflow create --help",
        ) from exc


def _check_one_workflow(file: Path) -> dict[str, Any] | None:
    """Check one workflow file and, when it is valid, the schema it infers.

    None for a file that holds something else, such as schemas.
    """
    check = check_workflow_file(file)
    if check.no_workflow:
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
        "workflow_path": str(file),
        "valid": check.valid and not errors,
        "providers": list(check.providers),
        "schema_path": str(schema_path) if has_schema else None,
        "schema_validated": schema_validated,
        "errors": errors,
        "warnings": findings_text(check.warnings),
    }


def _check_workflow_directory(directory: Path, output_json: bool) -> None:
    """Check every workflow file under a directory, reporting each one."""
    files = sorted(f for f in directory.rglob("*.py") if not f.name.startswith("__"))
    if not files:
        raise user_error(
            f"no workflow files in {directory}",
            run="phlo workflow create",
        )
    results = []
    others = []
    for file in files:
        # Imports and validators may print; keep that out of a JSON answer.
        with redirect_stdout(io.StringIO()) if output_json else nullcontext():
            result = _check_one_workflow(file)
        if result is None:
            others.append(str(file))
            if not output_json:
                click.echo(f"No ingestion workflow: {file}")
            continue
        results.append(result)
        if output_json:
            continue
        state = "valid" if result["valid"] else "not valid"
        providers = f" ({', '.join(result['providers'])})" if result["providers"] else ""
        click.echo(f"Workflow {state}: {file}{providers}")
        for error in result["errors"]:
            click.echo(f"  Error: {error}")
        for warning in result["warnings"]:
            click.echo(f"  Warning: {warning}")
        if result["schema_validated"]:
            click.echo(f"  Schema valid: {result['schema_path']}")
    invalid = [result["workflow_path"] for result in results if not result["valid"]]
    if output_json:
        click.echo(
            json_envelope(
                data={"valid": not invalid, "files": results, "others": others},
                errors=[f"Workflow is not valid: {path}" for path in invalid],
            )
        )
        if invalid:
            raise SystemExit(1)
        return
    if invalid:
        raise user_error(
            f"{len(invalid)} of {len(results)} workflow files are not valid",
            run=f"phlo workflow check {invalid[0]}",
        )
    click.echo(
        "The workflow file is valid."
        if len(results) == 1
        else f"All {len(results)} workflow files are valid."
        if results
        else "There is no ingestion workflow to check yet."
    )


@workflow_group.command("check")
@click.argument("workflow_file", type=click.Path())
@click.option("--json", "output_json", is_flag=True, help="Emit machine-readable JSON.")
def check_workflow_cmd(workflow_file: str, output_json: bool) -> None:
    """Validate a workflow and its inferred schema before materialization.

    Pass a directory to check every workflow file under it.

    Examples:
        phlo workflow check workflows/ingestion/weather/observations.py
        phlo workflow check workflows/ingestion/
    """
    workflow_path = Path(workflow_file)
    if not workflow_path.exists():
        raise user_error(
            "workflow file not found",
            missing=str(workflow_path),
            run="phlo workflow create",
        )
    if workflow_path.is_dir():
        _check_workflow_directory(workflow_path, output_json)
        return

    schema_path = _infer_schema_path(workflow_path)

    if output_json:
        with redirect_stdout(io.StringIO()):
            check = _validate_workflow_file(str(workflow_path))
    else:
        check = _validate_workflow_file(str(workflow_path))

    if not output_json:
        click.echo(f"Workflow valid: {workflow_path} ({', '.join(check.providers)})")
        for warning in findings_text(check.warnings):
            click.echo(f"  Warning: {warning}")

    # Only providers that validate rows against a schema file generate one;
    # a workflow without it (Sling, files) is still complete.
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
    asset_key = asset_keys[0] if asset_keys else _asset_key_from_workflow_path(workflow_path)
    payload = {
        "valid": True,
        "workflow_path": str(workflow_path),
        "schema_path": str(schema_path) if schema_path and schema_path.exists() else None,
        "schema_validated": schema_validated,
        "providers": list(check.providers),
        "asset_keys": asset_keys,
        "warnings": findings_text(check.warnings),
        "asset_key": asset_key,
        "next_command": f"phlo materialize {asset_key}",
    }
    if output_json:
        click.echo(json_envelope(data=payload))
    else:
        click.echo(f"Next: phlo materialize {asset_key}")
