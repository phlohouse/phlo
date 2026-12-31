# See what phlo does by itself

Besides the loads and models that you schedule, phlo has a few small jobs of its own. It looks for a newer version of itself and deletes rows that a table no longer keeps. If you turn them on, it also makes backups and tidies tables. These jobs have their own page and never show up under **Runs**.

| Job | What it does | By default |
| --- | --- | --- |
| `updates` | Looks for a newer phlo. It never installs one. | On, every day at 07:00 |
| `backups` | Makes a backup, checks it and deletes the ones that are too old. | Off |
| `tidy` | [Tidies every table](maintain-a-table.md#tidy-on-a-schedule): joins small files and deletes old versions. | Off |
| `old-data` | Deletes rows that are [older than their table's `retention` allows](retain-data.md). A table without `retention` keeps everything. | On, every day at 03:17 |

## In Observatory

Open **Lakehouse**, then **Upkeep**. Only administrators see it. For each job, the page shows when it runs next, how the last run went and what the result was. You can run a job now, change its time or turn it off.

You do not have to look there every day. Home and the menu tell you when there is a newer phlo, or when a job did not work.

## In a terminal

```bash
uv run phlo upkeep                                  # what there is, and how it went
uv run phlo upkeep set backups --at "0 2 * * *"     # every night at 02:00
uv run phlo upkeep set tidy                         # its usual time, Sunday at 04:00
uv run phlo upkeep set updates --off
uv run phlo upkeep run updates                      # now
```

You give a time as a five-field cron expression: minute, hour, day of the month, month and day of the week. It follows the [`timezone`](../reference/configuration.md) of the project, which is UTC unless you set one.

## In phlo.yaml

The commands and the page write these settings for you:

```yaml
timezone: Europe/London
backup:
  schedule: "0 2 * * *"
upkeep:
  updates: "0 7 * * 1"     # or never
  old_data: "17 3 * * *"   # or never
schedules:
  tidy: "0 4 * * 0"
```

You do not have to restart anything after a change.

## When a job does not run

- **phlo has to be running.** Its helper, a small program on the computer that runs the services, does these jobs. `uv run phlo services start` starts it. You can also start it with `uv run phlo helper start`.
- **The computer was off or asleep.** A job that was missed runs once, a few minutes after phlo is back.
- **Another change is in progress.** Backups, tidying and deleting old data wait until an upgrade or another change to the services is finished.
- **You turned the helper off.** With `helper: false` in `phlo.yaml`, phlo does none of these jobs. You can still run `phlo backup run`, `phlo storage tidy --all` and `phlo retention run` from a scheduler of your own.
- **The project runs on Fly.io with `phlo host`.** The machine there makes the backups, tidies the tables and deletes old data. Your own computer then does none of that. The machine wakes up for backups only. It tidies tables and deletes old data the next time it is awake.

If a job does not work, [an alert](send-alerts.md) can tell you: `backup_failed` for backups, and `upkeep_failed` for tidying and old data.

## What the update check sends

It asks the places your packages come from, normally PyPI and GitHub, which versions are available. It sends nothing about your project. Turn it off with `uv run phlo upkeep set updates --off`.

To check for updates yourself, use `uv run phlo upgrade check`. It changes nothing. [Upgrade phlo](upgrade-phlo.md) explains the next step.
