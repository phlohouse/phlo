# Run it every day

Your tables are right, but they only change when you type a command. In this chapter the project starts working by itself: it loads and rebuilds every morning, tells you when it could not, and gets a web page where other people can look.

## 1. Know what "today" is

A daily load has to know which day to load. The answer is always *yesterday*. Today is not over, and if you load it at 06:00 you get a quarter of a day that looks like a very bad one.

So when you do not name a day, phlo takes the last complete one. Days are counted in UTC until you [choose a time zone](../concepts/assets-partitions-and-schedules.md#time-zone). Try it. First let `shop.py` make up the orders of the real yesterday. Then load that day and build everything:

```bash
uv run python shop.py trade yesterday
uv run phlo run --select "*"
```

The first line that phlo prints names the day, such as `Run 49f52e9b for 2026-12-22: 10 assets`. That is the whole daily job. Now let something else type it.

## 2. Say when

Put the time in `phlo.yaml`, at the end:

```yaml
schedules:
  cron: "0 6 * * *"
```

The five fields are minute, hour, day of the month, month and day of the week, so this is every day at 06:00. [crontab.guru](https://crontab.guru) explains any combination.

This one line covers everything: the loads, the models, and what you add later. It does not mean that everything starts at once. The assets run in the order they need each other. If a load takes an hour, the models wait for an hour. [Orchestration](../concepts/orchestration.md) explains why this is better than starting the models at 07:00 and hoping.

If one load needs another time, give it a `cron=` of its own in the brackets of `@phlo.ingest.dlt(...)`.

## 3. Start the worker

Something has to watch the clock. That is the *worker*, one program that keeps running:

```bash
uv run phlo worker
```

```text
2026-12-31 14:52:03 Worker ready
         schedule 0 6 * * * (UTC), next 2027-01-01 06:00: dlt_products, dlt_customers, dlt_orders,
         dlt_order_items, dlt_payments, dim_customers, dim_products, fct_sales, order_items, orders
```

Check two things: the time, which is in UTC here, and that all ten assets are in the list. An asset that is not there will never run by itself.

If you do not want to wait until 06:00, change the time to a few minutes from now, such as `"20 15 * * *"` for 15:20 UTC. The worker notices the change by itself. Watch it run, then change it back.

A few things are good to know:

- **It catches up.** If the worker was off for three days, it loads each of those days when it comes back, the oldest first. It looks back 7 days. `catch_up_days`, below `cron`, changes that. Tables without days that those loads read come first.
- **`shop.py` does not run by itself.** A real shop has new orders each day. This one has them only when you run `uv run python shop.py trade yesterday`. If you leave the worker on overnight, run that after midnight and before the load at 06:00. Otherwise `dlt_payments` fails, because there is no payment file for that day.
- **Stopping it is safe.** Press Ctrl-C. A run that was busy continues when you start the worker again.
- **Nothing runs twice at once.** If you type a command while the worker is busy with the same table, yours waits.

On a server, the worker should start by itself after a reboot. [Chapter 5](put-it-on-a-server.md#4-start-it-with-the-machine) has the one command for that.

## 4. Look at it in Observatory

So far you looked at your lakehouse through a terminal. Other people will not. Observatory is phlo's web page. Stop the worker with Ctrl-C, then add it:

```bash
uv run phlo services add observatory
```

After about half a minute, open [localhost:3001](http://localhost:3001). This also starts the worker for you, in the background, so you do not need the one in your terminal any more.

Open **Data** and choose `fct_sales`:

![The page of the table fct_sales. Its last load worked, and it loads again on 24 December at 06:00. All 4 checks pass. Finance looks after it. Below are its columns, with an example of what each holds.](../images/learn-table.png)

These are the three questions that people have about a table: is it up to date, is it right, and who do I ask? You already gave the answers. They come from the time in `phlo.yaml`, from the `@key` and `@not-null` lines, and from `@owner`.

Choose **Where it comes from**:

![A map in three columns. dlt_customers, dlt_order_items and dlt_orders feed dim_customers, order_items and orders, which feed fct_sales.](../images/learn-lineage.png)

Nobody drew this. phlo knows it from your SQL. When someone asks where a number comes from, or when you want to know what breaks if you change `orders`, look here. This is called [lineage](../concepts/lineage.md).

To stop everything, run `uv run phlo services stop`. To start it again, for example after a reboot, run `uv run phlo services start`.

## 5. Hear about it

Nobody looks at a web page every morning. Let phlo tell you. The quickest way is in Observatory: click the bell at the top of the menu and press **Show them here**. To get a message somewhere else, you need an address. For Slack, [make an incoming webhook](https://api.slack.com/messaging/webhooks), which is a web address that posts to one channel. Then run:

```bash
uv run phlo alerts on
```

It asks for the address, does not show what you paste, and sends a test message there. When that arrives, it stores the address with your secrets, because anyone who has it can post in your channel. It also restarts the worker, so that the worker knows about it too.

phlo now tells you in three cases:

- **A run fails.**
- **A check fails.**
- **A table is late.** This is the one that is hard to notice yourself: nothing went wrong, no error, only a number that stays the same. phlo knows when each table is due, because you gave it a time. When a table is not there two hours later, you hear about it. `uv run phlo status --stale` shows the same tables.

[Send alerts](../guides/send-alerts.md) shows how to use email or another system. [Freshness and service levels](../concepts/freshness-and-service-levels.md) is about tables that need a stricter limit than two hours.

The worker sends these messages. If the whole machine is off, nobody does. Chapter 5 solves that.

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
