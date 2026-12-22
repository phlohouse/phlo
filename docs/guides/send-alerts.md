# Send alerts

Phlo sends no alerts until you ask. One line in `phlo.yaml` turns alerting on, and from then on the stack tells you when:

- a run fails,
- a quality check fails,
- a run is held waiting for someone to approve it (`approve=`),
- `phlo backup create` fails,
- a service turns unhealthy, and again when it recovers.

## Before you start

- A project with the stack running (`phlo services start`).
- `phlo-alerting`, which `phlo[defaults]` and `phlo[ducklake]` include.
- Somewhere to send alerts: a Slack incoming webhook, any HTTPS webhook, an SMTP server or a PagerDuty routing key.

## 1. Keep the destination in a secret

Destination URLs usually carry a credential, so keep the URL in the project's secrets rather than in `phlo.yaml`:

```bash
uv run phlo secrets set ALERTS_URL
```

Paste the URL at the prompt. Any form below works:

| URL | Goes to |
| --- | --- |
| `https://hooks.slack.com/services/...` | Slack, as a message with severity colour. |
| `pagerduty://<routing key>` | PagerDuty Events API v2. A recovered service resolves the incident its alert opened. |
| `smtp://user:password@mail.example.com:587?to=ops@example.com` | Email over STARTTLS. Use `smtps://` for implicit TLS (usually port 465). Separate several recipients with commas; add `&from=` to set the sender. A relay without TLS needs `&starttls=false`, which is your choice to make. |
| any other `https://` or `http://` URL | A generic webhook. It receives the event as JSON (`"schema": "phlo.alert.v1"`, with `kind`, `title`, `message`, `severity`, `subject`, `run_id`, `project`, `occurred_at`). |

Percent-encode `@`, `:` and `/` inside an SMTP user or password (`%40`, `%3A`, `%2F`).

## 2. Turn alerts on

Add the key to `phlo.yaml`:

```yaml
alerts: ${ALERTS_URL}
```

Then regenerate and restart the services so the stack picks it up:

```bash
uv run phlo services init
uv run phlo services restart
```

`phlo services init` adds `alerts-docker`, a small read-only proxy that lets the alert watcher see container health. It sits on an internal network that only Dagster and the Phlo API join, and passes only the container list (names, labels and states), never a container's environment, logs or any change. Without the `alerts` key it is not part of the stack.

## 3. Check it works

```bash
uv run phlo alerts test
```

This sends a test alert to every destination and fails if any of them did not accept it. `phlo alerts status` lists the destinations without sending anything.

## Send to several places, or fewer events

`alerts` also takes a list, or a `to` and `events` mapping:

```yaml
alerts:
  to:
    - ${SLACK_WEBHOOK}
    - smtp://${SMTP_USER}:${SMTP_PASSWORD}@mail.example.com:587?to=ops@example.com
  events: [run_failed, check_failed, backup_failed, service_unhealthy]
```

The events are `run_failed`, `check_failed`, `approval_waiting`, `backup_failed` and `service_unhealthy`. Leave `events` out to get all of them.

## How it works

- **Runs, checks and approvals.** Dagster's daemon runs a `phlo_alerts` sensor every minute while `alerts` is set. It reads failed runs and failed asset checks from Dagster's event log, runs waiting for approval from the WAP evidence, and every installed alert source. It does not replay history: turning alerts on starts from now.
- **Services.** The `service_health` alert source in `phlo-alerting` reads container health through `alerts-docker`. Docker's own health checks decide what is healthy; a service that restarts, dies or exits with a non-zero code also counts. If the proxy cannot be reached, you get one "Service health cannot be checked" alert instead of silence.
- **Backups.** `phlo backup create` sends `backup_failed` itself when the backup or its upload fails. A problem sending the alert is printed and never hides the backup error.
- **Delivery.** Every destination is tried. If one fails, the sensor tick fails and is retried a minute later, so an alert can arrive twice but is not lost.

## Things to know

- A `${NAME}` that is not set, or a URL no installed destination recognises, is an error: phlo never drops alerts silently. The error shows only the scheme and host, never the full URL.
- The watcher runs in the Dagster daemon. If Dagster itself is down there is nobody to send the alert; watch the deployment from outside as well (see [Run in production](run-in-production.md#6-monitor-the-deployment)).
- The older `PHLO_ALERT_*` environment variables still configure `phlo-alerting`'s alert sink for integrations that use it. New projects only need the `alerts` key.

## Add a destination or an alert source

Destinations and sources are capabilities, so a plugin can add more without changing phlo. A resource provider returns `AlertDestinationSpec`s from `get_alert_destinations()` (an object with `match(url)`, `check(url)` and `send(url, event)`) or `AlertSourceSpec`s from `get_alert_sources()` (an object with `collect(state)`). See [Capabilities and plugins](../reference/capabilities-and-plugins.md).

## Related

- [Monitor and debug](monitor-and-debug.md)
- [Back up and restore](back-up-and-restore.md)
- [Configuration](../reference/configuration.md#alertsconfig)
