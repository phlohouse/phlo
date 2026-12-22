# Send alerts

Get a message in Slack, by email or in another system when something goes wrong. You add one line to `phlo.yaml`. After that you hear when:

- a run fails,
- a quality check fails,
- a run waits for someone to approve it (see [write-audit-publish](../concepts/write-audit-publish.md)),
- `phlo backup create` fails,
- a service turns unhealthy, and again when it recovers.

## Before you start

- A project with its services running: `uv run phlo services start`.
- The address to send to. For Slack, make one at [Slack's page for incoming webhooks](https://api.slack.com/messaging/webhooks): it is a web address that posts to one channel. Email, PagerDuty and other systems work too.

## 1. Store the address

Anyone who has the address can post to it, so keep it with your project's secrets and not in `phlo.yaml`:

```bash
uv run phlo secrets set ALERTS_URL
```

Paste the address when it asks. These forms work:

| URL | Goes to |
| --- | --- |
| `https://hooks.slack.com/services/...` | Slack, as a message with severity colour. |
| `pagerduty://<routing key>` | PagerDuty Events API v2. A recovered service resolves the incident its alert opened. |
| `smtp://user:password@mail.example.com:587?to=ops@example.com` | Email. Separate several receivers with commas, and add `&from=` to set the sender. The connection is encrypted with STARTTLS. Use `smtps://` if your server uses port 465, or add `&starttls=false` if it has no encryption. |
| any other `https://` or `http://` URL | A generic webhook. It receives the event as JSON (`"schema": "phlo.alert.v1"`, with `kind`, `title`, `message`, `severity`, `subject`, `run_id`, `project`, `occurred_at`). |

In an email user name or password, write `@` as `%40`, `:` as `%3A` and `/` as `%2F`.

## 2. Turn alerts on

Add this line to `phlo.yaml`. It uses the address you stored:

```yaml
alerts: ${ALERTS_URL}
```

Apply it:

```bash
uv run phlo services init
uv run phlo services restart
```

You will see a new service called `alerts-docker`. It lets Phlo see which containers are healthy. It can only read their names and states, not their settings or logs, and it cannot change anything.

## 3. Check it works

```bash
uv run phlo alerts test
```

A test message should arrive. The command fails if it was not accepted. To see where alerts go without sending one, use `uv run phlo alerts status`.

## Send to several places, or fewer events

List the addresses under `to`, and the events you want under `events`:

```yaml
alerts:
  to:
    - ${SLACK_WEBHOOK}
    - smtp://${SMTP_USER}:${SMTP_PASSWORD}@mail.example.com:587?to=ops@example.com
  events: [run_failed, check_failed, backup_failed, service_unhealthy]
```

All the events are `run_failed`, `check_failed`, `approval_waiting`, `backup_failed` and `service_unhealthy`. Without `events` you get all of them. A table that is later than its `freshness_hours` is sent as `check_failed`.

## What to expect

- **Failed runs, checks and approvals** arrive within about a minute. Dagster looks for them once a minute. Things that failed before you turned alerts on are not sent.
- **A late table** is reported once, and again only if it catches up and becomes late again. A table that has never been loaded counts as late.
- **An unhealthy service** is reported once, and once more when it is healthy again. If Phlo cannot find out how the services are, it tells you that too.
- **A failed backup** is reported by the backup command itself.
- **The same alert can arrive twice.** If one of your destinations does not answer, Phlo tries again a minute later, at all of them.
- **If Dagster is down, no alerts are sent**, because Dagster sends them. On a server, let something outside it check that it is up: see [Run in production](run-in-production.md#6-hear-about-problems).

## If something goes wrong

| You see | Do this |
| --- | --- |
| An error that `${ALERTS_URL}` is not set | Run `uv run phlo secrets set ALERTS_URL`. |
| An error that no destination recognises the address | Compare it with the table in step 1. The error shows only the start of the address, to keep the password out of your logs. |
| The test works, but a failed run sends nothing | Run `uv run phlo services init` and `uv run phlo services restart`. |

## Send alerts somewhere else

A plugin can add another destination, or another reason to send an alert. In a resource provider, return `AlertDestinationSpec` objects from `get_alert_destinations()`, or `AlertSourceSpec` objects from `get_alert_sources()`. See [Capabilities and plugins](../reference/capabilities-and-plugins.md).

## Related

- [Monitor and debug](monitor-and-debug.md)
- [Back up and restore](back-up-and-restore.md)
- [Configuration](../reference/configuration.md#alertsconfig)
