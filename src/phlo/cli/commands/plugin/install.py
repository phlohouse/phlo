"""Plugin install command.

Resolves plugin names against the registry to package specs, adds them to the
project (or the current interpreter outside a uv project) without changing the
installed phlo, and reports the result. A name that the registry does not have is
a Python package. Treated as a mutation: everything but ``--check`` sits behind
require_mutation_authorization.
"""

from __future__ import annotations

import click

from phlo.cli import show
from phlo.cli.authorization_wrappers import require_mutation_authorization
from phlo.cli.commands.plugin.utils import collect_installed_plugins
from phlo.cli.output import echo_json, json_envelope, progress_on_stderr, user_error
from phlo.hostjobs import steps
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


def _doing(plugin_names: tuple[str, ...], check_only: bool, **_: object) -> str | None:
    return None if check_only else f"Installing {', '.join(plugin_names)}"


@click.command(name="install")
@click.argument("plugin_names", metavar="PLUGIN_NAME...", nargs=-1, required=True)
@click.option("--json", "output_json", is_flag=True, help="Emit machine-readable JSON.")
@click.option(
    "--allow-unreleased",
    is_flag=True,
    help=(
        "Install first-party packages at the requested version even when it is not the one "
        "released with this phlo (warns; phlo itself may change)."
    ),
)
@click.option(
    "--restart",
    is_flag=True,
    help="Then restart the running services that read the project's packages.",
)
@click.option(
    "--check", "check_only", is_flag=True, help="Say what would change, and change nothing"
)
@require_mutation_authorization("packages.install", when=lambda given: not given["check_only"])
@show.while_working(_doing)
def install_cmd(
    plugin_names: tuple[str, ...],
    output_json: bool,
    allow_unreleased: bool,
    restart: bool,
    check_only: bool,
):
    """Install packages into this project: phlo's own, or any other Python package.

    Examples:
        phlo packages install lineage
        phlo packages install beautifulsoup4 lxml --restart
        phlo packages install beautifulsoup4 --check
    """
    if (restart or check_only) and allow_unreleased:
        raise click.UsageError("--allow-unreleased does not go with --restart or --check.")
    if check_only:
        _check(plugin_names, output_json)
        return
    if restart:
        _install_and_restart(plugin_names, output_json)
        return
    try:
        targets = [resolve_install_target(name) for name in plugin_names]
        specs = [spec for spec, _ in targets]
        logger.info("plugin_install_started", plugin_names=plugin_names, package_specs=specs)
        warnings = []
        if allow_unreleased:
            warnings.append(
                "This version may not be the one released with this phlo, and the installed "
                "phlo may change."
            )
        steps.step("Install its package")
        target = install_packages(specs, allow_unreleased=allow_unreleased)
        names = {name.split("==", 1)[0] for name in plugin_names}
        maybe_installed = [
            plugin
            for plugin in collect_installed_plugins("all")
            if plugin["name"] in names or any(spec.startswith(plugin["name"]) for spec in specs)
        ]
        logger.info("plugin_install_succeeded", plugin_names=plugin_names, package_specs=specs)
        for plugin in maybe_installed:
            missing_capabilities = plugin.get("missing_capabilities") or []
            if missing_capabilities:
                warnings.append(
                    f"The installed package needs something that is missing: {plugin['name']} -> {', '.join(missing_capabilities)}"
                )
        if output_json:
            show.raw(
                json_envelope(
                    data={"packages": specs, "installed_plugins": maybe_installed},
                    warnings=warnings,
                )
            )
            return

        for warning in warnings:
            show.warning(warning)
        show.done(
            _installed(targets),
            _facts(maybe_installed),
            next=[
                *(
                    [("uv run phlo --help", "run phlo from the project, which now has it")]
                    if target == "project-env"
                    else []
                ),
                ("phlo packages list", "see every package"),
            ],
        )
    except click.ClickException:
        raise
    except Exception as e:
        logger.exception("plugin_install_failed", plugin_names=plugin_names)
        raise user_error(
            "the package was not installed", details=[str(e)], reason_code="plugin_install_failed"
        ) from e


def _installed(targets: list[tuple[str, str]]) -> str:
    return f"{show.names(shown for _, shown in targets)} {'is' if len(targets) == 1 else 'are'} installed"


def _facts(plugins: list[dict]) -> dict[str, str | None]:
    """What the package brought, by the name and version of each part."""
    versions = {plugin["version"] for plugin in plugins}
    return {
        "Version": ", ".join(sorted(versions)) or None,
        "Brings": show.names(
            dict.fromkeys(f"{plugin['name']} ({plugin['type']})" for plugin in plugins)
        )
        or None,
    }


def _check(names: tuple[str, ...], output_json: bool) -> None:
    from phlo.cli.commands.services import package_tools
    from phlo.cli.commands.services.change_words import describe

    change = package_tools.check_install([resolve_install_target(name)[0] for name in names])
    if output_json:
        echo_json(change.to_dict())
    else:
        describe(change)


def _install_and_restart(names: tuple[str, ...], output_json: bool) -> None:
    from phlo.cli.commands.services import package_tools

    targets = [resolve_install_target(name) for name in names]
    specs = [spec for spec, _ in targets]
    with progress_on_stderr(output_json):
        change = package_tools.install(specs)
    restarted = [part.name for part in change.restarts]
    if output_json:
        echo_json({"packages": specs, "restarted": restarted})
    else:
        show.done(_installed(targets), {"Restarted": show.names(restarted) or None})
