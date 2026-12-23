# Ingestion with dlt

To ingest is to fetch data from somewhere else and store it. It sounds like copying, but there is one hard part: you will do it more than once. This page is about loading the same data again without making a mess.

Phlo uses a tool called dlt (data load tool) for this. You write a function that returns rows, and dlt and Phlo do the rest.

## Loading the same day twice

Loads fail. The network drops, or the source sends something odd, so you try again. What should happen to the rows that arrived the first time?

- If you simply **add** the rows again, everything is in the table twice.
- If you **empty the table** first, you lose the other days, and if the second try fails too, you have nothing.

Phlo does something in between. Each row has a key, here `event_id`. If a row with that key is already there, it is **updated**. If not, it is added. So you can load a day as often as you like and get the same result.

![The first try writes orders 1 and 2 and then fails. If the second try adds every row, orders 1 and 2 are counted twice. If it matches on the key, each order is there once.](../images/load-twice-safely.svg)

Try it. Load a day that you already have:

```bash
uv run phlo materialize dlt_events --partition 2025-01-15
uv run phlo trino query "select count(*) from iceberg.raw.events"
```

The number is the same as before.

## Choosing the key

The key must be different for every row and must never change for the same thing. An order number is a good key. A customer's name is not, because two people can share one.

You set it with `unique_key`.

## One day at a time

If you load everything every night, it takes longer each month. So most loads fetch one slice, usually one day, which Phlo calls a *partition*. The date arrives in your function as `partition_date`, and you use it to ask the source for that day only.

This also helps when something goes wrong. You load the bad day again and leave the others alone.

Load a whole week of days with one command:

```bash
uv run phlo backfill dlt_events --start-date 2025-01-01 --end-date 2025-01-07
```

This is called a backfill. Each day is its own run, so if one fails, the others are kept.

## Not everything has days

A list of countries has no days. Set `partitioned=False` for it, and Phlo loads the whole list each time.

## Other ways to write rows

Updating by key suits most data. Two other choices:

| Setting | Use it for |
| --- | --- |
| `merge_strategy="merge"` | The default. Things that can change, such as orders and customers. |
| `merge_strategy="append"` | Things that happen once and never change, such as sensor readings. Loading a day twice stores it twice. |
| `merge_strategy="history"` | When you want to keep every version of a thing that changes. |

[Control how rows are written](../guides/control-how-rows-are-written.md) explains each one.

## Rows are checked before they are stored

Phlo collects all the rows first and checks them against the schema. Only then does it write them, all at once. If the source stops halfway, or a row does not fit, the table stays as it was.

## If something goes wrong

| You see | Likely cause |
| --- | --- |
| Rows appear twice | The key is not the same each time, or the asset uses `append`. |
| A day is missing | Its run failed, or never ran. Load it again with `--partition`. |
| Fewer rows than you expect | Two rows share a key, so one replaced the other. |

## More about the idea

[Full and incremental loads](../concepts/full-and-incremental-loads.md), [Retries without duplicates](../concepts/retries-without-duplicates.md) and [Late data](../concepts/late-data.md).

## Next

[Tables with Iceberg and Nessie](04-tables-with-iceberg-and-nessie.md) looks at where the rows went. To load from an API next, follow [Connect your first API](../guides/connect-your-first-api.md).
