# Data quality

A chart does not tell you that its data is wrong. It draws the wrong number just as neatly. So you have to look for mistakes yourself, and it is best to let a program do it on every load.

![Rows are checked before the write, for columns, types and allowed values. They are checked again after it, for doubles, gaps and freshness. A failure stops the run, sets bad rows aside or only warns.](../images/where-checks-run.svg)

## What can be wrong

| Question | An example of a check |
| --- | --- |
| Is it complete? | Every order has a customer. |
| Is it unique? | No order number appears twice. |
| Is it possible? | No amount is below zero. |
| Does it agree? | The total equals the total in the source. |
| Is it on time? | The newest order is less than a day old. |
| Is it normal? | There are about as many orders as on other days. |

## Three moments to check

1. **Before you deploy**, with made-up rows. This tests your code, and needs no data. See [Test a project](../guides/test-a-project.md).
2. **Before the write**, on each row. This keeps bad data out of the table.
3. **After the write**, on the whole table. Some mistakes only show here, such as a double across two loads.

## What should happen when a check fails

This choice matters more than the number of checks:

- **Stop.** Nobody should use this data. The table stays as it was. Better yesterday's number than a wrong one.
- **Set the bad rows aside.** Load the good ones, and keep the others in a table of their own to look at.
- **Warn.** Load it, and tell someone.

If every check stops the run, people start to switch checks off. If every check only warns, nobody reads the warnings. Stop for the few things that make the data useless.

## An example from the shop

These are four mistakes in the shop from the [Learn course](../learn/index.md), and the check that finds each one:

| What arrived | The check | What happened |
| --- | --- | --- |
| A payment of -52.00 | An amount is above zero | The load stopped. The other 21 rows were not saved either. |
| An item with a quantity of -1 | A quantity is above zero | The same: 1 of 44 rows was wrong, and the table stayed as it was. |
| A file with every payment twice | `payment_id` is unique | Nothing to repair. The second copy replaced the first. |
| A payment of 42.00 for an order without items | The payment and the items of an order agree | The report was not built. |

The last one is the interesting one. Every row was fine by itself: a good payment, a good order, all the types right. Only a check that compares *two tables* could see that something was missing. It is a query that returns the rows that should not exist:

```sql
select p.order_id, p.amount as paid, sum(i.amount) as ordered
from raw.payments as p
left join silver.order_items as i using (order_id)
group by 1, 2
having sum(i.amount) is distinct from p.amount
```

```text
order_id  paid  ordered
7799      42.0
```

If you have two sources that describe the same thing, such as sales and money, compare them. That finds mistakes that no check on a single column can see.

[When the data goes wrong](../learn/when-the-data-goes-wrong.md) causes all of these except the first, which is in [chapter 1](../learn/load-the-shop.md#4-keep-a-bad-row-out).

## How Phlo does it

| When | Write | A failure |
| --- | --- | --- |
| Before the write | `validation_schema=` for each row, `quality_checks=` for the batch | Stops the run. Set `strict_validation=False` to warn. |
| Before the write, keep the good rows | `rejected_rows={"max_percent": 5}` | Bad rows go to `<table>_rejected`. Above 5 percent, the run stops. |
| After the write | `@phlo.quality.rules` | Stops what comes next. Set `blocking=False` to warn. |

A check after the write comes too late for people who read the table at that moment. If that matters, use [write-audit-publish](write-audit-publish.md): it runs all checks on a private copy first.

[Add quality checks](../guides/add-quality-checks.md) builds each of these, and lets you watch one fail.

## Where to begin

Do not write fifty checks on the first day. For each table, add three: the key is never empty, the key is unique, and the data is fresh. Then add one each time something goes wrong, so that it cannot go wrong in the same way twice.

## Further reading

*Data Engineering Design Patterns* by Bartosz Konieczny has a chapter on data quality. *Fundamentals of Data Engineering* by Joe Reis and Matt Housley describes what else belongs to it.

## Related

- [Schema changes and contracts](schema-changes-and-contracts.md)
- [Freshness and service levels](freshness-and-service-levels.md)
- [Quality checks](../reference/quality-checks.md) for every rule
