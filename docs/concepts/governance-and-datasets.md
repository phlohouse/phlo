# Governance and datasets

When a few people share tables, questions come up. Who looks after this one? May I use it? Does it hold personal data? Governance is writing down the answers next to the code, so that people and tools can find them.

It is optional. A table works without any of it.

## What you can say about a table

You add these to a Python file in `workflows/`. They describe the table and do not change its data.

| Line | Says |
| --- | --- |
| `@phlo.contract` | Who owns the table, who uses it, and what they can expect, such as "never more than 24 hours old". |
| `@phlo.publish` | That the table is meant for others, and for whom. |
| `@phlo.access` | Which roles may read it, and which columns hold personal data. |
| `@phlo.observe` | How it is watched. |

[Govern a dataset](../guides/govern-a-dataset.md) shows a complete example. Observatory shows the answers on the table's page.

`@phlo.access` only describes who should have access. To actually hide columns or rows, use [access policies](../guides/secure-the-stack.md#limit-who-sees-which-data).

## Table or dataset

A **table** is stored data. A **Dataset**, with a capital D, is a table that somebody owns and offers to others. Every Dataset has a table. Most tables are not Datasets.

## The life of a Dataset

A table becomes a Dataset in two stages. First someone proposes it and someone else reviews it:

![First a table goes from claimed to review to promoted, or is rejected. Then it goes from draft to published to retired.](../images/life-of-a-dataset.svg)

`open` → `claimed` → `review` → `promoted` or `rejected`

Until it is promoted, its name starts with `candidate:`, for example `candidate:dlt_events`. Phlo promotes and publishes it only when it has an owner, something says how sensitive its data is, and the checks of its latest run passed.

Then its owner publishes it, and one day retires it:

`draft` → `published` → `retired`

You change the state with `phlo dataset transition`. Phlo records who did it and when.

## Contracts: promising a shape

A contract is a saved copy of a table's columns and types. Later you compare the table with it, to find out whether a change would break something for the people who use it:

```bash
uv run phlo contracts check --table raw.events --fail-on breaking
```

[When the data goes wrong](../learn/when-the-data-goes-wrong.md) has an example you can try, in which a new column appears in the source.

## Checking that nothing is missing

```bash
uv run phlo governance check
```

This lists published tables without an owner, and other gaps. It fails when something important is missing, so you can run it in CI.

## Related

- [Govern a dataset](../guides/govern-a-dataset.md)
- [Sign-in and permissions](../reference/auth-and-access.md) for roles and permissions
- [Expose data](../guides/expose-data.md) to let people and programs read a table
