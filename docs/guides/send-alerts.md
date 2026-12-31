# Send alerts

Find out when something goes wrong: in Observatory, in Slack, by email or in another system. You press one button or run one command. After that you hear when:

- a run fails,
- a quality check fails,
- a load has [far more or fewer rows than usual](#loads-of-an-unusual-size),
- a table is late: two hours after its [schedule](../reference/configuration.md#schedules), or past its `freshness_hours`,
- a file you expect does not come,
- a run waits for someone to approve it (see [write-audit-publish](../concepts/write-audit-publish.md)),
- somebody [reports a problem](keep-track-of-a-problem.md#report-a-problem) with a table,
- `phlo backup create` fails,
- a service turns unhealthy, and again when it recovers,
- the lakehouse's computer has [little memory or disk left](monitor-and-debug.md#see-whether-the-computer-runs-short), and again when it has enough.

## Before you start

- A project with its services running: `uv run phlo services start`. A [puddle](run-a-puddle-or-pond.md) needs none for step 1 and 2. To be told about late tables and unusual loads, its [worker](run-phlo-on-dbos.md#run-schedules) must run.
- Alerts in Observatory need nothing else. To send them somewhere else, you need an address to send them to. For Slack, make one at [Slack's page for incoming webhooks](https://api.slack.com/messaging/webhooks): it is a web address that posts to one channel. Email, PagerDuty and other systems work too.

## 1. Turn alerts on

You can have alerts in Observatory, send them somewhere else, or both.

### In Observatory

Click the bell at the top of the menu and press **Show them here**. Leave **Where** on **Here in Observatory** and press **Turn it on**. The first alert is a test. This command does the same:

```bash
uv run phlo alerts on --observatory
```

You need no address and no password, and nothing restarts, so a load that is running is not interrupted.

A red dot on the bell means you have something unread. Click the bell to see what happened, with a link to the run, the table or the page that helps. Each alert stays for 7 days. Each person who uses Observatory sees the alerts for [their own tables](monitor-and-debug.md#see-failed-loads-behind-the-bell). When you mark one as read, it is marked only for you.

To hear about new alerts while you work on something else, tick **Also tell me with a notification of this browser**, there or in the list behind the bell. Your browser asks once whether you allow it. Your computer then shows a notification for each one, as long as Observatory is open in a tab. Each person chooses this in their own browser. This works only if Observatory's address starts with `https://`, or if Observatory runs on your own computer.

### By email, in a chat or in another system

```bash
uv run phlo alerts on
```

Paste the address when it asks. phlo sends a test there first. If the test does not arrive, nothing changes. Then phlo:

- keeps the address with your project's secrets, because anyone who has it can post to it,
- adds `${ALERTS_URL}` to `alerts` in `phlo.yaml`,
- restarts the services that run your loads, which takes about half a minute. A load that is going on right then is cut off.

You can also do it in Observatory: open **Settings**, choose **Alerts**, and press **Tell me by email or in a chat**. You pick a place there and fill in what it needs, so you do not have to write an address. `uv run phlo alerts places` lists the same places, and `uv run phlo alerts on --place email` asks for the same things.

These forms work:

| URL | Goes to |
| --- | --- |
| `https://hooks.slack.com/services/...` | Slack, as a message with severity colour. |
| `pagerduty://<routing key>` | PagerDuty Events API v2. When a service recovers, or the computer has room again, the incident is resolved. |
| `smtp://user:password@mail.example.com:587?to=ops@example.com` | Email. Separate several receivers with commas, and add `&from=` to set the sender. The connection is encrypted with STARTTLS. Use `smtps://` if your server uses port 465, or add `&starttls=false` if it has no encryption. |
| any other `https://` or `http://` URL | A generic webhook. It receives the event as JSON (`"schema": "phlo.alert.v1"`, with `kind`, `title`, `message`, `severity`, `subject`, `run_id`, `project`, `occurred_at`). |

In an email user name or password, write `@` as `%40`, `:` as `%3A` and `/` as `%2F`.

### Turn them off

Open **Settings** in Observatory, choose **Alerts**, and press **Stop showing them here** or **Stop sending them**. Or run one of these:

| Command | What it does |
| --- | --- |
| `uv run phlo alerts off --observatory` | Alerts no longer show in Observatory. Failed loads still show there. |
| `uv run phlo alerts off --address` | phlo sends nothing to the address any more, and forgets it. |
| `uv run phlo alerts off` | Both. |

### The service that comes with it

You will see a new service called `alerts-docker`. It lets phlo see which containers are healthy. It can only read their names and states, not their settings or logs, and it cannot change anything.

## 2. Check it works

```bash
uv run phlo alerts test
```

A test message should arrive in each place. The command fails if any of them is not accepted. To see where alerts go without sending one, use `uv run phlo alerts status`.

## Send to several places, or fewer events

Write the setting yourself. Store each address with `uv run phlo secrets set NAME`, list them under `to`, and list the events you want under `events`:

```yaml
alerts:
  to:
    - observatory
    - ${SLACK_WEBHOOK}
    - smtp://${SMTP_USER}:${SMTP_PASSWORD}@mail.example.com:587?to=ops@example.com
  events: [run_failed, check_failed, backup_failed, service_unhealthy, computer_low]
```

All the events are `run_failed`, `check_failed`, `load_unusual`, `approval_waiting`, `problem_reported`, `backup_failed`, `upkeep_failed` (tidying tables or deleting old data did not work), `service_unhealthy` and `computer_low`. Without `events` you get all of them. `observatory` stands for the list behind the bell. A change to `events`, or adding or removing `observatory` under `to`, takes effect at once. After you add an address that uses a secret, run `uv run phlo services init` and `uv run phlo services restart`. A late table is sent as `check_failed`, and so is a file that does not come.

## Loads of an unusual size

A source can send almost nothing while every run and check passes. phlo learns how many rows each table usually gets, and tells you when a load is far from it:

```text
Unusual load: dlt_orders
It loaded 12 rows for 2026-12-24. It usually loads 900 to 1,100.
```

You set no limits. phlo compares a load with the loads of the last 100 days, and with those of the same weekday and about the same hour once there are five of them. It tells you about less than half of the lowest, or more than one and a half times the highest. The load itself goes on.

- **For the first two weeks it says nothing**, because it has to see some weekends first. If the table has a partition for each day, you can load [the days before](../concepts/assets-partitions-and-schedules.md#partitions), and it learns from those at once.
- **Several unusual loads in a row send one message.** After five in a row over at least four days, phlo takes the new size as normal and learns again.
- **What happens each month stops being news.** After three times in 100 days, you do not hear about it again.
- **phlo knows the size of most loads from the tool that ran them.** Some do not say it, such as phlo-transform. phlo counts the rows of those tables after each load, but only while this alert is on. It then compares all the rows of the table. It does not count views.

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
- **A file that does not come** is reported once. For a table made from files, set how long is too long on its **Keep it up to date** page, or as `expect_within_hours` in `domains/files/ingest/<table>.yml`.
- **An unhealthy service** is reported once, and once more when it is healthy again. If phlo cannot find out how the services are, it tells you that too.
- **Little memory or disk** is reported once, again if it gets worse, and once more when there has been enough for half an hour. Memory has to be short for five minutes first, because one large question can need it all for a moment. This needs the [helper](monitor-and-debug.md#start-stop-or-restart-a-service-from-the-browser), which `phlo services start` starts.
- **A failed backup** is reported by the backup command itself.
- **A destination that does not answer gets the alert later.** phlo tries again after a minute, then after longer and longer, for three days. Your other destinations get it once. Dagster, Airflow and `phlo worker` do this; an alert waits until one of them runs.
- **The same alert can arrive twice** if phlo stops at the moment it sends one.
- **If Dagster is down, no alerts are sent**, because Dagster sends them. On a server, set a [heartbeat](run-in-production.md#6-hear-about-problems), so that something outside it tells you.

## If something goes wrong

| You see | Do this |
| --- | --- |
| An error that `${ALERTS_URL}` is not set | Run `uv run phlo secrets set ALERTS_URL`. |
| An error that no destination recognises the address | Compare it with the table in step 1. The error shows only the start of the address, to keep the password out of your logs. |
| The test works, but a failed run sends nothing | Run `uv run phlo services init` and `uv run phlo services restart`. |
| Alerts show behind the bell, but your browser says nothing | Look below the list behind the bell. If your browser blocks notifications from Observatory, it says so there. Allow them in the browser's settings for this site. Your computer can also hide them, for example when Do Not Disturb is on. |

## Send alerts somewhere else

If you write a package, it can add another destination, or another reason to send an alert. In its resource provider, return `AlertDestinationSpec` objects from `get_alert_destinations()`, or `AlertSourceSpec` objects from `get_alert_sources()`. A destination can also say what people fill in, and is then in Observatory beside the others. See [Plugin API](../reference/plugin-api.md#a-place-for-alerts).

## Related

- [Monitor and debug](monitor-and-debug.md)
- [Back up and restore](back-up-and-restore.md)
- [Configuration](../reference/configuration.md#alerts)
