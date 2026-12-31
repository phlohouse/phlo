# Assets, partitions, and schedules

This page explains the words you meet as soon as you run something, and the commands that go with them.

## Assets

An asset is something phlo can build. It is usually one table. You define assets in `domains/`: each function with a `@phlo.ingest` line above it is one, and so is each dbt model.

The name of an asset is not the name of its table:

| You write | The asset is called | It writes |
| --- | --- | --- |
| `@phlo.ingest.dlt(table_name="events")` | `dlt_events` | `raw.events` |
| A dbt model `event_summary.sql` | `event_summary` | `raw.event_summary` |

`phlo status` lists all of them. `phlo run` builds one:

```bash
uv run phlo run dlt_events
```

## What depends on what

If a dbt model reads the table that `dlt_events` writes, the model depends on `dlt_events`. The asset that is read is *upstream*, and the one that reads is *downstream*. Dagster draws this as a graph and builds upstream assets first.

- In dbt, you say it with `source()` and `ref()`. See [Transform with dbt](../guides/transform-with-dbt.md).
- In Python, you say it with `depends_on`.

A plus sign selects these too:

| Command | Builds |
| --- | --- |
| `phlo run dlt_events` | Only `dlt_events` |
| `phlo run --select "dlt_events+"` | And everything downstream |
| `phlo run --select "+event_summary"` | `event_summary` and everything upstream |
| `phlo run --select "dlt_orders,dlt_customers"` | Both |
| `phlo run --select "tag:provider=dlt"` | Everything loaded with dlt |
| `phlo run --select "*"` | Everything |

Add `--dry-run` to see the command without running it. With Dagster, you can use all of its [selection syntax](https://docs.dagster.io/guides/build/assets/asset-selection-syntax).

## Partitions

A partition is one slice of a table's data. In phlo it is usually one day. When a day goes wrong, you load that day again and leave the rest alone.

![A grid of three assets and five days. On 15 January dlt_events failed, so the two tables after it have a gap. One command runs that day again for all three.](../images/assets-and-partitions.svg)

```bash
uv run phlo run dlt_events --partition 2025-01-15
```

Without `--partition`, phlo uses yesterday. A day starts at midnight in the project's [time zone](#time-zone). Today is not over, so its data would be incomplete. That is why asking for today is refused.

For several days, give a list or a range. They run one after another:

```bash
uv run phlo run dlt_events --partition 2025-01-15,2025-01-16
uv run phlo run dlt_events --partition-range 2025-01-15..2025-01-20
```

phlo stops at the first day that fails. Add `--keep-going` to try the rest anyway.

Some data has no days, such as a list of countries. Use `partitioned=False` for it, and leave out `--partition`. See [Data intervals](../guides/data-intervals.md) to load records by when they changed.

dbt models are loaded by day too. dbt seeds, which are small CSV files kept with the project, are not. phlo loads a seed again when its file or its dbt settings have changed. With [write-audit-publish](write-audit-publish.md), seeds load every time.

## Backfills

A backfill loads many past days, for example when you add a new source or fix a mistake. Each day is a run of its own:

```bash
uv run phlo backfill dlt_events --start-date 2025-01-01 --end-date 2025-01-31
```

- `--resume` carries on where an interrupted backfill stopped.
- `--select "group:orders"` loads several assets for each day.
- `--parallel 4` loads four days at once, with DBOS and with Dagster. It is one day at a time unless you ask, since only you know what the source can take. With Dagster, `--delay` waits between days.

With DBOS only the reading overlaps. The days are still written one at a time, oldest first, so a row that two days both have ends up as the later day has it. A load that depends on another table waits for its day, and so do models. A source that answers slowly gains the most.

You do not need it after a short outage: a [scheduled run](#schedules) also loads the days that were missed.

## Schedules

To run everything once a day, set the time in `phlo.yaml`:

```yaml
schedules:
  cron: 0 6 * * *
```

Every load, model and export now runs at 06:00, each after the tables that it reads. If one fails, what comes after it is not built. The five fields are minute, hour, day of the month, month and day of the week. [crontab.guru](https://crontab.guru) explains any combination.

To give one asset another time, add `cron` to it. `cron="never"` keeps it out of the schedule:

```python
@phlo.ingest.dlt(
    table_name="events",
    unique_key="event_id",
    validation_schema=EventsSchema,
    group="csv",
    cron="0 */6 * * *",
)
```

Without a schedule in `phlo.yaml`, only the assets that have a `cron` run by themselves, and nothing after them. For SQL models, see [dbt](../guides/transform-with-dbt.md#8-rebuild-it-every-day) or [phlo-transform](../guides/transform-with-phlo-transform.md#rebuild-models-on-a-schedule).

`phlo run` always uses your files as they are now. Dagster's schedules use them after `uv run phlo services restart --service dagster-code`. The computer and the services must be running when a schedule is due. If they were not, the next run also loads the days that were missed, up to [seven days back](../reference/configuration.md#schedules).

To pause the scheduled runs, or start them again, open the job's page in Observatory. It lists the assets and their times.

## Turn an asset off

Pausing only stops the scheduled runs. To stop an asset completely, turn it off:

```bash
uv run phlo assets off dlt_orders
```

Until you turn it on again:

- schedules, watches, backfills and selections such as `dlt_customers+` leave it out, and say so,
- phlo refuses to run it, even if you name it,
- you get no alert that it is late,
- its table stays, and anyone can still read it,
- tables built from it are still built, from the data it already has.

`uv run phlo assets list` shows what is off, and `uv run phlo assets on dlt_orders` turns it on again. The next scheduled run then also loads the days it missed, up to [seven days back](../reference/configuration.md#schedules).

To turn off several assets at once, give their names, a group or a schedule:

```bash
uv run phlo assets off 'group:marketing'
uv run phlo assets off --cron '0 6 * * *'
```

In Observatory, open the table and select **Turn off** in its **...** menu. On a job's page, **Turn off** turns off everything in the job. The **Jobs and schedules** page lists what is off.

It works the same on DBOS, Dagster and Airflow. phlo saves this setting in your project, in the table's file in `descriptions/`:

```yaml
table: raw.orders
turned_off: true
```

If you [require a review](../guides/change-a-model.md#require-a-review), the change waits for a review.

## Time zone

Days and schedules are in UTC until you choose a time zone in `phlo.yaml`:

```yaml
timezone: Europe/London
```

Now a day of data starts at midnight in London, and `cron="0 6 * * *"` runs at 06:00 there, in summer and in winter. This goes for every load, model and notebook in the project.

Twice a year the clocks change. phlo then does this:

- The day has 23 or 25 hours, and phlo loads all of it.
- A run at a time that the clock skips, such as 01:30, starts right after the change. On Airflow it starts an hour later than usual, at 02:30.
- A run at a time that comes twice happens once, the second time. A schedule for every hour keeps running every hour.

The names are those of the [time zone database](https://en.wikipedia.org/wiki/List_of_tz_database_time_zones), such as `America/New_York`. After you change the time zone, restart the services: `uv run phlo settings set timezone=Europe/London` does both. A schedule can run once right after that, when its time has already passed on the new clock.

**If you already have data by day**, the names of the days stay the same, and what is loaded stays as it is. Only days that you load from then on start at the new midnight. The hours between the old midnight and the new one can be missing after the last day you loaded, so load that day once more.

## Sensors

A sensor starts something when a condition is met instead of at a set time. phlo uses them for you: to load a file when it changes (`watch=`), to send alerts, and to publish data once its checks pass. They appear in Dagster under **Automation**.

## Related

- [Write a load in Python](../guides/ingest-data.md) to write an asset
- [Write, audit, and publish](write-audit-publish.md) to check data before anyone sees it
- [CLI](../reference/cli.md) for every option of these commands
