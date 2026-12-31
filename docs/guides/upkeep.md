# See what phlo does by itself

Besides the loads and models that you schedule, phlo has a few small jobs of its own. It looks for a newer version of itself, and it makes backups if you want them. These jobs have their own page and never show up under **Runs**.

| Job | What it does | By default |
| --- | --- | --- |
| `updates` | Looks for a newer phlo. It never installs one. | On, every day at 07:00 |
| `backups` | Makes a backup, checks it and deletes the ones that are too old. | Off |

## In Observatory

Open **Lakehouse**, then **Upkeep**. Only administrators see it. For each job, the page shows when it runs next, how the last run went and what the result was. You can run a job now, change its time or turn it off.

You do not have to look there every day. Home and the menu tell you when there is a newer phlo, or when a job did not work.

## In a terminal

```bash
uv run phlo upkeep                                  # what there is, and how it went
uv run phlo upkeep set backups --at "0 2 * * *"     # every night at 02:00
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
```

You do not have to restart anything after a change.

## When a job does not run

- **phlo has to be running.** Its helper, a small program on the computer that runs the services, does these jobs. `uv run phlo services start` starts it. In a project without the API, this happens only if backups are on. You can also start it with `uv run phlo helper start`.
- **The computer was off or asleep.** A job that was missed runs once, a few minutes after phlo is back.
- **Another change is in progress.** A backup waits until an upgrade or another change to the services is finished.
- **You turned the helper off.** With `helper: false` in `phlo.yaml`, phlo does none of these jobs. You can still run `phlo backup run` from a scheduler of your own.
- **The project runs on Fly.io with `phlo host`.** The machine there makes the backups, and it wakes up to make them. Your own computer then makes none.

## What the update check sends

It asks the places your packages come from, normally PyPI and GitHub, which versions are available. It sends nothing about your project. Turn it off with `uv run phlo upkeep set updates --off`.

To check for updates yourself, use `uv run phlo upgrade check`. It changes nothing. [Upgrade phlo](upgrade-phlo.md) explains the next step.
