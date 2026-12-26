# Load records by when they changed

Some sources can answer "which records changed between these two times?". If yours can, each run only has to fetch what changed, and records that arrive late are still picked up. You name the timestamp column, and Phlo works out the start and end time of each run.

## Before you start

- You have a project with its services running. On a puddle or a pond, [two commands differ](index.md#about-the-examples).
- Each record in the source has a timestamp that includes a time zone, and an id that never changes. Phlo uses the id to update a row instead of adding it twice.

## 1. Add a source to practise on

Save this as `data/orders.csv`. Look at the times: order 102 changed half an hour before midnight, and order 103 exactly at midnight.

```csv
id,updated_at,amount
101,2025-01-14T09:30:00+00:00,20
102,2025-01-14T23:30:00+00:00,35
103,2025-01-15T00:00:00+00:00,15
```

Describe the rows in `workflows/schemas/orders.py`. `PhloSchema` stores a `datetime` as a UTC timestamp:

```python
from datetime import datetime

from phlo_pandera.schemas import PhloSchema


class OrdersSchema(PhloSchema):
    id: int
    updated_at: datetime
    amount: int
```

## 2. Load one interval at a time

Save this as `workflows/ingestion/orders.py`:

```python
from datetime import timedelta

import dlt
import pandas as pd
import phlo
from phlo.capabilities import DataInterval

from workflows.schemas.orders import OrdersSchema


@phlo.ingest.dlt(
    table_name="orders",
    unique_key="id",
    group="shop",
    validation_schema=OrdersSchema,
    interval_column="updated_at",
    interval_lookback=timedelta(hours=2),
)
def orders(data_interval: DataInterval):
    rows = pd.read_csv("data/orders.csv", parse_dates=["updated_at"])
    wanted = rows[
        (rows["updated_at"] >= data_interval.start) & (rows["updated_at"] < data_interval.end)
    ]
    print(f"{data_interval.start} to {data_interval.end}: {len(wanted)} rows")
    return dlt.resource(wanted.to_dict(orient="records"), name="orders")
```

- `interval_column` turns this on. The function then takes `data_interval` where other sources take `partition_date`.
- `interval_lookback` starts each run a little early, to catch records that arrived after the last run.
- The start is included and the end is not, so use `>=` and `<`. A record exactly on the boundary belongs to one run only.

Against a real source, put both times in the request: `?updated_from=...&updated_to=...` for an API, or a `WHERE` clause for a database. Phlo also drops rows outside the interval, but only after the source has sent them, so a source that ignores the times still transfers its whole history every run.

## 3. Run two days

```bash
uv run phlo materialize dlt_orders --partition 2025-01-14
uv run phlo materialize dlt_orders --partition 2025-01-15
```

The output shows each interval, two hours longer than the day because of the lookback:

```text
2025-01-13 22:00:00+00:00 to 2025-01-15 00:00:00+00:00: 2 rows
2025-01-14 22:00:00+00:00 to 2025-01-16 00:00:00+00:00: 2 rows
```

Order 102 was loaded twice and stored once, because rows merge on `id`:

```bash
uv run phlo trino query "SELECT id, updated_at FROM iceberg.raw.orders ORDER BY id"
```

```text
id,updated_at
101,2025-01-14 09:30:00.000000 UTC
102,2025-01-14 23:30:00.000000 UTC
103,2025-01-15 00:00:00.000000 UTC
```

## 4. Watch a late record arrive

Add an order that belongs to the 14th but reaches the source only now:

```csv
104,2025-01-14T22:30:00+00:00,50
```

Run the 15th again. Its interval starts at 22:00 on the 14th, so the order is picked up:

```bash
uv run phlo materialize dlt_orders --partition 2025-01-15
```

Choose a lookback longer than your source is usually late. Records that arrive later than that need the older day to be run again:

```bash
uv run phlo backfill dlt_orders --start-date 2025-01-01 --end-date 2025-01-14
```

## Load an exact interval, without the lookback

You rarely need this. The lookback only makes a run read a few rows it already has. To switch it off for one run, set the tag `phlo/interval_mode=replay` when you start the run in Dagster. Backfills started from the Dagster UI do this for you.

## What to know

- **It only works with the default way of writing rows**, which updates a row that has the same id. `merge_strategy="append"` and `"history"` are refused.
- **Return one dlt resource**, not a list or a source with several resources.
- **Days follow the project's time zone.** That is UTC until you [choose another](../concepts/assets-partitions-and-schedules.md#time-zone). With one that changes its clocks, a day in spring has 23 hours and one in autumn 25. The interval you receive is always in UTC.
- **A failed run is safe to repeat.** No position is stored between runs, so nothing can be skipped: the interval comes from the partition each time.
- **The interval does not decide how the table is stored.** Use `partition_spec` for that. See [Control how rows are written](control-how-rows-are-written.md).

With `partitioned=False` there is no day to take the interval from, so the run fails before it calls your function.

## Related

- [`phlo.ingest.dlt` reference](../reference/python-api.md) for every argument.
- [Write a load in Python](ingest-data.md) for loading by date.
- [Assets, partitions, and schedules](../concepts/assets-partitions-and-schedules.md)
- [`examples/data_intervals.py`](https://github.com/phlohouse/phlo/blob/main/examples/data_intervals.py) runs the same steps across a daylight saving change. It needs a [lake](choose-your-stack.md#pick-a-stack) with its services running.
