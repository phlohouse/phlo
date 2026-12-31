"""Plugin update command.

Compares installed plugins against the registry and upgrades them in the
project without changing the installed phlo. Read-only modes (--json,
--dry-run) bypass mutation authorization; the actual update requires the
"packages.update" mutation. Per-plugin
failures are collected, reported, and fail the command with exit 1
after every remaining update has been attempted.
"""

from __future__ import annotations

import sys

import click

from phlo.cli import show
from phlo.cli.authorization_wrappers import require_mutation_authorization
from phlo.cli.commands.plugin.utils import find_available_updates
from phlo.cli.contract import PhloCommand
from phlo.cli.output import json_envelope, user_error
from phlo.logging import get_logger
from phlo.plugins.project_install import install_packages
from phlo.plugins.registry_client import fetch_registry, list_registry_plugins

logger = get_logger(__name__)


@click.command(name="update", cls=PhloCommand)
@click.option(
    "--json",
    "output_json",
    is_flag=True,
    default=False,
    help="Outputs available updates as JSON and does not apply them",
)
@click.option(
    "--dry-run",
    "dry_run",
    is_flag=True,
    default=False,
    help="Show available updates without applying them",
)
@require_mutation_authorization(
    "packages.update",
    when=lambda params: not params.get("output_json") and not params.get("dry_run"),
)
@show.while_working(
    lambda output_json, dry_run: None if output_json or dry_run else "Updating the packages"
)
def update_cmd(output_json: bool, dry_run: bool):
    """Update the installed packages to newer versions."""
    try:
        logger.info("plugin_update_started", output_json=output_json, dry_run=dry_run)
        fetch_registry()
        registry_plugins = list_registry_plugins()
        updates = find_available_updates(registry_plugins)

        if output_json:
            show.raw(json_envelope(data=updates))
            logger.info(
                "plugin_update_succeeded",
                output_json=True,
                dry_run=dry_run,
                update_count=len(updates),
            )
            return

        if not updates:
            show.done("Every package is up to date")
            logger.info(
                "plugin_update_succeeded", output_json=False, dry_run=dry_run, update_count=0
            )
            return

        if dry_run:
            show.table(
                ["Package", "Installed", "Available"],
                [
                    [update["name"], update["installed_version"], update["available_version"]]
                    for update in updates
                ],
            )
            show.what_next([("phlo packages update", "install them")])
            logger.info(
                "plugin_update_succeeded",
                output_json=False,
                dry_run=True,
                update_count=len(updates),
            )
            return

        failures: list[dict[str, str]] = []
        for update in updates:
            show.item(update["package"], "to come", title=update["package"])
        for update in updates:
            show.item(update["package"], "starting", title=update["package"])
            try:
                install_packages([f"{update['package']}=={update['available_version']}"])
            except Exception as exc:
                logger.warning(
                    "plugin_update_package_failed",
                    package=update["package"],
                    target_version=update["available_version"],
                    exc_info=True,
                )
                show.item(
                    update["package"], "failed", title=update["package"], why=str(exc).strip()
                )
                failures.append(
                    {
                        "package": update["package"],
                        "version": update["available_version"],
                    }
                )
                continue
            show.item(update["package"], "ready", title=update["package"], about=_change(update))

        if failures:
            logger.error(
                "plugin_update_failed", failure_count=len(failures), update_count=len(updates)
            )
            show.failed(
                f"{show.count(len(failures), 'package')} of {len(updates)} not updated",
                {"Still old": show.names(item["package"] for item in failures)},
                next=[("phlo packages update", "try them again")],
            )
            sys.exit(1)

        logger.info(
            "plugin_update_succeeded", output_json=False, dry_run=False, update_count=len(updates)
        )
        show.done(
            f"{show.count(len(updates), 'package')} updated",
            [(update["name"], _change(update)) for update in updates],
        )
    except click.ClickException:
        raise
    except Exception as e:
        logger.exception("plugin_update_failed", output_json=output_json, dry_run=dry_run)
        raise user_error(
            "The packages could not be updated.",
            reason_code="plugin_update_failed",
            run="phlo packages update --help",
        ) from e


def _change(update: dict) -> str:
    return f"{update['installed_version']} to {update['available_version']}"
