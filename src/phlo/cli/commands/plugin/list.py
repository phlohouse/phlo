"""Run the ``phlo packages list`` command.

Collects installed plugins and optionally registry entries, rendering them as
a table or as JSON; discovery failures exit nonzero.
"""

from __future__ import annotations

import click

from phlo.cli import show
from phlo.cli.commands.plugin.utils import (
    PLUGIN_TYPE_CHOICES,
    collect_installed_plugins,
    collect_registry_plugins,
    normalize_plugin_type,
    render_plugin_table,
)
from phlo.cli.contract import PhloCommand
from phlo.cli.output import json_envelope, user_error
from phlo.logging import get_logger

logger = get_logger(__name__)


@click.command(name="list", cls=PhloCommand)
@click.option(
    "--type",
    "plugin_type",
    type=click.Choice([*PLUGIN_TYPE_CHOICES, "all"]),
    default="all",
    help="Show only what does this job",
)
@click.option(
    "--all",
    "include_registry",
    is_flag=True,
    default=False,
    help="Also list what could be installed",
)
@click.option(
    "--json",
    "output_json",
    is_flag=True,
    default=False,
    help="Output as JSON",
)
def list_cmd(plugin_type: str, include_registry: bool, output_json: bool):
    """List the installed packages, and what each one does.

    Examples:
        phlo packages list                    # List all of them
        phlo packages list --type sources     # List source connectors only
        phlo packages list --json             # Output as JSON
        phlo packages list --all              # Also what could be installed
    """
    try:
        plugin_type = normalize_plugin_type(plugin_type)
        logger.info(
            "plugin_list_started",
            plugin_type=plugin_type,
            include_registry=include_registry,
            output_json=output_json,
        )
        installed = collect_installed_plugins(plugin_type)
        available = collect_registry_plugins(plugin_type) if include_registry else []

        if output_json:
            output = {"installed": installed}
            if include_registry:
                output["available"] = available
            show.raw(json_envelope(data=output))
            logger.info(
                "plugin_list_succeeded",
                installed_count=len(installed),
                available_count=len(available),
                output_json=True,
            )
            return

        render_plugin_table("Installed", installed)
        if include_registry:
            show.line()
            render_plugin_table("Available", available)
        logger.info(
            "plugin_list_succeeded",
            installed_count=len(installed),
            available_count=len(available),
            output_json=False,
        )

    except click.ClickException:
        raise
    except Exception as e:
        logger.exception(
            "plugin_list_failed",
            plugin_type=plugin_type,
            include_registry=include_registry,
            output_json=output_json,
        )
        raise user_error(
            "The packages could not be listed.",
            reason_code="plugin_list_failed",
            run="phlo packages list --help",
        ) from e
