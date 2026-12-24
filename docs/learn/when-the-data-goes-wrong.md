# When the data goes wrong

Until now the shop behaved. Real sources do not: rows make no sense, files are late, and people change things without telling you. In this chapter you break the shop in five ways, find out what happened each time, and repair it. One of the five needs nothing from you, and another is a mistake in your own code that has been there since chapter 1.

You cause the first four problems with `shop.py`, the script that makes up the shop's data. `trade` makes a day of orders, as before. `trouble` then damages that day in one way. You load the day yourself, so that you do not have to wait until tomorrow morning. If Observatory is running, leave it on.

## 1. A row that makes no sense, and a file that is not there

Two things go wrong on the same night. A clerk types a quantity of -1, and the payment company's file does not arrive:

```bash
uv run python shop.py trade 2025-03-17
uv run python shop.py trouble bad-item 2025-03-17
uv run python shop.py trouble missing-payments 2025-03-17
uv run phlo materialize --select "*" --partition 2025-03-17
```

The run ends like this:

```text
Did not materialize *
  dlt_order_items: PanderaContractValidationError: Pandera contract validation failed: 1 of 44 rows failed: quantity fails greater_than(0) (1) (not retried: the same input fails the same way on every attempt)
  dlt_payments: FileNotFoundError: [Errno 2] No such file or directory: 'source/payments/2025-03-17.csv' (not retried: the same input fails the same way on every attempt)
  More: phlo logs --run 6fc7d0df
```

Both messages say what is wrong and where. The first comes from the line `quantity: int = pa.Field(gt=0)` that you wrote in chapter 1.

### See how far it got

Before you repair anything, find out what is affected:

```bash
uv run phlo status
```

```text
ASSET            STATE        FINISHED             RUN
dim_customers    success      2026-12-23 15:19:44  6fc7d0df
dim_products     success      2026-12-23 15:19:43  6fc7d0df
dlt_customers    success      2026-12-23 15:19:42  6fc7d0df
dlt_order_items  failed       2026-12-23 15:19:41  6fc7d0df
dlt_orders       success      2026-12-23 15:19:41  6fc7d0df
dlt_payments     failed       2026-12-23 15:19:33  6fc7d0df
dlt_products     success      2026-12-23 15:19:41  6fc7d0df
fct_sales        skipped      2026-12-23 15:19:44  6fc7d0df
order_items      skipped      2026-12-23 15:19:41  6fc7d0df
orders           success      2026-12-23 15:19:44  6fc7d0df
```

Two failed, and two were *skipped*. Phlo did not build `order_items` and `fct_sales`, because what they need was not there. So ask what people see who look at the report now:

```bash
uv run phlo duckdb query "select max(ordered_on) as last_day from gold.fct_sales where ordered_on < '2025-04-01'"
```

```text
last_day
2025-03-16
```

![Two of the loads fail. The silver table order_items and the gold table fct_sales are not started, so the report is still complete and right up to 16 March.](../images/a-day-that-failed.svg)

The report is a day old, and every number in it is right. That is the best result you can have on a bad night. The alternative is a report that includes 17 March without the items that failed. It would look normal, and nobody would know that it is wrong.

### See what is known about one failure

`phlo why` puts together what Phlo recorded about one asset:

```bash
uv run phlo why dlt_order_items
```

```text
dlt_order_items has failed since 2026-12-23 15:19 (1 attempt in the last run, 1 run).

  Cause     NonRetryableRunError: PanderaContractValidationError: Pandera contract validation failed: 1 of 44 rows failed: quantity fails greater_than(0) (1) (not retried: the same input fails the same way on every attempt)
  Probably  the code is 0a004a6e71 with uncommitted changes, and the last good run was on 0a004a6e71
  Not       as in the last good run: dlt_order_items > extract ok
  Effect    dlt_order_items: no table commit was recorded in this run
```

`Cause` is what the run recorded. `Probably` is a guess: something in the project changed since the last good run. Here the guess is wrong, because you only changed the times in chapter 3, and the cause already says enough. On another day the guess is the answer.

The line `Effect` answers the question you should always ask: was half of it saved? It was not. The other 43 rows are not in the table either. A day is saved whole or not at all.

### Repair it where it broke

It is tempting to leave out rows with a bad quantity, or to turn -1 into 1. Do neither. You do not know what the clerk meant, and a load that quietly drops rows hides the next problem as well. The shop has to correct its own row, and the payment company has to send its file. So write to them.

Here, `shop.py` does what they would do. It corrects the quantity and delivers the missing file:

```bash
uv run python shop.py repair
```

```text
Repaired 1 items, and 1 payment files arrived.
```

Now load the same day again:

```bash
uv run phlo materialize --select "*" --partition 2025-03-17
```

It ends with `Successfully materialized *`. You did not have to clean up first or remember which tables were done. Everything ran again, and what was already right came out the same. That is what loading without duplicates is for.

## 2. A file with everything twice

The payment company has fixed its problem a little too well. The next file holds every payment twice:

```bash
uv run python shop.py trade 2025-03-18
uv run python shop.py trouble sent-twice 2025-03-18
uv run phlo materialize --select "*" --partition 2025-03-18
```

Nothing fails. Count the payments of that day:

```bash
uv run phlo duckdb query "select count(*) as payments, count(distinct payment_id) as different from raw.payments where paid_at like '2025-03-18%'"
```

```text
payments  different
19        19
```

Each is there once, because `unique_key="payment_id"` says that two rows with the same id are the same payment. If you had only added rows to the table, the payments of that day would be doubled. This problem was solved before it happened, by one line in chapter 1.

## 3. An order that arrives two days late

On Monday 17 March, a customer orders a kettle on a phone without a signal. The phone sends the order on Wednesday:

```bash
uv run python shop.py trade 2025-03-19
uv run python shop.py trouble late-order 2025-03-19
uv run phlo materialize --select "*" --partition 2025-03-19
```

```text
Did not materialize *
  order_items: order_items: payments_match_orders failed (test returned 1 row(s))
```

This one is different. Every row was fine and every load worked. The check that you wrote in chapter 2 failed: a payment does not agree with its order. The file `tests/payments_match_orders.sql` holds a query, so run that query to see which:

```bash
uv run phlo duckdb query "
select p.order_id, p.amount as paid, sum(i.amount) as ordered
from raw.payments p left join silver.order_items i using (order_id)
group by 1, 2 having sum(i.amount) is distinct from p.amount"
```

```text
order_id  paid  ordered
7799      42.0
```

Somebody paid 42.00 for order 7799, and that order has no items. Is the order itself there?

```bash
uv run phlo duckdb query "select order_id, status, ordered_at, updated_at from raw.orders where order_id = 7799"
uv run phlo duckdb query "select count(*) as items from raw.order_items where order_id = 7799"
```

```text
order_id  status  ordered_at           updated_at
7799      paid    2025-03-17T16:20:00  2025-03-19T09:05:00
items
0
```

The order is there and its items are not. Now look at the two times. It was *placed* on the 17th and reached the database on the 19th. The `orders` load asks what *changed* on the 19th and finds it. The `order_items` load asks what was *placed* on the 19th and does not. The 17th was loaded two days ago, and nobody will look at it again.

So the data is right and your code is wrong. It worked for more than two weeks because nothing had come late yet. Change `order_items` in `workflows/ingestion/shop.py` to:

```python
@phlo.ingest.dlt(
    table_name="order_items",
    unique_key="item_id",
    validation_schema=OrderItem,
    group="shop",
    owner="Sales",
    cron="0 6 * * *",
)
def order_items(partition_date: str):
    """What was in the orders that were placed or changed on one day."""
    query = """
        select order_items.*
        from order_items join orders using (order_id)
        where date(orders.updated_at) = ?
    """
    return ask_shop(query, partition_date)
```

Only the word after `date(orders.` is different, and the text that explains it. Load the day again, and look for the order:

```bash
uv run phlo materialize --select "*" --partition 2025-03-19
uv run phlo duckdb query "select ordered_on, order_id, amount from gold.fct_sales where order_id = 7799"
```

```text
ordered_on  order_id  amount
2025-03-17  7799      42.00
```

The kettle counts on the 17th, the day it was sold, so the revenue of that day went up by 42.00 two days later. That is right, but it can surprise people. Tell those who use the report that the last few days can still change.

Without the check, you would not have known. No load failed, and 42.00 is too little to notice in a chart. [Late data](../concepts/late-data.md) has other ways to deal with this.

## 4. A new column

On Thursday the shop starts to record whether an order came from the website or from its app. The developers are pleased, and they forget to tell you:

```bash
uv run python shop.py trade 2025-03-20
uv run python shop.py trouble new-column 2025-03-20
uv run phlo materialize --select "*" --partition 2025-03-20
```

```text
Did not materialize *
  dlt_orders: ValueError: Unexpected columns for raw.orders: ['channel']; use schema_policy='additive' or explicitly opt into 'drop_extra' (not retried: the same input fails the same way on every attempt)
```

Phlo could have added the column by itself. It stops, because it cannot know what the column is. The next one may hold telephone numbers, and then you want to decide before it is in five tables. You have three choices:

- **Keep it.** The table gets the column.
- **Leave it out**, with `on_schema_change="discard_columns"`. The load works again and the column is ignored.
- **Keep stopping**, and talk to the shop first.

This column is harmless and useful, so keep it. Change `orders` in `workflows/ingestion/shop.py` to:

```python
@phlo.ingest.dlt(
    table_name="orders",
    unique_key="order_id",
    validation_schema=Order,
    group="shop",
    owner="Sales",
    cron="0 6 * * *",
    freshness_hours=(26, 48),
    on_schema_change="evolve",
)
def orders(partition_date: str):
    """Orders that were placed or changed on one day."""
    return ask_shop("select * from orders where date(updated_at) = ?", partition_date)
```

Then say what the column holds. Change `Order` in `workflows/ingestion/shop.py` to:

```python
class Order(pa.DataFrameModel):
    order_id: int
    customer_id: str
    status: str = pa.Field(isin=["paid", "returned"])
    ordered_at: str
    updated_at: str
    channel: str | None = pa.Field(nullable=True)
```

Load the day again, and count:

```bash
uv run phlo materialize --select "*" --partition 2025-03-20
uv run phlo duckdb query "select channel, count(*) as orders from raw.orders group by channel"
```

```text
channel  orders
web      15
app      8
         337
```

Your numbers are a little different, here and in the rest of this chapter. In chapter 3 you also made and loaded the orders of your own yesterday, and those are not the same as ours.

The orders that were loaded before have no channel. That is what `nullable=True` allows. The empty value is honest: when they were loaded, nobody recorded it.

`evolve` also accepts the next new column, without asking. That is fine for a source you trust. For one that holds personal data, leave it out and make each change yourself.

## 5. A change of your own

The fifth problem is the most common one, and it is you. You want `channel` in your silver table, and `fct_sales` is built from that table. How do you know that you do not break it?

Change `transforms/silver/orders.sql` to:

```sql
-- @key order_id
-- @owner Sales
select
    order_id,
    customer_id,
    status,
    channel,
    cast(ordered_at as timestamp) as ordered_at,
    cast(ordered_at as date) as ordered_on
from raw.orders
```

Do not build it yet. *Try* it:

```bash
uv run phlo try run orders
```

```text
Trying orders and 1 model downstream
Live tables are not changed by this run.

  orders      ok   0.1s
  fct_sales   ok   0.1s

Compared with live

  Table            Rows before   Rows after   Added   Removed   Changed
  silver.orders            360          360       0         0         0
  gold.fct_sales           723          723       0         0         0

  silver.orders: new column channel
```

Your numbers are a little different again, but the three columns on the right say the same. Phlo built both tables in a separate place and compared them with the real ones. There is one new column, and not one row is different. That is exactly what you meant to do. If you had removed `ordered_on` as well, you would have read ``gold.fct_sales: unknown column `o.ordered_on` `` here, and not in a message at 06:00.

Now build it:

```bash
uv run phlo materialize orders
```

Try to break something as well. Add `where status = 'paid'` to the end of the file, run `phlo try run orders` again, and it says how many rows would disappear: 41 orders and 79 sales in our case. Then take the line out.

## Look back in Observatory

If Observatory is running, open **Runs** and choose **Failed**:

![Observatory's list of runs. 24 runs in the last 24 hours, of which 4 failed. Each has a line with its tables, when it ran and how long it took.](../images/learn-runs.png)

Pick a run to read why it failed and what to do. **Any reason** lists the reasons, and shows only the runs that failed for the one you choose.

What still needs you is on **Home**, with one line for each reason. That helps on a morning when thirty tables fail because one password expired: you see one line, and not thirty.

## What to do the next time

These five are typical. When a run fails, ask the same questions in the same order:

1. **What do people see now?** `phlo status` shows what failed and what was skipped. If the report is old but right, there is no hurry. Tell people, and take your time.
2. **What exactly is wrong?** Read the message, then look at the rows. `phlo why` tells you what is different from the last good run.
3. **Is it the source or my code?** If the source is wrong, it is repaired there. If your code is wrong, change it, and use `phlo try` when it is a model.
4. **Run the day again.** Nothing needs cleaning up first.
5. **Would I have noticed?** The late order was found because of a check. When somebody else finds a wrong number before you do, add the check that would have found it.

The last one matters most. Phlo finds only what you told it to look for. Each problem that you turn into a check is one that nobody has to find twice.

## What you have now

You started with an empty folder. Now there is a small project that:

- loads five tables from two systems, every day, without duplicates
- refuses rows that make no sense, and hides email addresses
- keeps the city where each customer lived at the time of an order
- has one definition of revenue, compared with what was really paid
- keeps its report right when a night goes wrong, and tells you about it

It does all this on your own computer. The last step is to move it to a machine that is always on.

**Next:** [Put it on a server](put-it-on-a-server.md)

## Go further

- [Load your own data](../guides/ingest-data.md) in place of the shop's
- [Work out what went wrong](../guides/monitor-and-debug.md), with more commands to look into a failure
