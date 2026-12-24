# Run it every day

Your tables are right, but they only change when you type a command. In this chapter the project starts working by itself: it loads and rebuilds every morning, tells you when it could not, and gets a web page where other people can look.

## 1. Know what "today" is

A daily load has to know which day to load. The answer is always *yesterday*. Today is not over, and if you load it at 06:00 you get a quarter of a day that looks like a very bad one.

So when you do not name a day, Phlo takes the last complete one. Days are counted in UTC until you [choose a time zone](../concepts/assets-partitions-and-schedules.md#time-zone). Try it. First let `shop.py` make up the orders of the real yesterday. Then load that day and build everything:

```bash
uv run python shop.py trade yesterday
uv run phlo materialize --select "*"
```

The first line that Phlo prints names the day, such as `Run 49f52e9b for 2026-12-22: 10 assets`. That is the whole daily job. Now let something else type it.

## 2. Say when

A load gets a time with one line. Add to each load in `workflows/ingestion/shop.py`:

```text
cron="0 6 * * *",
```

It goes inside the brackets of `@phlo.ingest.dlt(...)`, as the last line. The five fields are minute, hour, day of the month, month and day of the week, so this is every day at 06:00. [crontab.guru](https://crontab.guru) explains any combination.

The models need a time as well. Without one, your raw tables would be fresh each morning and your report would still show last week. Add to `phlo.toml`:

```toml
[phlo_transform.schedules]
"*" = "0 6 * * *"
```

`"*"` stands for all models. They have the same time as the loads, and that does not mean that everything starts at once. Assets with the same schedule run together, in the order they need each other. If a load takes an hour, the models wait for an hour. [Orchestration](../concepts/orchestration.md) explains why this is better than starting the models at 07:00 and hoping.

## 3. Start the worker

Something has to watch the clock. That is the *worker*, one program that keeps running:

```bash
uv run phlo worker
```

```text
15:15:22 Worker ready
         schedule 0 6 * * * (UTC), next 2026-12-24 06:00: dlt_products, dlt_customers, dlt_orders,
         dlt_order_items, dlt_payments, dim_customers, dim_products, fct_sales, order_items, orders
```

Check two things: the time, which is in UTC here, and that all ten assets are in the list. An asset that is not there will never run by itself.

If you do not want to wait until 06:00, change all of them to a few minutes from now, such as `"20 15 * * *"` for 15:20 UTC. The worker notices the change by itself. Watch it run, then change them back.

A few things are good to know:

- **It has to be running.** If the worker was off for three days, it makes up for that with one run when it comes back. That run loads yesterday. Load the days between yourself, with `--partition-range`.
- **`shop.py` does not run by itself.** A real shop has new orders each day. This one has them only when you run `uv run python shop.py trade yesterday`. If you leave the worker on overnight, run that after midnight and before the load at 06:00. Otherwise `dlt_payments` fails, because there is no payment file for that day.
- **Stopping it is safe.** Press Ctrl-C. A run that was busy continues when you start the worker again.
- **Nothing runs twice at once.** If you type a command while the worker is busy with the same table, yours waits.

On a server, the worker should start by itself after a reboot. [Run Phlo on DBOS](../guides/run-phlo-on-dbos.md#keep-the-worker-running-on-a-linux-server) has the few lines you need.

## 4. Look at it in Observatory

So far you looked at your lakehouse through a terminal. Other people will not. Observatory is Phlo's web page. Stop the worker with Ctrl-C, then add it:

```bash
uv run phlo services add observatory
```

After about half a minute, open [localhost:3001](http://localhost:3001). This also starts the worker for you, in the background, so you do not need the one in your terminal any more.

Open **Data** and choose `fct_sales`:

![The page of the table fct_sales. Its last load worked, and it loads again on 24 December at 06:00. All 4 checks pass. Finance looks after it. Below are its columns, with an example of what each holds.](../images/learn-table.png)

These are the three questions that people have about a table: is it up to date, is it right, and who do I ask? You already gave the answers. They come from the `cron`, from the `@key` and `@not-null` lines, and from `@owner`.

Choose **Where it comes from**:

![A map in three columns. dlt_customers, dlt_order_items and dlt_orders feed dim_customers, order_items and orders, which feed fct_sales.](../images/learn-lineage.png)

Nobody drew this. Phlo knows it from your SQL. When someone asks where a number comes from, or when you want to know what breaks if you change `orders`, look here. This is called [lineage](../concepts/lineage.md).

To stop everything, run `uv run phlo services stop`. To start it again, for example after a reboot, run `uv run phlo services start`.

## 5. Say when a table is too old

A failed run is easy to notice. It is harder to notice that nothing ran at all: no error, only a number that stays the same. So say how old a table may get, and you hear about that too.

The orders are the table to watch, because there are new ones every day. Change `orders` in `workflows/ingestion/shop.py` to:

```python
@phlo.ingest.dlt(
    table_name="orders",
    unique_key="order_id",
    validation_schema=Order,
    group="shop",
    owner="Sales",
    cron="0 6 * * *",
    freshness_hours=(26, 48),
)
def orders(partition_date: str):
    """Orders that were placed or changed on one day."""
    return ask_shop("select * from orders where date(updated_at) = ?", partition_date)
```

Only the line with `freshness_hours` is new. A load that runs once a day is at most 24 hours old, and two hours extra allow for a slow morning. After 26 hours you get a warning, and after 48 it is a problem.

Set it only on tables where someone would act on it. For the others it is noise. [Freshness and service levels](../concepts/freshness-and-service-levels.md) helps you choose the numbers.

## 6. Hear about it

Nobody looks at a web page every morning. Let Phlo send a message. For Slack, [make an incoming webhook](https://api.slack.com/messaging/webhooks), which is a web address that posts to one channel. Anyone who has the address can post there, so store it as a secret. Phlo asks for the value twice, and does not show what you type or paste:

```bash
uv run phlo secrets set ALERTS_URL
```

Add this line to `phlo.yaml`:

```yaml
alerts: ${ALERTS_URL}
```

Then send a test, and restart so that the worker knows about it too:

```bash
uv run phlo alerts test
uv run phlo services stop
uv run phlo services start
```

You now get a message when a run fails, when a check fails, and when `raw.orders` is too old. [Send alerts](../guides/send-alerts.md) shows how to use email or another system.

The worker sends these messages. If the whole machine is off, nobody does. For something important, let a service outside the machine check that it is alive.

## What you have now

Every morning at 06:00 UTC:

1. Five loads fetch yesterday, side by side, and check each row.
2. The silver tables are built from those that succeeded, and compared with the payments.
3. The gold tables follow, if everything before them is right.
4. If not, the report keeps yesterday's numbers and you get a message that says why.

The last point is the important one. In the next chapter you see it happen five times.

**Next:** [When the data goes wrong](when-the-data-goes-wrong.md)

## Go further

- [Assets, partitions, and schedules](../concepts/assets-partitions-and-schedules.md) for more ways to choose what runs
- [Set up Observatory](../guides/set-up-observatory-locally.md) for everything that page can do
- [Observability](../concepts/observability.md) on what is worth watching
