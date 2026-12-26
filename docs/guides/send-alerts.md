# Send alerts

Get a message in Slack, by email or in another system when something goes wrong. You run one command. After that you hear when:

- a run fails,
- a quality check fails,
- a load has [far more or fewer rows than usual](#loads-of-an-unusual-size),
- a table is late: two hours after its [schedule](../reference/configuration.md#schedules), or past its `freshness_hours`,
- a file you expect does not come,
- a run waits for someone to approve it (see [write-audit-publish](../concepts/write-audit-publish.md)),
- `phlo backup create` fails,
- a service turns unhealthy, and again when it recovers,
- the lakehouse's computer has [little memory or disk left](monitor-and-debug.md#see-whether-the-computer-runs-short), and again when it has enough.

## Before you start

- A project with its services running: `uv run phlo services start`. A [puddle](run-a-puddle-or-pond.md) needs none for step 1 and 2. To be told about late tables and unusual loads, its [worker](run-phlo-on-dbos.md#run-schedules) must run.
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

All the events are `run_failed`, `check_failed`, `load_unusual`, `approval_waiting`, `backup_failed`, `service_unhealthy` and `computer_low`. Without `events` you get all of them. Apply a change with `uv run phlo services init` and `uv run phlo services restart`. A late table is sent as `check_failed`, and so is a file that does not come.

## Loads of an unusual size

A source can send almost nothing while every run and check passes. Phlo learns how many rows each table usually gets, and tells you when a load is far from it:

```text
Unusual load: dlt_orders
It loaded 12 rows for 2026-12-24. It usually loads 900 to 1,100.
```

You set no limits. Phlo compares a load with the loads of the last 100 days, and with those of the same weekday and about the same hour once there are five of them. It tells you about less than half of the lowest, or more than one and a half times the highest. The load itself goes on.

- **For the first two weeks it says nothing**, because it has to see some weekends first. If the table has a partition for each day, you can load [the days before](../concepts/assets-partitions-and-schedules.md#partitions), and it learns from those at once.
- **Several unusual loads in a row send one message.** After five in a row over at least four days, Phlo takes the new size as normal and learns again.
- **What happens each month stops being news.** After three times in 100 days, you do not hear about it again.
- **Phlo knows the size of most loads from the tool that ran them.** Some do not say it, such as phlo-transform. Phlo counts the rows of those tables after each load, but only while this alert is on. It then compares all the rows of the table. It does not count views.

Leave out tables that may have any size by the names of their assets. `*` stands for any text:

```yaml
alerts:
  to: ${ALERTS_URL}
  ignore_unusual_loads: [dlt_clicks, "staging_*"]
```

Observatory marks the same loads on Home and on the page of the table, also without alerts. To stop a run instead of sending a message, set limits yourself with [`row_count_change`](../reference/python-api.md#observe).

## What to expect

- **Failed runs, checks, approvals and unusual loads** arrive within about a minute. Dagster looks for them once a minute. Things that failed before you turned alerts on are not sent.
- **A late table** is reported once, and again only if it catches up and becomes late again. A table with `freshness_hours` also warns once, at the first of its two numbers. A table with [`freshness_hours`](../reference/python-api.md) that has never been loaded counts as late.
- **A file that does not come** is reported once. For a table made from files, set how long is too long on its **Keep it up to date** page, or as `expect_within_hours` in `workflows/files/<table>.yml`.
- **An unhealthy service** is reported once, and once more when it is healthy again. If Phlo cannot find out how the services are, it tells you that too.
- **Little memory or disk** is reported once, again if it gets worse, and once more when there has been enough for half an hour. Memory has to be short for five minutes first, because one large question can need it all for a moment. This needs the [helper](monitor-and-debug.md#start-stop-or-restart-a-service-from-the-browser), which `phlo services start` starts.
- **A failed backup** is reported by the backup command itself.
- **A destination that does not answer gets the alert later.** Phlo tries again after a minute, then after longer and longer, for three days. Your other destinations get it once. Dagster, Airflow and `phlo worker` do this; an alert waits until one of them runs.
- **The same alert can arrive twice** if Phlo stops at the moment it sends one.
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
