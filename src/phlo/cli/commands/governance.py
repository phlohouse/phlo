"""Governance CLI commands.

`check` validates governed tables and exits non-zero on failure for CI gating;
`export` prints the browser-safe read model. Both import the project's
pipelines first (or only the modules named with ``--module``), so declarations
register before the surface is built.
Registered into the phlo CLI by src/phlo/cli/main.py; builds on phlo.flow and
phlo.governance.
"""

from __future__ import annotations

import importlib
import importlib.util
import json
from pathlib import Path
from typing import Any

import click

from phlo.application.discovery import discover_capabilities
from phlo.cli import show
from phlo.governance.surface import build_governance_surface


@click.group(name="governance")
def governance_group() -> None:
    """Check and export governance readiness from phlo declarations."""


def _data_products_section() -> dict[str, Any]:
    """Build the canonical data product section from the core authority.

    Reads the durable data product store through the shared projection; when no
    durable store capability is installed the section reports itself
    unavailable instead of failing the declaration checks.
    """
    from phlo.data_product_projection import build_data_product_authority

    try:
        authority = build_data_product_authority()
        projections = [authority.projection(table) for table in sorted(authority.surface.tables)]
    except Exception as exc:
        return {"available": False, "reason": str(exc)}
    return {"available": True, "data_products": projections}


@governance_group.command(name="check")
@click.option("--json", "output_json", is_flag=True, help="Emit machine-readable JSON.")
@click.option(
    "--module",
    "modules",
    multiple=True,
    help="Read only this Python module or .py file instead of the project's pipelines.",
)
def check_cmd(output_json: bool, modules: tuple[str, ...]) -> None:
    """Validate governed tables for publish and production readiness.

    Exits with status 1 when any check fails, so it can be used as a CI gate.
    """
    _load_modules(modules)
    surface = build_governance_surface()
    payload = surface.to_check_result()
    payload["tables_checked"] = len(surface.tables)
    payload["data_products"] = _data_products_section()
    if output_json:
        show.raw(json.dumps(payload, indent=2, sort_keys=True))
    else:
        _echo_check_result(payload)
    if not payload["ok"]:
        raise click.exceptions.Exit(1)


@governance_group.command(name="export")
@click.option("--json", "output_json", is_flag=True, help="Emit machine-readable JSON.")
@click.option(
    "--module",
    "modules",
    multiple=True,
    help="Read only this Python module or .py file instead of the project's pipelines.",
)
def export_cmd(output_json: bool, modules: tuple[str, ...]) -> None:
    """Export the browser-safe governance read model."""
    _load_modules(modules)
    surface = build_governance_surface()
    payload = surface.to_read_model()
    payload["data_products"] = _data_products_section()
    if output_json:
        show.raw(json.dumps(payload, indent=2, sort_keys=True))
        return
    show.table(
        ["Table", "Owner", "Published"],
        [[table["table"], table["owner"], table["published"]] for table in payload["tables"]],
        empty="No pipeline declares anything about its tables yet.",
    )


def _echo_check_result(payload: dict[str, Any]) -> None:
    if payload["ok"]:
        count = payload["tables_checked"]
        if count:
            show.done(f"{show.count(count, 'table')} checked, nothing is missing")
        else:
            show.line(
                "Nothing to check: no pipeline declares @phlo.contract, @phlo.publish, "
                "@phlo.access or @phlo.observe."
            )
        return
    warnings = payload.get("warnings", [])
    found = (
        [item for item in warnings if isinstance(item, dict)] if isinstance(warnings, list) else []
    )
    show.failed("The governance check failed", [(item["table"], item["message"]) for item in found])


def _load_modules(modules: tuple[str, ...]) -> None:
    if not modules:
        from phlo.orchestrators.pipelines import import_project_pipelines

        import_project_pipelines()
        # Which asset writes a table, and who owns it, comes from the installed packages.
        discover_capabilities()
        return
    from phlo.flow import clear_flow_declarations

    clear_flow_declarations()
    for module in modules:
        path = Path(module)
        if path.exists() or module.endswith(".py"):
            _load_module_from_path(path)
        else:
            try:
                importlib.import_module(module)
            except Exception as exc:
                raise click.ClickException(
                    f"Could not load governance module: {module}: {exc}"
                ) from exc


def _load_module_from_path(path: Path) -> None:
    if not path.exists():
        raise click.ClickException(f"Governance module file not found: {path}")
    resolved = path.resolve()
    module_name = f"_phlo_governance_{abs(hash(str(resolved)))}"
    spec = importlib.util.spec_from_file_location(module_name, resolved)
    if spec is None or spec.loader is None:
        raise click.ClickException(f"Could not load governance module: {path}")
    module = importlib.util.module_from_spec(spec)
    try:
        spec.loader.exec_module(module)
    except Exception as exc:
        raise click.ClickException(f"Could not load governance module: {path}: {exc}") from exc


__all__ = ["governance_group"]
