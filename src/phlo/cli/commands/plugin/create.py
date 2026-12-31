"""Scaffold a package via the `phlo plugin create` command.

Scaffolds a new plugin package of the requested type behind mutation
authorization, printing next steps or a machine-readable JSON envelope.
"""

from __future__ import annotations

import re
from pathlib import Path

import click

from phlo.cli import show
from phlo.cli.authorization_wrappers import require_mutation_authorization
from phlo.cli.commands.plugin.utils import (
    SCAFFOLD_TYPE_MAP,
    create_plugin_package,
)
from phlo.cli.contract import PhloCommand
from phlo.cli.output import json_envelope, user_error
from phlo.logging import get_logger

logger = get_logger(__name__)

# A package, a module and a class are named after the plugin, so it must suit all three.
_NAME = re.compile(r"[A-Za-z][A-Za-z0-9]*(?:[-_][A-Za-z0-9]+)*")


@click.command(name="create", cls=PhloCommand)
@click.argument("plugin_name")
@click.option(
    "--type",
    "plugin_type",
    type=click.Choice(
        [
            "sources",
            "source",
            "quality",
            "service",
            "hook",
            "catalog",
            "assets",
            "resources",
            "orchestrator",
        ]
    ),
    default="sources",
    help="Type of plugin to create",
)
@click.option(
    "--path",
    type=click.Path(),
    help="Folder to create for the plugin package (default: ./phlo-plugin-{name})",
)
@click.option("--json", "output_json", is_flag=True, help="Emit machine-readable JSON.")
@require_mutation_authorization("plugin.create")
def create_cmd(plugin_name: str, plugin_type: str, path: str | None, output_json: bool):
    """Create scaffolding for a new plugin.

    Examples:
        phlo plugin create my-source              # Create source connector plugin
        phlo plugin create my-check --type quality # Create quality check plugin
        phlo plugin create my-assets --type assets --path plugins/my-assets
    """
    try:
        plugin_type = SCAFFOLD_TYPE_MAP.get(plugin_type, plugin_type)

        # Validate plugin name
        if not _NAME.fullmatch(plugin_name):
            logger.warning("plugin_create_validation_failed", reason="invalid_name")
            raise user_error(
                f"Invalid plugin name '{plugin_name}'. Start with a letter from A to Z, then use "
                "letters and digits with single - or _ between them, such as my-source.",
                reason_code="invalid_plugin_name",
            )

        # Determine output path
        if not path:
            path = f"phlo-plugin-{plugin_name}"

        plugin_path = Path(path)
        if plugin_path.exists():
            logger.warning(
                "plugin_create_validation_failed", reason="path_exists", path=str(plugin_path)
            )
            raise user_error(
                f"Path already exists: {path}. Choose another folder with --path.",
                reason_code="path_exists",
            )

        # Create plugin package structure
        create_plugin_package(
            plugin_name=plugin_name,
            plugin_type=plugin_type,
            plugin_path=plugin_path,
        )
        logger.info(
            "plugin_create_succeeded",
            plugin_name=plugin_name,
            plugin_type=plugin_type,
            path=str(plugin_path),
        )

        source = f"{path}/src/phlo_{plugin_name.replace('-', '_')}/"
        next_steps = [
            f"Edit the plugin in {source}",
            f"Install it in your project: uv add --editable {path}",
            f"Run its tests: uv run pytest {path}/tests",
        ]
        if output_json:
            show.raw(
                json_envelope(
                    data={
                        "plugin_name": plugin_name,
                        "plugin_type": plugin_type,
                        "path": str(plugin_path),
                        "next_steps": next_steps,
                    }
                )
            )
            return

        show.done(
            f"{plugin_name} is made",
            {"Kind": plugin_type, "Edit": source},
            next=[
                (f"uv add --editable {path}", "install it in your project"),
                (f"uv run pytest {path}/tests", "run its tests"),
            ],
        )

    except OSError as e:
        logger.exception("plugin_create_failed", plugin_name=plugin_name, plugin_type=plugin_type)
        raise user_error(
            f"Could not write the plugin to {path}: {e}", reason_code="plugin_create_failed"
        ) from e
