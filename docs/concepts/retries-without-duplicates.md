# Retries without duplicates

Loads fail. The network drops, a server restarts, someone presses the button twice. You want to be able to run a load again without first working out how far it got. A step that gives the same result however often you run it is called *idempotent*.

![The first try writes orders 1 and 2 and then fails. If the second try adds every row, orders 1 and 2 are counted twice. If it matches on the key, each order is there once.](../images/load-twice-safely.svg)

## An example from the shop

On 3 March the shop in the [Learn course](../learn/index.md) receives 17 payments, together 609.50. The load runs, and then somebody runs it again because they are not sure that it worked.

| The load says | Payments in the table | Total |
| --- | --- | --- |
| "Add these 17 rows" | 34 | 1,219.00 |
| "These are the payments with these 17 numbers" | 17 | 609.50 |

The first result looks like a good day. No error appears anywhere, and that is what makes it dangerous.

The second load uses `payment_id`. When a payment arrives with a number that is already there, it takes the place of the old one. The same line also helps when the payment company sends every row twice in one file, and when it sends a corrected amount a day later.

[Load the shop's data](../learn/load-the-shop.md#3-load-it-again) lets you try it.

## What makes a step safe to repeat

| Step | Safe to repeat? |
| --- | --- |
| Add these rows | No. They are there twice. |
| Set order 1 to 20.00 | Yes |
| Replace all rows of 15 January | Yes |
| Build the table again from the raw rows | Yes |
| Add 20.00 to the total | No |
| Send an email | No |

The pattern is that you say what the result should be, and not what to add to it.

Two more things help:

- **A key.** Something that identifies each row and never changes, such as an order number.
- **The date as input.** A load that asks for "yesterday" gives something else tomorrow. A load that is told `2025-01-15` does not.

## How Phlo does it

`unique_key` is required on every ingestion asset. By default, a row with a key that is already there replaces the old row, and other rows are added. The write is [one commit](transactions-and-concurrent-writes.md), so a run that fails halfway leaves nothing behind.

```bash
uv run phlo materialize dlt_events --partition 2025-01-15
uv run phlo materialize dlt_events --partition 2025-01-15
uv run phlo query "SELECT count(*) FROM raw.events"
```

The count is the same after the second run as after the first.

| `merge_strategy` | Loading the same rows again |
| --- | --- |
| `merge` (the default) | Updates them |
| `replace` | Replaces the whole table with the same rows |
| `history` | Skips versions that it already has |
| `append` | Stores them twice. Use it only when rows have no key. |

SQL models are built again from their sources, so they are safe too. Exports go to the same place and replace the earlier set.

## Automatic retries

Phlo tries again by itself when the cause is probably temporary: a timeout, a refused connection, an error from the server at the other end. It does not try again when the same input would fail in the same way, such as a row that breaks the schema. Set `max_retries` and `retry_delay_seconds` to change how often.

## Further reading

*Data Engineering Design Patterns* by Bartosz Konieczny has a chapter on idempotency, with several ways to reach it.

## Related

- [Recover a failed run](../guides/recover-a-failed-run.md) shows how to tell whether a run is safe to repeat
- [Control how rows are written](../guides/control-how-rows-are-written.md)
