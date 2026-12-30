"""
Schema management CLI commands.

Provides commands to:
- List and inspect Pandera schemas
- Show schema details and constraints
- Diff schema versions
- Validate schema syntax
"""

from __future__ import annotations

import ast
import inspect
import json
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any, get_type_hints

import click
from phlo.cli.output import echo_json, json_option, user_error
from phlo.logging import get_logger
from rich.console import Console
from rich.syntax import Syntax
from rich.table import Table

from phlo_pandera.cli_schema_codegen import generate as codegen_generate
from phlo_pandera.cli_schema_utils import classify_schema_change, discover_pandera_schemas
from phlo_pandera.cli_validate import validate_schema
from phlo_pandera.schema_extractor import PanderaSchemaExtractor

if TYPE_CHECKING:
    from collections.abc import Sequence

console = Console()
logger = get_logger(__name__)


@click.group()
def schema():
    """Manage Pandera schemas and schema validation."""


@schema.command()
@click.option(
    "--domain",
    help="Filter by domain",
    default=None,
)
@click.option(
    "--json", "format", flag_value="json", default="table", help="Return a structured result."
)
def list(domain: str | None, format: str):
    """List all available Pandera schemas with name, field count, and file path.

    Optionally filters by domain; prints results as a table or JSON.

    Example:
        ```bash
        phlo schema list                 # List all schemas
        phlo schema list --domain sales
        phlo schema list --json
        ```

    """
    try:
        schemas = discover_pandera_schemas()

        if not schemas:
            if format == "json":
                click.echo("{}")
                return
            console.print(
                "[yellow]No schemas found[/yellow] in a schemas.py under domains/. A schema "
                "in another file, such as next to its load, works but is not listed here."
            )
            return

        # Filter by domain if specified
        if domain:
            schemas = {
                name: schema for name, schema in schemas.items() if domain.lower() in name.lower()
            }

        if not schemas:
            if format == "json":
                click.echo("{}")
                return
            console.print(f"[yellow]No schemas found for domain: {domain}[/yellow]")
            return

        if format == "json":
            output = {
                name: {
                    "fields": len(schema.__annotations__),
                    "location": str(Path(schema.__module__.replace(".", "/")).with_suffix(".py")),
                }
                for name, schema in schemas.items()
            }
            click.echo(json.dumps(output, indent=2))
        else:
            table = Table(title="Available Schemas")
            table.add_column("Name", style="cyan")
            table.add_column("Fields", justify="right")
            table.add_column("Module", style="magenta")

            for name in sorted(schemas.keys()):
                schema_cls = schemas[name]
                field_count = len(schema_cls.__annotations__)
                module = schema_cls.__module__
                table.add_row(name, str(field_count), module)

            console.print(table)

    except Exception as e:
        logger.exception(
            "schema_list_failed",
            domain=domain,
            output_format=format,
            error=str(e),
        )
        raise user_error("could not list schemas", run="phlo schema list --help") from e


@schema.command("inspect")
@click.argument("schema_name")
@click.option(
    "--iceberg",
    is_flag=True,
    help="Show Iceberg schema equivalent",
)
@json_option
def show(output_json: bool, schema_name: str, iceberg: bool):
    """Show a schema's fields, types, constraints, and descriptions.

    With --iceberg, prints the equivalent Iceberg schema instead.

    Example:
        ```bash
        phlo schema inspect OrderSchema
        phlo schema inspect OrderSchema --iceberg
        ```

    """
    try:
        schemas = discover_pandera_schemas()

        if schema_name not in schemas:
            raise user_error(
                f"Schema not found: {schema_name}",
                details=[f"Available schemas: {', '.join(sorted(schemas.keys()))}"],
                run="phlo schema list",
                reason_code="schema_not_found",
            )

        schema_cls = schemas[schema_name]
        fields = _described_fields(schema_cls)

        if output_json:
            echo_json(
                {
                    "name": schema_name,
                    "module": schema_cls.__module__,
                    "fields": fields,
                    "iceberg": _pandera_to_iceberg_example(schema_cls) if iceberg else None,
                }
            )
            return

        # Show basic info
        console.print(f"\n[bold blue]{schema_name}[/bold blue]")
        console.print(f"Module: {schema_cls.__module__}")
        console.print(f"Fields: {len(fields)}\n")

        # Show fields
        table = Table(title="Fields")
        table.add_column("Name", style="cyan")
        table.add_column("Type", style="green")
        table.add_column("Required", justify="center")
        table.add_column("Nulls", justify="center")
        table.add_column("Constraints")
        table.add_column("Description", style="dim")

        for field in fields:
            table.add_row(
                field["name"],
                field["type"],
                "✓" if field["required"] else "",
                "✓" if field["nullable"] else "",
                ", ".join(field["constraints"]),
                field["description"] or "",
            )

        console.print(table)

        if iceberg:
            console.print("\n[bold]Iceberg Schema Equivalent:[/bold]")
            iceberg_equiv = _pandera_to_iceberg_example(schema_cls)
            syntax = Syntax(iceberg_equiv, "yaml", theme="monokai", line_numbers=True)
            console.print(syntax)

    except click.ClickException:
        raise
    except Exception as e:
        logger.exception(
            "schema_show_failed",
            schema_name=schema_name,
            iceberg=iceberg,
            error=str(e),
        )
        raise user_error(
            f"could not show schema: {e}",
            details={"Schema": schema_name},
            run="phlo schema list",
        ) from e


@schema.command()
@click.argument("schema_name")
@click.option(
    "--old",
    default="HEAD~1",
    help="Old version (git ref or file path)",
)
@click.option(
    "--json",
    "format",
    flag_value="json",
    default="text",
    help="Return a structured result.",
)
def diff(schema_name: str, old: str, format: str):
    """Compare a schema version against an older one.

    Detects added/removed/modified fields, classifies changes as safe or
    breaking, and prints the diff as text or JSON. The old version may be a
    git ref (default HEAD~1) or a file path.

    Example:
        ```bash
        phlo schema diff OrderSchema --old HEAD~1
        phlo schema diff OrderSchema --old main
        phlo schema diff OrderSchema --old domains/orders_previous/schemas.py
        ```

    """
    try:
        schemas = discover_pandera_schemas()

        if schema_name not in schemas:
            console.print(f"[red]Schema not found: {schema_name}[/red]")
            sys.exit(1)

        schema_cls = schemas[schema_name]
        new_fields = _load_current_schema(schema_cls, schema_name)
        old_fields = _load_old_schema(schema_cls, schema_name, old)
        classification, details = classify_schema_change(
            {name: field.type for name, field in old_fields.items()},
            {name: field.type for name, field in new_fields.items()},
            old_nullable=[name for name, field in old_fields.items() if field.nullable],
            new_nullable=[name for name, field in new_fields.items() if field.nullable],
        )
        new_schema = {name: field.annotation for name, field in new_fields.items()}
        old_schema = {name: field.annotation for name, field in old_fields.items()}

        if format == "json":
            output = {
                "classification": classification,
                "details": details,
                "old_schema": old_schema,
                "new_schema": new_schema,
            }
            click.echo(json.dumps(output, indent=2))
        else:
            console.print(f"\n[bold blue]Schema Diff: {schema_name}[/bold blue]")
            console.print(f"Old schema fields: {len(old_schema)}")
            console.print(f"New schema fields: {len(new_schema)}")

            table = Table(title=f"Classification: {classification}")
            table.add_column("Change Type")
            table.add_column("Details")

            for detail in details:
                table.add_row("Field Change", detail)

            console.print(table)

    except Exception as e:
        logger.exception(
            "schema_diff_failed",
            schema_name=schema_name,
            old_ref=old,
            output_format=format,
            error=str(e),
        )
        raise user_error(
            "could not diff schema",
            details={
                "Schema": schema_name,
                "Old": old,
                "Reason": str(e),
            },
            run="phlo schema diff --help",
        ) from e


@dataclass(frozen=True, slots=True)
class SchemaField:
    """A column as a schema's source declares it; ``type`` is the annotation without ``None``."""

    annotation: str
    type: str
    nullable: bool


def _load_current_schema(schema_cls: type, schema_name: str) -> dict[str, SchemaField]:
    """Load the current schema's columns from source when possible."""
    source_path = getattr(schema_cls, "__phlo_schema_source_path__", None)
    if source_path is None:
        source_path = inspect.getsourcefile(schema_cls)
    if source_path is not None:
        current_path = Path(source_path)
        if current_path.exists():
            return _extract_schema_fields(
                current_path.read_text(),
                schema_name,
                str(current_path),
            )

    return {
        name: SchemaField(str(type_), str(type_), nullable=False)
        for name, type_ in schema_cls.__annotations__.items()
    }


def _load_old_schema(schema_cls: type, schema_name: str, old_ref: str) -> dict[str, SchemaField]:
    """Load a previous schema's columns from a file path or git ref.

    Raises: ValueError when the schema cannot be loaded from the reference.

    """
    source_path = getattr(schema_cls, "__phlo_schema_source_path__", None)
    if source_path is None:
        source_path = inspect.getsourcefile(schema_cls)
    if source_path is None:
        raise ValueError(f"Could not determine source file for schema '{schema_name}'")

    current_path = Path(source_path).resolve()
    old_path = Path(old_ref)
    if old_path.is_file():
        source = old_path.read_text()
        return _extract_schema_fields(source, schema_name, str(old_path))

    try:
        repo_root = _get_repo_root()
        relative_path = current_path.relative_to(repo_root)
        result = subprocess.run(
            ["git", "show", f"{old_ref}:{relative_path.as_posix()}"],
            check=True,
            capture_output=True,
            text=True,
        )
    except subprocess.CalledProcessError as exc:
        stderr = exc.stderr.strip()
        raise ValueError(
            f"Could not load schema '{schema_name}' from git ref '{old_ref}'"
            + (f": {stderr}" if stderr else "")
        ) from exc

    return _extract_schema_fields(result.stdout, schema_name, f"{old_ref}:{relative_path}")


def _extract_schema_fields(
    source: str, schema_name: str, source_label: str
) -> dict[str, SchemaField]:
    """Extract a schema class's columns from its source without importing it.

    Raises: ValueError when the schema class is missing or has no annotated fields.

    """
    module = ast.parse(source, filename=source_label)
    for node in module.body:
        if isinstance(node, ast.ClassDef) and node.name == schema_name:
            fields = {
                _column_name(statement.target.id, statement.value): _schema_field(statement)
                for statement in node.body
                if isinstance(statement, ast.AnnAssign) and isinstance(statement.target, ast.Name)
            }
            if fields:
                return fields
            raise ValueError(f"Schema '{schema_name}' has no annotated fields in {source_label}")
    raise ValueError(f"Schema '{schema_name}' not found in {source_label}")


def _column_name(attribute: str, value: ast.expr | None) -> str:
    """The name a field's column has in the table: its ``alias``, else its own."""
    for keyword in value.keywords if isinstance(value, ast.Call) else ():
        if (
            keyword.arg == "alias"
            and isinstance(keyword.value, ast.Constant)
            and keyword.value.value
        ):
            return str(keyword.value.value)
    return attribute


def _schema_field(statement: ast.AnnAssign) -> SchemaField:
    """Read a column's annotation, its type, and whether it takes nulls."""
    plain = _without_none(statement.annotation)
    nullable = ast.unparse(plain) != ast.unparse(statement.annotation)
    if isinstance(statement.value, ast.Call):
        for keyword in statement.value.keywords:
            if keyword.arg == "nullable" and isinstance(keyword.value, ast.Constant):
                nullable = bool(keyword.value.value)
    return SchemaField(ast.unparse(statement.annotation), ast.unparse(plain), nullable)


def _without_none(annotation: ast.expr) -> ast.expr:
    """``X`` of ``X | None`` or ``Optional[X]``; any other annotation as it is."""
    if isinstance(annotation, ast.BinOp) and isinstance(annotation.op, ast.BitOr):
        for kept, other in (
            (annotation.left, annotation.right),
            (annotation.right, annotation.left),
        ):
            if isinstance(other, ast.Constant) and other.value is None:
                return kept
    if isinstance(annotation, ast.Subscript) and ast.unparse(annotation.value).endswith("Optional"):
        return annotation.slice
    return annotation


def _get_repo_root() -> Path:
    """Resolve the git repository root for schema diff lookups."""
    result = subprocess.run(
        ["git", "rev-parse", "--show-toplevel"],
        check=True,
        capture_output=True,
        text=True,
    )
    return Path(result.stdout.strip()).resolve()


def _described_fields(schema_cls: Any) -> Sequence[dict[str, Any]]:
    """What each column of a Pandera model is called, holds, requires and means."""
    columns = schema_cls.to_schema().columns
    described = []
    for attribute, annotation in get_type_hints(schema_cls).items():
        # On a model's class, a field reads as the name of its column.
        name = getattr(schema_cls, attribute, None)
        column = columns.get(name) if isinstance(name, str) else None
        type_name = annotation.__name__ if isinstance(annotation, type) else str(annotation)
        if column is None:
            if attribute in schema_cls.__annotations__:
                # Pandera passes over a name that starts with an underscore.
                described.append(
                    {
                        "name": attribute,
                        "type": type_name,
                        "required": False,
                        "nullable": True,
                        "constraints": ["not checked: starts with _"],
                        "description": None,
                    }
                )
            continue
        described.append(
            {
                "name": column.name,
                "type": type_name,
                "required": column.required,
                "nullable": column.nullable,
                "constraints": [
                    *(["unique"] if column.unique else []),
                    *(str(check.error or check.name) for check in column.checks),
                ],
                "description": column.description,
            }
        )
    return described


def _pandera_to_iceberg_example(schema_cls) -> str:
    """The Iceberg columns that a Pandera model stands for, as YAML."""
    lines = ["schema:"]
    for field in PanderaSchemaExtractor().extract(schema_cls).fields:
        lines.append(f"  {field.name}:")
        # A decimal has the same name in Iceberg.
        lines.append(f"    type: {_ICEBERG_TYPES.get(field.dtype, field.dtype)}")
        lines.append(f"    required: {str(not field.nullable).lower()}")
    return "\n".join(lines)


_ICEBERG_TYPES = {
    "string": "string",
    "int64": "long",
    "float64": "double",
    "bool": "boolean",
    "timestamptz": "timestamptz",
    "date": "date",
    "binary": "binary",
}


schema.add_command(codegen_generate)


schema.add_command(validate_schema)
