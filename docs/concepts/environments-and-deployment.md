# Environments and deployment

People use your tables while you want to change the code that makes them. An environment is a place where the project runs. You work in one where a mistake hurts nobody, and move the change to the one that people use when you are sure.

![A change is tried on your machine, tested in CI and read by somebody, then put live as v12 with phlo deploy. Phlo deploy --back returns to v11.](../images/from-laptop-to-live.svg)

## Data makes this harder

A web site can be tested with ten made-up users. A change to a SQL model often looks fine with ten rows, and is wrong for one customer in ten thousand. So there are two questions, and you need an answer to both:

1. **Does the code work?** Tests answer this.
2. **What does it do to the real data?** Only the real data answers this.

## How Phlo does it

**On your machine,** change a model and try it. `phlo try` builds the model, and everything after it, on a private copy of the tables. Then it shows which rows would be different. The live tables are not touched.

```bash
uv run phlo try run event_summary
```

**In CI,** the checks that run on every pull request, test the code. No services are needed:

```bash
uv run phlo workflow check workflows/ingestion/
uv run phlo test
```

**Live,** give the version a name in git and deploy it:

```bash
git tag v12
uv run phlo deploy v12
```

`phlo deploy` first loads the new version in a separate copy. It lets running jobs finish, switches, and goes back by itself if the new version does not load. Every run is marked with the version it used, so you can see which code made a number.

## An example from the shop

Somebody at the shop from the [Learn course](../learn/index.md) wants to tidy up the orders and adds `where status = 'paid'` to the model. It is one line, and the SQL is correct. Then they try it on the real data:

```bash
uv run phlo try run orders
```

It says that 41 orders and 79 sales would disappear. The returned orders are gone from the table, and with them the only way to see how much is sent back. With ten made-up orders, all of them paid, nobody would have noticed.

Compare that with a change that adds a column, `channel`:

```text
Table            Rows before   Rows after   Added   Removed   Changed
silver.orders            360          360       0         0         0
gold.fct_sales           723          723       0         0         0

silver.orders: new column channel
```

One new column, and not one row that differs. That one can go live today.

## Going back

```bash
uv run phlo deploy --back
```

This brings back the old **code**. It does not bring back the old **data**. Rows that the bad version wrote are still there. The command lists the tables to look at, and you repair them by running those days again. If you want to stop bad rows before people see them, use [write-audit-publish](write-audit-publish.md).

## What must not differ

Most surprises come from differences between the two places. Keep the same in both:

- the versions of packages (`uv.lock` does this, so commit it)
- the settings in `phlo.yaml`.

And keep these apart: passwords, and the data itself. Each place generates its own [secrets](../guides/manage-secrets.md).

## Related

- [Put a version live, and go back](../guides/put-a-version-live.md)
- [Try a model change](../guides/try-a-model-change.md)
- [Test a project](../guides/test-a-project.md)
