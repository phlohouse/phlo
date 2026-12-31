"""
Validate Command

Validates Pandera schemas and phlo configurations.
"""

import importlib.util
import sys
from pathlib import Path
from typing import Any

import click
from phlo.cli import show
from phlo.cli.output import echo_json, json_option, user_error
from phlo.logging import get_logger

logger = get_logger(__name__)


@click.command("validate")
@click.argument("schema_file", type=click.Path(dir_okay=False))
@click.option(
    "--check-constraints/--no-check-constraints",
    default=True,
    show_default=True,
    help="Suggest constraints for number columns without any.",
)
@click.option(
    "--check-descriptions/--no-check-descriptions",
    default=True,
    show_default=True,
    help="Suggest descriptions for columns without one.",
)
@json_option
def validate_schema(
    output_json: bool,
    schema_file: str,
    check_constraints: bool,
    check_descriptions: bool,
):
    """Check a Pandera schema file.

    Exits 0 when every DataFrameModel in the file builds a schema, and 1 when
    one does not. Missing descriptions and constraints are suggestions: they
    are listed, and do not make a schema invalid.

    Example:
        ```bash
        # Validate a schema
        phlo schema validate domains/weather/schemas.py

        # Validate without checking descriptions
        phlo schema validate domains/weather/schemas.py --no-check-descriptions
        ```

    """
    schema_path = Path(schema_file)
    if not schema_path.exists():
        raise user_error(
            f"Schema file not found: {schema_path}",
            run="phlo pipeline create",
            reason_code="schema_file_missing",
        )

    # Load the module
    schema_module = _load_module_from_file(schema_path)
    if schema_module is None:
        raise user_error(
            f"Failed to load schema file {schema_path}",
            run="phlo schema validate --help",
            reason_code="schema_file_unloadable",
        )

    # Find Pandera DataFrameModel classes
    schema_classes = _find_pandera_schemas(schema_module)

    if not schema_classes:
        raise user_error(
            f"No Pandera DataFrameModel classes found in {schema_path}",
            run="phlo schema validate --help",
            reason_code="no_schemas_found",
        )

    # Validate each schema
    all_valid = True
    results: list[dict[str, Any]] = []
    for schema_class in schema_classes:
        is_valid = _validate_single_schema(
            schema_class,
            check_constraints=check_constraints,
            check_descriptions=check_descriptions,
            quiet=output_json,
            results=results,
        )
        all_valid = all_valid and is_valid

    if output_json:
        echo_json({"file": str(schema_path), "valid": all_valid, "schemas": results})
        if not all_valid:
            bad = [r["schema"] for r in results if r.get("error") or r.get("issues")]
            show.raw(f"Schema issues found in: {', '.join(bad) or schema_path}", err=True)
            sys.exit(1)
        return

    show.line()
    if not all_valid:
        bad = sum(bool(result.get("error") or result.get("issues")) for result in results)
        show.failed(f"{show.count(bad, 'schema')} in {schema_path} to correct")
        sys.exit(1)
    suggestions = sum(len(result["warnings"]) for result in results)
    show.done(
        f"The {'schema is' if len(results) == 1 else f'{len(results)} schemas are'} valid",
        note=f"{show.count(suggestions, 'suggestion')} above" if suggestions else None,
    )


def _load_module_from_file(file_path: Path) -> Any:
    """Load a Python module from a file path; returns None if loading fails."""
    import_root = _project_import_root(file_path)
    import_root_str = str(import_root)
    # The project root goes on sys.path only while the module executes so
    # pipeline-local imports resolve; it is removed afterwards to avoid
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
        return None
    finally:
        if inserted_import_root:
            sys.path.remove(import_root_str)


def _project_import_root(file_path: Path) -> Path:
    """Return the project root needed for pipeline-local imports."""
    path = file_path.resolve()
    parts = path.parts
    if "domains" not in parts:
        return Path.cwd().resolve()

    domains_index = parts.index("domains")
    if domains_index == 0:
        return Path.cwd().resolve()
    return Path(*parts[:domains_index])


def _find_pandera_schemas(module: Any) -> list[Any]:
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


def _field_warnings(
    schema: Any, check_constraints: bool, check_descriptions: bool
) -> list[tuple[str, str]]:
    """Warn about fields without a description, and numeric fields without constraints."""
    warnings: list[tuple[str, str]] = []
    for field_name, field in schema.columns.items():
        if check_descriptions and not (field.description and field.description.strip()):
            warnings.append((field_name, "Missing description"))
        # Only numeric types benefit from constraints enough to warn about them.
        if (
            check_constraints
            and not field.checks
            and hasattr(field, "dtype")
            and str(field.dtype) in ["int64", "float64"]
        ):
            warnings.append((field_name, "No constraints defined (consider adding ge/le/gt/lt)"))
    return warnings


def _validate_single_schema(
    schema_class: Any,
    check_constraints: bool,
    check_descriptions: bool,
    quiet: bool = False,
    results: list[dict[str, Any]] | None = None,
) -> bool:
    """Validate one Pandera schema class; returns True when no issues are found.

    ``quiet`` suppresses the console report; ``results`` collects one structured
    entry per schema for ``--json``.
    """

    issues: list[tuple[str, str]] = []
    warnings: list[tuple[str, str]] = []

    try:
        # Convert to schema object
        schema = schema_class.to_schema()

        warnings.extend(_field_warnings(schema, check_constraints, check_descriptions))

        if results is not None:
            results.append(
                {
                    "schema": schema_class.__name__,
                    "fields": len(schema.columns),
                    "issues": [{"field": f, "message": m} for f, m in issues],
                    "warnings": [{"field": f, "message": m} for f, m in warnings],
                }
            )
        if quiet:
            return len(issues) == 0

        config = getattr(schema_class, "Config", None)
        about = [show.count(len(schema.columns), "column")]
        about += [
            f"{name} {getattr(config, name)}"
            for name in ("strict", "coerce")
            if hasattr(config, name)
        ]
        show.line(schema_class.__name__, symbol="✗" if issues else "✓", aside=", ".join(about))
        for field, issue in issues:
            show.line(f"      {field}: {issue}")
        for field, warning in warnings:
            show.line(f"      {field}: {warning}", aside="suggestion")
        return len(issues) == 0

    except Exception as e:
        logger.exception(
            "validate_single_schema_failed",
            schema_name=getattr(schema_class, "__name__", type(schema_class).__name__),
            error=str(e),
        )
        if results is not None:
            results.append(
                {
                    "schema": getattr(schema_class, "__name__", type(schema_class).__name__),
                    "error": str(e),
                }
            )
        if not quiet:
            show.line(schema_class.__name__, symbol="✗")
            show.line(f"      {e}")
        return False
