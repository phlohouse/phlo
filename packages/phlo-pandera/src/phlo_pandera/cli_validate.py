"""
Validate Command

Validates Pandera schemas and Phlo configurations.
"""

import importlib.util
import sys
from pathlib import Path
from typing import Any, List, Tuple

import click
from rich.console import Console
from rich.table import Table

from phlo.cli.output import user_error
from phlo.logging import get_logger

console = Console()
logger = get_logger(__name__)


@click.command("validate")
@click.argument("schema_file", type=click.Path(dir_okay=False))
@click.option(
    "--check-constraints/--no-check-constraints",
    default=True,
    show_default=True,
    help="Check that constraints are defined.",
)
@click.option(
    "--check-descriptions/--no-check-descriptions",
    default=True,
    show_default=True,
    help="Check that fields have descriptions.",
)
def validate_schema(
    schema_file: str,
    check_constraints: bool,
    check_descriptions: bool,
):
    """Check a Pandera schema file.

    Checks DataFrameModel syntax, field descriptions, constraints, and type
    annotations; exits 0 when valid and 1 when issues are found.

    Example:
        ```bash
        # Validate a schema
        phlo schema validate workflows/schemas/weather.py

        # Validate without checking descriptions
        phlo schema validate workflows/schemas/weather.py --no-check-descriptions
        ```

    """
    schema_path = Path(schema_file)
    if not schema_path.exists():
        raise user_error(
            f"Schema file not found: {schema_path}",
            run="phlo workflow create",
            reason_code="schema_file_missing",
        )

    console.print(f"\n[bold blue]🔍 Validating Schema[/bold blue]: {schema_file}\n")

    # Load the module
    schema_module = _load_module_from_file(schema_path)
    if schema_module is None:
        console.print("[red]✗ Failed to load schema file[/red]")
        sys.exit(1)

    # Find Pandera DataFrameModel classes
    schema_classes = _find_pandera_schemas(schema_module)

    if not schema_classes:
        console.print("[yellow]⚠ No Pandera DataFrameModel classes found[/yellow]")
        sys.exit(1)

    console.print(f"[green]✓[/green] Found {len(schema_classes)} schema(s)\n")

    # Validate each schema
    all_valid = True
    for schema_class in schema_classes:
        is_valid = _validate_single_schema(
            schema_class,
            check_constraints=check_constraints,
            check_descriptions=check_descriptions,
        )
        all_valid = all_valid and is_valid

    # Summary
    if all_valid:
        console.print("\n[bold green]✓ All schemas are valid![/bold green]")
    else:
        console.print("\n[bold yellow]⚠ Some issues found (see above)[/bold yellow]")
        sys.exit(1)


def _load_module_from_file(file_path: Path) -> Any:
    """Load a Python module from a file path; returns None if loading fails."""
    import_root = _project_import_root(file_path)
    import_root_str = str(import_root)
    # The project root goes on sys.path only while the module executes so
    # workflow-local imports resolve; it is removed afterwards to avoid
    # polluting the CLI process for later loads.
    inserted_import_root = import_root_str not in sys.path
    try:
        if inserted_import_root:
            sys.path.insert(0, import_root_str)
        spec = importlib.util.spec_from_file_location("schema_module", file_path)
        if spec and spec.loader:
            module = importlib.util.module_from_spec(spec)
            sys.modules["schema_module"] = module
            spec.loader.exec_module(module)
            return module
    except Exception as e:
        logger.exception(
            "validate_schema_module_load_failed",
            schema_path=str(file_path),
            error=str(e),
        )
        console.print("[red]Could not load schema file[/red]")
        return None
    finally:
        if inserted_import_root:
            sys.path.remove(import_root_str)


def _project_import_root(file_path: Path) -> Path:
    """Return the project root needed for workflow-local imports."""
    path = file_path.resolve()
    parts = path.parts
    if "workflows" not in parts:
        return Path.cwd().resolve()

    workflows_index = parts.index("workflows")
    if workflows_index == 0:
        return Path.cwd().resolve()
    return Path(*parts[:workflows_index])


def _find_pandera_schemas(module: Any) -> List[Any]:
    """Find all Pandera DataFrameModel subclasses in a module."""
    # pandera.DataFrameModel is a deprecated alias class, not the base that
    # pandera.pandas models (and PhloSchema) subclass.
    from pandera.pandas import DataFrameModel as dataframe_model

    schemas = []
    for name in dir(module):
        obj = getattr(module, name)
        # Only the schemas this file defines, not bases it imports (PhloSchema).
        if (
            isinstance(obj, type)
            and issubclass(obj, dataframe_model)
            and obj is not dataframe_model
            and obj.__module__ == module.__name__
        ):
            schemas.append(obj)

    return schemas


def _validate_single_schema(
    schema_class: Any,
    check_constraints: bool,
    check_descriptions: bool,
) -> bool:
    """Validate one Pandera schema class; returns True when no issues are found."""
    console.print(f"[bold cyan]{schema_class.__name__}[/bold cyan]")

    issues: List[Tuple[str, str]] = []
    warnings: List[Tuple[str, str]] = []

    try:
        # Convert to schema object
        schema = schema_class.to_schema()

        # Check each field
        for field_name, field in schema.columns.items():
            # Check for description
            if check_descriptions:
                if not field.description or field.description.strip() == "":
                    warnings.append((field_name, "Missing description"))

            # Check for constraints
            if check_constraints:
                if not field.checks:
                    # Only warn for numeric types that might benefit from constraints
                    if hasattr(field, "dtype") and str(field.dtype) in [
                        "int64",
                        "float64",
                    ]:
                        warnings.append(
                            (
                                field_name,
                                "No constraints defined (consider adding ge/le/gt/lt)",
                            )
                        )

        # Display results in table
        if issues or warnings:
            table = Table(show_header=True, header_style="bold")
            table.add_column("Field", style="cyan")
            table.add_column("Issue", style="yellow" if not issues else "red")

            for field, issue in issues:
                table.add_row(field, f"❌ {issue}")

            for field, warning in warnings:
                table.add_row(field, f"⚠️  {warning}")

            console.print(table)
        else:
            console.print("  [green]✓ No issues found[/green]")

        # Summary for this schema
        field_count = len(schema.columns)
        console.print(f"  [dim]Fields: {field_count}[/dim]")

        if hasattr(schema_class, "Config"):
            config = schema_class.Config
            if hasattr(config, "strict"):
                console.print(f"  [dim]Strict mode: {config.strict}[/dim]")
            if hasattr(config, "coerce"):
                console.print(f"  [dim]Coerce types: {config.coerce}[/dim]")

        console.print()

        return len(issues) == 0

    except Exception as e:
        logger.exception(
            "validate_single_schema_failed",
            schema_name=getattr(schema_class, "__name__", type(schema_class).__name__),
            error=str(e),
        )
        console.print("  [red]✗ Could not validate schema[/red]\n")
        return False
