# Write, audit, and publish

Normally a run writes to a table, and people who read the table see the new rows at once. If the rows are wrong, they see that too.

Write-audit-publish, often shortened to WAP, adds a step in between:

![A run writes to a private copy, called a branch. If the audit passes, the new rows appear in the real tables all at once. If it fails, people still read the old rows.](../images/write-audit-publish.svg)

1. **Write.** The run writes to a private copy of the tables. Nobody else sees it.
2. **Audit.** phlo runs your checks against that copy.
3. **Publish.** If the checks pass, the new data goes live: it appears in the real tables, all at once. If a check fails, the real tables stay as they were.

The copy is quick to make and uses little space, because it stores only what the run changes.

## What it changes

Take a night on which a shop's orders load well and the items in those orders do not, because one has a quantity of -1. Somebody opens the raw tables at 07:00:

| | `raw.orders` | `raw.order_items` |
| --- | --- | --- |
| Without write-audit-publish | Up to 17 March | Up to 16 March |
| With write-audit-publish | Up to 16 March | Up to 16 March |

In the first row, each table is right by itself and they do not fit together: 17 March has orders with nothing in them. In the second row, nothing of that night is visible. People see one day less, and the tables agree.

## When to use it

Use it when other people or programs rely on the data and wrong rows would cause trouble. It also helps when several tables must change together, because a run that writes five tables puts all five live at the same moment.

You may not need it for a project only you use. It has a cost: data appears up to a minute later, and a failed check needs someone to look at it.

It needs a catalogue with branches. A [lake](../guides/choose-your-stack.md#pick-a-stack), the biggest of phlo's three stacks, has such a catalogue, called Nessie. A puddle and a pond use DuckLake, which has no branches.

## Turn it on

It is off until you choose it. When the project's catalogue has branches, `phlo init` asks whether you want it. You can also answer in the command:

```bash
uvx --python 3.14 --from "phlo[puddle] @ git+https://github.com/phlohouse/phlo" phlo init shop --stack lake --wap
```

If you add such a catalogue later, `phlo services add` and `phlo doctor` tell you that you can turn it on.

In a project you already have, turn it on in `phlo.yaml`:

```yaml
wap:
  enabled: true
```

Then restart Dagster's code:

```bash
uv run phlo services restart --service dagster-code
```

Your pipelines stay the same. Schedules now use it too.

## Run something

```bash
uv run phlo run --select "+event_summary" --partition 2025-01-15 --wait
```

This loads `event_summary` and everything it reads, checks all of it, and puts it all live together. `--wait` makes the command wait until the data is live. Without it, the command returns earlier and phlo puts the data live in the background, usually within a minute.

Start runs with `phlo run`, a schedule or Observatory. A run that you start with Dagster's own **Materialize** button is refused, because it has no private copy to write to.

## Which checks keep data from going live

Every check that is *blocking* must pass. Schema checks and rules are blocking unless you say otherwise. A check that only warns is recorded, and the data still goes live. See [Choose whether a failure stops the run](../guides/add-quality-checks.md#choose-whether-a-failure-stops-the-run).

## When a run does not go live

```bash
uv run phlo wap list
uv run phlo why last-failed
```

Usually a check failed. Fix the data or the code, then run it again. You can delete its private copy, or leave it. phlo keeps it for a day, so that you can look at the rows, and then deletes it.

```bash
uv run phlo wap discard RUN_ID --reason "Bad extract, loading it again"
```

If two runs change the same table, the second waits for the first, so they never overwrite each other.

## Have a person approve first

You can also hold a run after its checks pass until someone says yes. Turn that on for one asset:

```python
@phlo.ingest.dlt(table_name="orders", unique_key="id", group="sales", approve=True)
def orders(partition_date: str): ...
```

Or for every run, in `phlo.yaml`:

```yaml
wap:
  enabled: true
  require_approval: true
```

Look at what is waiting, then decide. `phlo wap list` shows the value for `HASH`, which makes sure that you approve exactly the data you looked at:

```bash
uv run phlo wap list
uv run phlo wap approve RUN_ID --copy HASH --reason "Row counts match the source"
uv run phlo wap reject RUN_ID --reason "Duplicate customers in the extract"
```

You can do the same in Observatory, on **Checked first** under **Runs**. phlo keeps a record of who decided and why.

## See who put what live

Each time a run goes live, the catalogue records who started it, which schedule or person that was, and which tables it changed. Without write-audit-publish, the catalogue records only that a table changed.

## The word "publish"

*Write-audit-publish* is the name that data engineers use for this. Everywhere else, phlo says that a run *goes live*, and keeps the word *publish* for offering a table to others, as in [governance](governance-and-data-products.md). The two are separate: you can use either without the other.

## Related

- [Write, audit, publish: the rules](../reference/write-audit-publish.md) for selections, retries, environments and why a run can be held.
- [Add quality checks](../guides/add-quality-checks.md) to write the checks.
- [Manage catalogue branches](../guides/manage-catalog-branches-and-migrations.md) to use a branch by hand.
