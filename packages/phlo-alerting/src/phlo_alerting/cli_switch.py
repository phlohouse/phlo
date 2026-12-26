"""``phlo alerts on`` and ``phlo alerts off``: the whole of turning alerting on, or back off.

``on`` sends a test first, so an address that does not work changes nothing. It
then keeps the address with the project's secrets, writes ``alerts:`` to phlo.yaml
and has the orchestrator load the project again. Whatever fails after the test is
put back as it was.
"""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Any

import click
from phlo.alerts import (
    ALERTS_REFERENCE,
    ALERTS_SECRET,
    AlertDeliveryError,
    AlertsConfigError,
    alerts_by_hand,
    send_test,
)
from phlo.cli.authorization_wrappers import require_mutation_authorization
from phlo.cli.commands.services.apply import apply_setting
from phlo.cli.contract import PhloCommand
from phlo.cli.output import json_option, prompt_value, report, user_error
from phlo.cli.settings_files import write_settings
from phlo.config.project import clear_config_cache, load_project_model
from phlo.config.project_file import read_project_files
from phlo.config.project_secrets import read_project_secrets, update_project_secrets
from phlo.logging import get_logger

logger = get_logger(__name__)


def _with(config: dict[str, Any], setting: str | None) -> dict[str, Any]:
    if setting is None:
        config.pop("alerts", None)
    else:
        config["alerts"] = setting
    return config


def _project() -> Path:
    root = Path.cwd()
    if not (root / "phlo.yaml").is_file():
        raise user_error("there is no phlo project here", missing="phlo.yaml", run="phlo init")
    return root


def _change(root: Path, setting: str | None, url: str | None) -> list[str]:
    """Write the setting and its secret and apply them, or put everything back."""
    phlo_dir = root / ".phlo"
    before = read_project_files(root)
    after = before.holding(_with(before.document, setting))
    secret = read_project_secrets(phlo_dir).get(ALERTS_SECRET)
    # First, because it refuses when someone edited the settings, and then nothing has changed.
    write_settings(root, before.changes_to(after))
    try:
        clear_config_cache()
        update_project_secrets(phlo_dir, {ALERTS_SECRET: url})
        return apply_setting(root, after.document, setting="alerts")
    except BaseException:
        click.echo("That did not work. Putting everything back as it was...", err=True)
        update_project_secrets(phlo_dir, {ALERTS_SECRET: secret})
        write_settings(root, after.changes_to(before))
        clear_config_cache()
        try:
            apply_setting(root, before.document, setting="alerts")
        except click.ClickException:
            logger.exception("alerts_switch_undo_failed")
            click.echo(
                "The services could not be put back. Run `phlo services start` to try again.",
                err=True,
            )
        raise


@click.command("on", cls=PhloCommand)
@click.option("--stdin", "from_stdin", is_flag=True, help="Read the address from standard input.")
@json_option
@require_mutation_authorization("alerts.configure")
def alerts_on(from_stdin: bool, output_json: bool) -> None:
    """Turn alerts on: where should they go?

    Sends a test there first, and changes nothing when it does not arrive. The
    address is kept with the project's secrets, and the services that watch over
    runs restart.

    Examples:
        phlo alerts on
        phlo alerts on --stdin < address.txt
    """
    root = _project()
    current = load_project_model(root).alerts
    if current is not None and alerts_by_hand(current):
        raise user_error(
            "phlo.yaml already says where alerts go, in a way of its own",
            details=["Change `alerts:` there, or run `phlo alerts off` first."],
        )
    url = (
        sys.stdin.read().strip()
        if from_stdin
        else prompt_value(
            "Address (a Slack webhook, smtp://, pagerduty:// or https:// URL)",
            how="--stdin",
            action="turn alerts on",
            hide_input=True,
        )
    )
    if not url:
        raise user_error("there is no address, so nothing changed")
    click.echo("Sending a test...", err=True)
    try:
        sent = send_test(url, root)
    except (AlertDeliveryError, AlertsConfigError) as exc:
        raise user_error(f"the test did not arrive, so nothing changed: {exc}") from exc
    click.echo("The test was accepted. Turning alerts on...", err=True)
    restarted = _change(root, ALERTS_REFERENCE, url)
    report(
        f"Alerts go to {sent.label}.",
        output_json=output_json,
        destination=sent.destination_name,
        label=sent.label,
        restarted=restarted,
    )


@click.command("off", cls=PhloCommand)
@json_option
@require_mutation_authorization("alerts.configure")
def alerts_off(output_json: bool) -> None:
    """Turn alerts off again and forget the address.

    Examples:
        phlo alerts off
    """
    root = _project()
    if load_project_model(root).alerts is None:
        report("Alerts are off already.", output_json=output_json, restarted=[])
        return
    restarted = _change(root, None, None)
    report("Alerts are off.", output_json=output_json, restarted=restarted)
