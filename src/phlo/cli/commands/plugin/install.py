"""Plugin install command.

Resolves a plugin name against the registry to a package spec, adds it to the
project (or the current interpreter outside a uv project) without changing the
installed phlo, and reports the result. Treated as a mutation: the whole command
sits behind require_mutation_authorization.
"""

from __future__ import annotations

import sys

import click

from phlo.cli.authorization_wrappers import require_mutation_authorization
from phlo.cli.commands.plugin.utils import collect_installed_plugins, console
from phlo.cli.output import json_envelope
from phlo.logging import get_logger
from phlo.plugins.project_install import install_packages
from phlo.plugins.registry_client import fetch_registry
from phlo.plugins.registry_client import get_plugin as get_registry_plugin

logger = get_logger(__name__)


def resolve_install_target(plugin_name: str) -> tuple[str, str]:
    """Resolve plugin name to package spec and display name."""
    if "==" in plugin_name:
        name_part, version_part = plugin_name.split("==", 1)
    else:
        name_part, version_part = plugin_name, None

    fetch_registry()
    registry_plugin = get_registry_plugin(name_part)
    if registry_plugin:
        if version_part:
            package_spec = f"{registry_plugin.package}=={version_part}"
        elif registry_plugin.version:
            package_spec = f"{registry_plugin.package}=={registry_plugin.version}"
        else:
            package_spec = registry_plugin.package
        display_name = f"{registry_plugin.name} ({registry_plugin.package})"
        return package_spec, display_name

    return plugin_name, plugin_name


@click.command(name="install")
@click.argument("plugin_name")
@click.option("--json", "output_json", is_flag=True, help="Emit machine-readable JSON.")
@click.option(
    "--allow-unreleased",
    is_flag=True,
    help=(
        "Install first-party packages at the requested version even when it is not the one "
        "released with this phlo (warns; phlo itself may change)."
    ),
)
@require_mutation_authorization("packages.install")
def install_cmd(plugin_name: str, output_json: bool, allow_unreleased: bool):
    """Install a package into this project."""
    try:
        name_part = plugin_name.split("==", 1)[0]
        package_spec, display_name = resolve_install_target(plugin_name)
        logger.info(
            "plugin_install_started",
            plugin_name=plugin_name,
            package_spec=package_spec,
        )
        if not output_json:
            console.print(f"Installing {display_name}...")
        warnings = []
        notice = ""
        if allow_unreleased:
            notice = (
                "--allow-unreleased: installing the requested version, which may not be the one "
                "released with this phlo; the installed phlo may change."
            )
            warnings.append(notice)
            if not output_json:
                console.print(f"[yellow]Warning: {notice}[/yellow]")
        target = install_packages([package_spec], allow_unreleased=allow_unreleased)
        if target == "project-env":
            console.print(
                "Added to the project; run phlo through `uv run phlo` to use it.",
                highlight=False,
            )
        installed = collect_installed_plugins("all")
        maybe_installed = [
            plugin
            for plugin in installed
            if plugin["name"] == name_part or package_spec.startswith(plugin["name"])
        ]
        logger.info(
            "plugin_install_succeeded",
            plugin_name=plugin_name,
            package_spec=package_spec,
        )
        for plugin in maybe_installed:
            missing_capabilities = plugin.get("missing_capabilities") or []
            if missing_capabilities:
                warnings.append(
                    f"The installed package needs something that is missing: {plugin['name']} -> {', '.join(missing_capabilities)}"
                )
        if output_json:
            click.echo(
                json_envelope(
                    data={
                        "plugin_name": plugin_name,
                        "package_spec": package_spec,
                        "display_name": display_name,
                        "installed_plugins": maybe_installed,
                    },
                    warnings=warnings,
                )
            )
            return

        console.print(f"[green]✓ Installed {display_name}[/green]")
        for warning in warnings:
            if warning != notice:  # already printed before the install
                console.print(f"[yellow]{warning}[/yellow]")
    except Exception as e:
        logger.exception("plugin_install_failed", plugin_name=plugin_name)
        console.print(f"[red]The package was not installed: {e}[/red]")
        sys.exit(1)
