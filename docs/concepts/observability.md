# Observability

Monitoring tells you that something is wrong. Observability is being able to find out why, also when nobody thought of this problem before. For data you need both for two things: the programs that run, and the data they make.

![Five steps from an alert to a repair: something is wrong, what is wrong with phlo status, why with phlo why last-failed, what it did with phlo logs --run last, and then phlo materialize to run it again.](../images/from-alert-to-cause.svg)

## What to watch

| Watch | Question | Example of trouble |
| --- | --- | --- |
| Runs | Did it work, and how long did it take? | A load that takes twice as long as last week |
| Data | Is it fresh, and about the usual size? | A load that succeeds with 12 rows instead of 1,200 |
| Services | Are the programs up? | The query engine was restarted for lack of memory |

The middle one is what makes data different. All programs can be fine while the data is not.

## An example from the shop

On 19 March, all the loads of the shop in the [course](../learn/index.md) worked, all its services are up, and its tables are fresh. One sale is missing.

This is how you find it:

1. **Something is wrong.** One check failed: a payment does not agree with its order.
2. **What?** The check is a query, and Phlo shows the row that it found: order 7799. 42.00 was paid, and the order has no items.
3. **Why?** Look at the order. It was placed on 17 March and arrived on 19 March, from a phone without a signal.
4. **So?** The orders are loaded by the day they *changed*, and the items by the day they were *placed*. The 17th had been loaded already, so nobody looked for its items again.

Nobody had thought of late orders before, so there was no alarm for them. But every order was kept with both of its times, and the answer could be found by asking. That is the difference between monitoring and observability.

## How Phlo does it

Every run records its stages, how long each took, how many rows it wrote, which checks ran, and the version of the code. You do not have to add anything.

Phlo learns from earlier runs what is normal. `phlo logs` without anything else shows what is running now, and what is not as usual:

```bash
uv run phlo logs
```

To follow a problem from the alert to its cause:

```bash
uv run phlo status
uv run phlo why last-failed
uv run phlo logs --run last
```

Observatory shows the same. **Home** says whether you need to do anything. It groups failures by cause, because twenty red tables are often one problem. This is Home for a small shop on a phone, after one item was sold with a quantity of -1:

![Observatory's Home page. One problem needs someone: 1 of 44 rows failed a check, and 5 tables in 3 teams are behind. Below are the tables behind for each team, a table without an owner, and the loads that come next.](../images/observatory-home.png)

Pick the problem to see what was wrong, whether your tables changed, and what you can do. On a wide screen this opens beside the list:

![A problem in Observatory. 1 of 44 rows has a quantity that is not above zero, so nothing was written and the 5 tables show what they last loaded. It says what to do if the data is wrong or if it is right, and shows the lines of the log around the failure.](../images/observatory-failed-run.png)

## Alerts that people read

- **Send a message only when someone should act.** Everything else belongs on a page that you look at.
- **One message for one problem**, not one for each table it stopped.
- **Say what to do next.** A name and an error are not enough at night.
- **Watch from outside too.** If the server itself stops, it cannot send you a message. A [heartbeat](../guides/run-in-production.md#6-hear-about-problems) covers that.

[Send alerts](../guides/send-alerts.md) shows how to send them to Slack, email or PagerDuty.

## After it is fixed

Ask one question: what would have shown this earlier? Often the answer is a [check](data-quality.md) you can add in five minutes.

## Related

- [Monitor and debug](../guides/monitor-and-debug.md)
- [When the data goes wrong](../learn/when-the-data-goes-wrong.md) walks through five real failures
- [Add observability](../guides/add-observability.md) for dashboards and long-term logs
