# Lineage

A number in a report looks wrong. Where does it come from? You want to change a table. What would break? Lineage answers both. It is the map of which data is made from which.

![Orders and refunds feed orders_clean, which is wrong. Because of it daily_revenue and customer_value are wrong too, and so are a sales chart, a finance export and a mailing list.](../images/lineage.svg)

## Two directions

- **Upstream** is everything a table is made from. Go this way to find the cause of a wrong number. Check each table on the way, and stop at the first one that is wrong.
- **Downstream** is everything made from a table. Go this way before you change something, or to find out who to warn.

## An example from the shop

One night, the shop in the [course](../learn/index.md) gets an item with a quantity of -1, and the load refuses it. Go downstream from that load, and you have the list of what cannot be built:

```text
dlt_order_items            failed
└── order_items            waits
    └── fct_sales          waits
        └── daily_sales    waits
            └── daily_sales_file
                           waits
```

The last one is the file for finance. That matters to somebody outside your team, so now you know whom to tell. You also know that the customer and product tables are fine, because they are not in the list.

Go upstream when it starts at the other end. Finance says that the revenue of 17 March is 42.00 too low. `daily_sales` reads `fct_sales`, which reads `orders` and `order_items`. The missing order is in the first of those two and not in the second. So the mistake is in how the items are loaded, and you did not have to read the rest of the project to find it.

Both happen in [When the data goes wrong](../learn/when-the-data-goes-wrong.md).

## Tables and columns

Lineage between tables tells you that `daily_revenue` uses `orders_clean`. Lineage between columns tells you that `revenue` comes from `amount`, and that nobody uses `discount`. The second answers "can I delete this column?".

## How Phlo does it

You do not draw the map. Phlo works it out from your code: `ref()` and `source()` in dbt, the tables that a Phlo Transform model reads, and `depends_on` in Python. So the map cannot be out of date.

In Observatory, **Data → Map** draws it. You do not have to set anything up. Here `order_items` has failed, and the map says who will notice:

![Observatory's map: order_items is built from dlt_order_items and feeds fct_sales. All three are in the domain Shop. If order_items broke, tables in Shop would show old numbers.](../images/observatory-map.png)

On a lake you can also ask in the terminal. That needs one more package, which records what each run reads and writes from then on:

```bash
uv add phlo-lineage
uv run phlo services restart
uv run phlo materialize --select "dlt_events+" --partition 2025-01-15
```

Then ask what a table is made from, and what depends on it:

```bash
uv run phlo lineage inspect event_summary
uv run phlo lineage impact dlt_events
```

[See what a table is built from](../guides/see-what-a-table-is-built-from.md) has the steps, also on a puddle, and says how to follow one column.

Phlo also uses the map itself: to build tables in the right order, to select `dlt_events+`, and to say in `phlo why` which tables a failure has stopped.

## What it does not see

The map ends where Phlo ends. A chart in Power BI or a spreadsheet that someone exports every Monday is not on it. Write down the ones that matter as `consumers` in a [contract](../guides/govern-a-dataset.md), so that you know who to tell.

## Related

- [Assets, partitions, and schedules](assets-partitions-and-schedules.md#what-depends-on-what) for upstream, downstream and the plus sign
- [Observability](observability.md)
- [Try a model change](../guides/try-a-model-change.md) to see which rows would differ in every table downstream
