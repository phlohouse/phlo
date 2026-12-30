"""CLI commands for alert management.

This module provides the Click command implementations for managing
alerts through the phlo CLI. It includes commands for testing alert
configuration, listing destinations, and checking system status.

Commands:
    on: Say where alerts go, and turn them on.
    off: Turn them off again.
    test: Send a test alert to verify configuration.
    list: Display configured alert destinations.
    status: Show overall alert system status and statistics.

Examples:
    Testing alert configuration:
        $ phlo alerts test
        $ phlo alerts test --severity critical
        $ phlo alerts test --destination slack

    Listing destinations:
        $ phlo alerts list

    Checking status:
        $ phlo alerts status

"""

from __future__ import annotations

import json
from typing import cast

import click
from rich.console import Console
from rich.table import Table

from phlo_alerting import AlertSeverity
from phlo_alerting.cli_switch import alerts_off, alerts_on, alerts_places
from phlo_alerting.manager import get_alert_manager

console = Console()

_SETUP_HINT = (
    "Turn alerts on with `phlo alerts on`. It asks where they should go (a Slack webhook, "
    "https:// webhook, smtp:// or pagerduty:// URL) and sends a test first."
)


def _project_destinations():
    """The phlo.yaml ``alerts:`` destinations, or None when alerting is off there.

    Raises click.ClickException for a setting that cannot be used.
    """
    from phlo.alerts import AlertsConfigError, alerts_enabled, resolve_destinations

    try:
        if not alerts_enabled():
            return None
        return resolve_destinations()
    except (AlertsConfigError, ValueError) as exc:
        raise click.ClickException(str(exc)) from exc


@click.group(name="alerts")
def alerts_group():
    """Alert management and configuration.

    Command group for managing phlo alert destinations and testing
    configuration. Supports Slack, PagerDuty, and Email destinations.

    Examples:
        $ phlo alerts --help
        $ phlo alerts test
        $ phlo alerts list

    """


alerts_group.add_command(alerts_on)
alerts_group.add_command(alerts_off)
alerts_group.add_command(alerts_places)


@alerts_group.command(name="test")
@click.option(
    "--severity",
    type=click.Choice(["info", "warning", "error", "critical"]),
    default="warning",
    help="Alert severity level for test",
)
@click.option(
    "--destination",
    type=str,
    default=None,
    help="Specific destination to test (default: all)",
)
@click.option("--json", "output_json", is_flag=True, help="Return a structured result.")
def test_alerts(severity: str, destination: str | None, output_json: bool) -> None:
    """Send a test alert to configured destinations.

        Sends a test alert through the alerting system to verify that
    destinations are properly configured and receiving notifications.
    Useful for validating alert setup after configuration changes.

    Examples:
            $ phlo alerts test
            ✓ Test alert sent successfully!

            $ phlo alerts test --severity critical
            ✓ Test alert sent successfully!

            $ phlo alerts test --destination slack
            ✓ Test alert sent successfully!

            $ phlo alerts test (no destinations configured)
            ✗ No alert destinations configured...

    """
    from phlo_alerting import Alert

    project_destinations = _project_destinations()
    if project_destinations is not None:
        from phlo.alerts import AlertDeliveryError, AlertEvent, AlertsConfigError, notify
        from phlo.capabilities.alerts import AlertSeverityName

        try:
            notify(
                [
                    AlertEvent(
                        kind="test",
                        key="test",
                        title="phlo test alert",
                        message="This is a test alert from `phlo alerts test`. Alerts are working.",
                        severity=cast(AlertSeverityName, severity),
                    )
                ],
                destination=destination,
            )
        except (AlertDeliveryError, AlertsConfigError) as exc:
            raise click.ClickException(str(exc)) from exc
        sent = [
            {"label": target.label, "destination": target.destination_name}
            for target in project_destinations
            if destination is None or target.destination_name == destination
        ]
        if output_json:
            click.echo(json.dumps({"sent": True, "severity": severity, "destinations": sent}))
            return
        for item in sent:
            console.print(
                f"[green]✓[/green] Test alert sent to {item['label']} ({item['destination']})"
            )
        return

    manager = get_alert_manager()

    if not manager.destinations:
        raise click.ClickException("No alert destinations configured. " + _SETUP_HINT)

    # Create test alert
    alert = Alert(
        title="phlo test alert",
        message="This is a test alert from the phlo CLI. If you see this, alerts are working!",
        severity=AlertSeverity(severity),
        asset_name="phlo_test",
        run_id="test_run_123",
        error_message=None,
    )

    # Send to specific or all destinations
    destinations = [destination] if destination else None

    if manager.send(alert, destinations=destinations):
        if output_json:
            click.echo(
                json.dumps(
                    {
                        "sent": True,
                        "severity": severity,
                        "destinations": destinations or list(manager.destinations),
                    }
                )
            )
            return
        console.print(
            "[green]✓[/green] Test alert sent successfully! "
            "Check your configured alert destinations."
        )
    else:
        raise click.ClickException("Failed to send test alert.")


@alerts_group.command(name="list")
@click.option("--json", "output_json", is_flag=True, help="Return a structured result.")
def list_destinations(output_json: bool) -> None:
    """List configured alert destinations.

        Displays all currently configured alert destinations with their
    types and status. Shows configuration guidance if no destinations
        are configured.

    Examples:
            With destinations configured:
                $ phlo alerts list
                ┌───────────┬────────────────────┬────────┐
                │ Name      │ Type               │ Status │
                ├───────────┼────────────────────┼────────┤
                │ slack     │ SlackAlertDestination  │ ✓ Ready │
                └───────────┴────────────────────┴────────┘

            Without destinations:
                $ phlo alerts list
                ⚠ No alert destinations configured.
                (shows environment variable setup instructions)

    """
    project_destinations = _project_destinations() or []
    manager = get_alert_manager()

    if output_json:
        click.echo(
            json.dumps(
                {
                    "destinations": [
                        {"name": t.label, "type": t.destination_name, "source": "phlo.yaml"}
                        for t in project_destinations
                    ]
                    + [
                        {"name": name, "type": dest.__class__.__name__, "source": "environment"}
                        for name, dest in manager.destinations.items()
                    ]
                }
            )
        )
        return

    if not manager.destinations and not project_destinations:
        console.print("[yellow]⚠[/yellow]  No alert destinations configured.\n" + _SETUP_HINT)
        return

    table = Table(title="Configured Alert Destinations")
    table.add_column("Name", style="cyan")
    table.add_column("Type", style="magenta")
    table.add_column("Status", style="green")

    for target in project_destinations:
        table.add_row(target.label, f"{target.destination_name} (phlo.yaml)", "✓ Ready")
    for name, destination in manager.destinations.items():
        dest_type = destination.__class__.__name__
        status = "✓ Ready"

        table.add_row(name, dest_type, status)

    console.print(table)


@alerts_group.command(name="status")
@click.option("--json", "output_json", is_flag=True, help="Return a structured result.")
def check_status(output_json: bool) -> None:
    """Check alert system status.

        Displays overall alert system health including configured destinations,
    recent alert statistics, and next steps for configuration.

    Examples:
            $ phlo alerts status
            Alert System Status

            Configured Destinations: 2
              • slack
              • email

            Successful Route Deliveries: 5
            Delivery Receipts: process lifetime, reset on restart

            Next Steps
            1. Configure at least one alert destination...

    """
    project_destinations = _project_destinations() or []
    manager = get_alert_manager()

    if output_json:
        names = [f"{t.label} ({t.destination_name}, phlo.yaml)" for t in project_destinations]
        names += list(manager.destinations)
        click.echo(
            json.dumps(
                {
                    "configured_destinations": names,
                    "successful_route_deliveries": manager.delivery_count,
                    "receipts": "process lifetime, reset on restart",
                }
            )
        )
        return

    console.print("[bold]Alert System Status[/bold]\n")

    # Check destinations
    total = len(manager.destinations) + len(project_destinations)
    console.print(f"Configured Destinations: {total}")
    for target in project_destinations:
        console.print(f"  • {target.label} ({target.destination_name}, phlo.yaml)")
    for name in manager.destinations:
        console.print(f"  • {name}")

    if not total:
        console.print("  [yellow]None configured[/yellow]")

    # Show statistics
    console.print(f"\nSuccessful Route Deliveries: {manager.delivery_count}")
    console.print("Delivery Receipts: process lifetime, reset on restart")

    # Show configuration guidance
    if not total:
        console.print("\n[bold]Next Steps[/bold]")
        console.print(_SETUP_HINT)
        console.print("Then run [cyan]phlo alerts test[/cyan] to verify the configuration.")


if __name__ == "__main__":
    alerts_group()
