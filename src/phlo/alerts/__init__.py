"""Opt-in alerting from one ``alerts:`` key in ``phlo.yaml``.

Absent, phlo sends nothing. Present, it names where alerts go::

    alerts: ${ALERTS_URL}          # a project secret holding, say, a Slack webhook

or, with several destinations and only some events::

    alerts:
      to: [${SLACK_WEBHOOK}, "smtp://${SMTP_USER}:${SMTP_PASSWORD}@mail.example.com:587?to=ops@example.com"]
      events: [run_failed, backup_failed]

``observatory`` stands for the list behind the bell in Observatory, which needs no
address (:mod:`phlo.alerts.inbox`).

Each URL goes to the installed alert destination that recognises it most
specifically (see :class:`phlo.capabilities.alerts.AlertDestination`). A URL
no destination recognises, or a ``${NAME}`` that is not set, is a
configuration error: phlo never drops an alert silently.

What raises an alert:

* failed runs and failed quality checks, reported by the orchestrator plugin;
* loads far larger or smaller than a table usually gets (:mod:`phlo.load_sizes`);
* problems with a table that somebody reports in Observatory, through the API or over MCP;
* runs held for approval (``approve=``), read here from the WAP evidence;
* failed ``phlo backup create``, reported by the CLI;
* unhealthy services, and anything else, from installed alert sources.
"""

from phlo.alerts.core import (
    ALERT_KINDS,
    ALERTS_REFERENCE,
    ALERTS_SECRET,
    OBSERVATORY,
    AlertDeliveryError,
    AlertEvent,
    AlertsConfigError,
    ResolvedDestination,
    alerts_by_hand,
    alerts_enabled,
    alerts_setting,
    approval_events,
    collect_source_events,
    notify,
    places_to_pick,
    redact,
    resolve_destinations,
    send_test,
)
from phlo.alerts.outbox import deliver, deliver_waiting

__all__ = [
    "ALERTS_REFERENCE",
    "ALERTS_SECRET",
    "ALERT_KINDS",
    "OBSERVATORY",
    "AlertDeliveryError",
    "AlertEvent",
    "AlertsConfigError",
    "ResolvedDestination",
    "alerts_by_hand",
    "alerts_enabled",
    "alerts_setting",
    "approval_events",
    "collect_source_events",
    "deliver",
    "deliver_waiting",
    "notify",
    "places_to_pick",
    "redact",
    "resolve_destinations",
    "send_test",
]
