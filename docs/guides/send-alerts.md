# Send alerts

Get a message in Slack, by email or in another system when something goes wrong. You run one command. After that you hear when:

- a run fails,
- a quality check fails,
- a table is late: two hours after its [schedule](../reference/configuration.md#schedules), or past its `freshness_hours`,
- a file you expect does not come,
- a run waits for someone to approve it (see [write-audit-publish](../concepts/write-audit-publish.md)),
- `phlo backup create` fails,
- a service turns unhealthy, and again when it recovers,
- the lakehouse's computer has [little memory or disk left](monitor-and-debug.md#see-whether-the-computer-runs-short), and again when it has enough.

## Before you start

- A project with its services running: `uv run phlo services start`. A [puddle](run-a-puddle-or-pond.md) needs none for step 1 and 2. To be told about late tables, its [worker](run-phlo-on-dbos.md#run-schedules) must run.
- The address to send to. For Slack, make one at [Slack's page for incoming webhooks](https://api.slack.com/messaging/webhooks): it is a web address that posts to one channel. Email, PagerDuty and other systems work too.

## 1. Turn alerts on

```bash
uv run phlo alerts on
```

Paste the address when it asks. Phlo sends a test there first. If the test does not arrive, nothing changes. Then Phlo:

- keeps the address with your project's secrets, because anyone who has it can post to it,
- adds `alerts: ${ALERTS_URL}` to `phlo.yaml`,
- restarts the services that run your loads, which takes about half a minute. A load that is going on right then is cut off.

`uv run phlo alerts off` takes all of this back.

You can also do it in Observatory. Open a table made from files, choose **Keep it up to date**, and press **Tell me by email or in a chat**.

These forms work:

| URL | Goes to |
| --- | --- |
| `https://hooks.slack.com/services/...` | Slack, as a message with severity colour. |
| `pagerduty://<routing key>` | PagerDuty Events API v2. When a service recovers, or the computer has room again, the incident is resolved. |
| `smtp://user:password@mail.example.com:587?to=ops@example.com` | Email. Separate several receivers with commas, and add `&from=` to set the sender. The connection is encrypted with STARTTLS. Use `smtps://` if your server uses port 465, or add `&starttls=false` if it has no encryption. |
| any other `https://` or `http://` URL | A generic webhook. It receives the event as JSON (`"schema": "phlo.alert.v1"`, with `kind`, `title`, `message`, `severity`, `subject`, `run_id`, `project`, `occurred_at`). |

In an email user name or password, write `@` as `%40`, `:` as `%3A` and `/` as `%2F`.

You will see a new service called `alerts-docker`. It lets Phlo see which containers are healthy. It can only read their names and states, not their settings or logs, and it cannot change anything.

## 2. Check it works

```bash
uv run phlo alerts test
```

A test message should arrive. The command fails if it was not accepted. To see where alerts go without sending one, use `uv run phlo alerts status`.

## Send to several places, or fewer events

Write the setting yourself. Store each address with `uv run phlo secrets set NAME`, list them under `to`, and list the events you want under `events`:

```yaml
alerts:
  to:
    - ${SLACK_WEBHOOK}
    - smtp://${SMTP_USER}:${SMTP_PASSWORD}@mail.example.com:587?to=ops@example.com
  events: [run_failed, check_failed, backup_failed, service_unhealthy, computer_low]
```

All the events are `run_failed`, `check_failed`, `approval_waiting`, `backup_failed`, `service_unhealthy` and `computer_low`. Without `events` you get all of them. Apply a change with `uv run phlo services init` and `uv run phlo services restart`. A late table is sent as `check_failed`, and so is a file that does not come.

## What to expect

- **Failed runs, checks and approvals** arrive within about a minute. Dagster looks for them once a minute. Things that failed before you turned alerts on are not sent.
- **A late table** is reported once, and again only if it catches up and becomes late again. A table that has never been loaded counts as late.
- **A file that does not come** is reported once. For a table made from files, set how long is too long on its **Keep it up to date** page, or as `expect_within_hours` in `workflows/files/<table>.yml`.
- **An unhealthy service** is reported once, and once more when it is healthy again. If Phlo cannot find out how the services are, it tells you that too.
- **Little memory or disk** is reported once, again if it gets worse, and once more when there has been enough for half an hour. Memory has to be short for five minutes first, because one large question can need it all for a moment. This needs the [helper](monitor-and-debug.md#restart-a-service-from-the-browser), which `phlo services start` starts.
- **A failed backup** is reported by the backup command itself.
- **The same alert can arrive twice.** If one of your destinations does not answer, Phlo tries again a minute later, at all of them.
- **If Dagster is down, no alerts are sent**, because Dagster sends them. On a server, set a [heartbeat](run-in-production.md#6-hear-about-problems), so that something outside it tells you.

## If something goes wrong

| You see | Do this |
| --- | --- |
| An error that `${ALERTS_URL}` is not set | Run `uv run phlo secrets set ALERTS_URL`. |
| An error that no destination recognises the address | Compare it with the table in step 1. The error shows only the start of the address, to keep the password out of your logs. |
| The test works, but a failed run sends nothing | Run `uv run phlo services init` and `uv run phlo services restart`. |

## Send alerts somewhere else

A plugin can add another destination, or another reason to send an alert. In a resource provider, return `AlertDestinationSpec` objects from `get_alert_destinations()`, or `AlertSourceSpec` objects from `get_alert_sources()`. See [Plugin API](../reference/plugin-api.md).

## Related

- [Monitor and debug](monitor-and-debug.md)
- [Back up and restore](back-up-and-restore.md)
- [Configuration](../reference/configuration.md#alerts)
