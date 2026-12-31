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
from phlo.cli import show
from phlo.cli.output import user_error

from phlo_alerting import AlertSeverity
from phlo_alerting.cli_switch import alerts_off, alerts_on, alerts_places
from phlo_alerting.manager import get_alert_manager

_SETUP = [
    ("phlo alerts on", "say where they go: a Slack webhook, https://, smtp:// or pagerduty://"),
    ("phlo alerts on --observatory", "show them in Observatory"),
]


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
            show.raw(json.dumps({"sent": True, "severity": severity, "destinations": sent}))
            return
        show.done("Sent a test alert", [("To", show.names(str(item["label"]) for item in sent))])
        return

    manager = get_alert_manager()

    if not manager.destinations:
        raise user_error("alerts go nowhere yet", run="phlo alerts on")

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
            show.raw(
                json.dumps(
                    {
                        "sent": True,
                        "severity": severity,
                        "destinations": destinations or list(manager.destinations),
                    }
                )
            )
            return
        show.done("Sent a test alert", [("To", destination or show.names(manager.destinations))])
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
        show.raw(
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
        show.line("Alerts go nowhere yet.")
        show.what_next(_SETUP)
        return
    show.table(
        ("Place", "Kind", "Set in"),
        [
            *(
                (target.label, target.destination_name, "phlo.yaml")
                for target in project_destinations
            ),
            *(
                (name, type(destination).__name__, "the environment")
                for name, destination in manager.destinations.items()
            ),
        ],
    )
    show.what_next([("phlo alerts test", "send one to each of them")])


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
        show.raw(
            json.dumps(
                {
                    "configured_destinations": names,
                    "successful_route_deliveries": manager.delivery_count,
                    "receipts": "process lifetime, reset on restart",
                }
            )
        )
        return

    places = [
        *(
            f"{target.label} ({target.destination_name}, phlo.yaml)"
            for target in project_destinations
        ),
        *manager.destinations,
    ]
    if not places:
        show.answer("✗", "Alerts are off", next=_SETUP)
        return
    show.answer(
        "✓",
        "Alerts are on",
        [
            ("Places", "\n".join(places)),
            ("Delivered", f"{manager.delivery_count} since this process started"),
        ],
        next=[("phlo alerts test", "send a test")],
    )


if __name__ == "__main__":
    alerts_group()
