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

from phlo.logging import get_logger

console = Console()
logger = get_logger(__name__)


@click.command()
@click.argument("schema_file", type=click.Path(dir_okay=False))
@click.option(
    "--check-constraints",
    is_flag=True,
    default=True,
    help="Check that constraints are defined (default: True)",
)
@click.option(
    "--check-descriptions",
    is_flag=True,
    default=True,
    help="Check that fields have descriptions (default: True)",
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
        phlo validate-schema workflows/schemas/weather.py

        # Validate without checking descriptions
        phlo validate-schema workflows/schemas/weather.py --no-check-descriptions
        ```

    """
    schema_path = Path(schema_file)
    if not schema_path.exists():
        raise click.ClickException(
            f"Schema file not found: {schema_path}\n\nRun: phlo workflow create"
        )

    console.print(f"\n[bold blue]🔍 Validating Schema[/bold blue]: {schema_file}\n")

    # Load the module
    schema_module = _load_module_from_file(schema_path)
    if schema_module is None:
        console.print("[red]✗ Failed to load schema file[/red]")
        raise click.Abort()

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
    import pandera as pa

    dataframe_model = getattr(pa, "DataFrameModel", None)
    if dataframe_model is None:
        return []

    schemas = []
    for name in dir(module):
        obj = getattr(module, name)
        if isinstance(obj, type) and issubclass(obj, dataframe_model):
            # Exclude the base DataFrameModel itself
            if obj is not dataframe_model:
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


@click.command()
@click.argument("asset_file", type=click.Path())
@click.option(
    "--fix",
    is_flag=True,
    default=False,
    help="Has no effect; nothing is changed automatically.",
)
def validate_workflow(asset_file: str, fix: bool):
    """Check ingestion workflow files.

    Each file is checked by the ingestion provider that defines it (DLT, Sling,
    files or any installed provider); exits 0 when valid and 1 when issues are
    found.

    Example:
        ```bash
        phlo validate-workflow workflows/ingestion/weather/observations.py
        phlo validate-workflow workflows/ingestion/  # Validate directory
        ```

    """
    from phlo.workflow_validation import check_workflow_file

    console.print("\n[bold blue]🔍 Validating Workflow[/bold blue]\n")

    path = Path(asset_file)
    if not path.exists():
        raise click.ClickException(
            f"Workflow file not found: {path}\nRerun: phlo validate-workflow {path}"
        )

    files = (
        sorted(f for f in path.rglob("*.py") if not f.name.startswith("__"))
        if path.is_dir()
        else [path]
    )
    if not files:
        console.print(f"[yellow]⚠ No Python files found in {asset_file}[/yellow]")
        return

    all_valid = True
    for file in files:
        check = check_workflow_file(file)
        console.print(f"[bold cyan]{file.name}[/bold cyan]")
        if check.providers:
            console.print(f"  [dim]Providers: {', '.join(check.providers)}[/dim]")
        for finding in check.errors:
            console.print(f"    [red]✗ {finding.text()}[/red]")
        for finding in check.warnings:
            console.print(f"    [yellow]⚠ {finding.text()}[/yellow]")
        if not check.findings:
            console.print("    [green]✓ No issues found[/green]")
        all_valid = all_valid and check.valid

    if all_valid:
        console.print(f"\n[bold green]✓ All {len(files)} file(s) are valid![/bold green]")
        sys.exit(0)
    console.print("\n[bold yellow]⚠ Issues found (see above)[/bold yellow]")
    sys.exit(1)
