# Incidents and debugging

Something will break. This page gives you an order to work in, and lets you practise on a failure that you cause yourself.

## Work in this order

1. **Find out what is affected.** Which table, which days, and who uses it?
2. **Find the cause** before you change anything.
3. **Limit the damage.** Tell the people who use the data. If wrong data is still being loaded, stop that.
4. **Fix it**, then load only what was affected.
5. **Check the data**, not only that the run is green.
6. **Write down** what happened and what would have caught it sooner.

The most common mistake is to change several things at once. If it then works, you do not know why, and if it does not, you have two problems.

![Five steps from an alert to a repair: something is wrong, what is wrong with phlo status, why with phlo why last-failed, what it did with phlo logs --run last, and then phlo materialize to run it again.](../images/from-alert-to-cause.svg)

## Practise

Break something. In `data/events.csv`, put a word where the number should be:

```text
id,name,value
1,alpha,10
2,beta,lots
```

Load a day:

```bash
uv run phlo materialize dlt_events --partition 2025-01-15
```

It fails. Ask why:

```bash
uv run phlo why last-failed
```

Read two parts of the answer. **Cause** says what was wrong. Here it names the column `value`, which should hold whole numbers. **Effect** says whether the table was changed. It was not, because the rows were checked first. So nobody has seen bad data, and there is no hurry.

If you need more, look at the whole run:

```bash
uv run phlo logs --run last-failed
```

If it worked before, compare it with the last run that did:

```bash
uv run phlo logs --run last-failed --diff
```

Now fix the file: put `20` back. Load the same day again, then look at the data:

```bash
uv run phlo materialize dlt_events --partition 2025-01-15
uv run phlo trino query "select event_id, value from iceberg.raw.events where event_id like '%2025-01-15'"
```

Observatory shows the same under **Runs**. Open a failed run to see what was wrong and what you can do. This one is from a small shop, where an order had a quantity of 0:

![A failed run in Observatory. It says that 1 of 41 rows has a quantity that is not above zero, that the table is unchanged, and what to do if the data is wrong or if it is right. Below are the three steps: read the source, check the rows, write the table.](../images/observatory-failed-run.png)

## Your data, your code or a service?

| The cause says | It is probably | Do this |
| --- | --- | --- |
| Validation failed | The data | Look at the row it names. Ask the source, or change the rule. |
| An error with a line in your file | Your code | Fix it, restart `dagster-code`, run again. |
| `Connection refused`, or a service was killed | A service | `uv run phlo services status` |
| An error from an API, such as 503 or 429 | The source | Wait and try again. 429 means you ask too often. |

## Is it safe to run again?

Usually yes. Rows are matched on their key, so loading a day twice does not double it. The exception is an asset with `merge_strategy="append"`. [Recover a failed run](../guides/recover-a-failed-run.md) explains how to tell.

## Afterwards

Write a few lines while you still remember: what people noticed, what caused it, how you fixed it. Then ask what would have shown it earlier. Often that is one more check or an alert. Ask what went wrong, not who.

## More about the idea

[Observability](../concepts/observability.md) and [Backups and recovery](../concepts/backups-and-recovery.md).

## Next

[Performance and cost](11-performance-and-cost.md) is about a system that works but is slow. Keep [Monitor and debug](../guides/monitor-and-debug.md) at hand for real problems.
