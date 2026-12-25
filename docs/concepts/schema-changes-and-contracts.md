# Schema changes and contracts

A schema is the list of a table's columns and their types. It never stays the same. A source adds a field, or you rename a column. This page covers both directions: changes that come to you, and changes you make to others.

## Changes that come to you

The source sends a column that your table does not have. There are four sensible reactions:

![The source adds a column called gift. With freeze the run fails. With evolve the column is added. With discard_columns it is left out. With discard_rows the rows that have it are left out.](../images/new-column-choices.svg)

In Phlo you choose with one setting:

```python
@phlo.ingest.dlt(
    table_name="orders",
    unique_key="id",
    group="shop",
    validation_schema=OrdersSchema,
    on_schema_change="evolve",
)
def orders(partition_date: str): ...
```

If you choose nothing, the run fails and names the column. That is the careful choice: you find out on the first day, and not when someone asks why a field is missing. Choose `evolve` for sources that add fields often, when you want to keep them all.

Phlo never changes the type of an existing column by itself. If a number suddenly arrives as text, something is wrong, and it is better that you look.

### An example from the shop

The shop in the [course](../learn/index.md) starts to record whether an order came from its website or its app, and tells nobody. That night the load stops:

```text
Unexpected columns for raw.orders:
['channel']
```

In Observatory, **Home** says "The source has a new column, channel", with what you can do about it. The column is harmless, so you choose `evolve` and load the day again. Then you count the orders per channel:

```text
channel  orders
web      15
app      8
         337
```

The 337 older orders have no channel. Do not fill it with a guess such as `web`. When they were loaded nobody recorded it, and an empty value says exactly that.

[When the data goes wrong](../learn/when-the-data-goes-wrong.md#4-a-new-column) goes through it. In [Share it with others](../learn/share-it-with-others.md#2-promise-its-columns) you are on the other side: you make the promise, and Phlo refuses to build when you break it.

## Changes you make to others

Other people have built queries on your table.

| Change | What happens to them |
| --- | --- |
| Add a column | Nothing |
| Rename or remove one | Their query fails |
| Change a type | It fails, or gives another answer |
| Change the meaning, such as euros to cents | It gives a wrong answer without any error |

A **contract** is the list of columns that you promise to keep. Phlo saves it and compares each change with it:

![A saved contract with event_id, name and value compared with a change. The added column source is safe, the missing column name is a warning, and value from int to float is breaking.](../images/contract-check.svg)

```bash
uv run phlo contracts check --table raw.events --fail-on breaking
```

Run it on every pull request, and nobody can break the promise by accident.

A SQL model can carry its own contract: a file in `contracts/` for a phlo-transform model, or `contract: {enforced: true}` in a dbt model. Then the build itself fails when a promised column is missing. `GET /api/v1/contracts` and the agent tool `search_contracts` list both kinds.

## How to break a promise politely

Sometimes you have to. Then do it in steps, so that others can follow in their own time:

1. Add the new column and fill both.
2. Tell people, with a date.
3. Remove the old one when nobody reads it any more. [Lineage](lineage.md) shows which tables still do.

This is called *expand and contract*.

## What no tool can see

If `amount` changes from including tax to excluding it, the schema is the same and every number is different. Give it a new name, such as `amount_net`. Then everyone who used the old one notices.

## Related

- [Evolve a schema](../guides/evolve-a-schema.md) for the commands to add, rename and remove columns
- [Control how rows are written](../guides/control-how-rows-are-written.md#decide-what-happens-when-the-source-schema-changes)
- [Data products and ownership](data-products-and-ownership.md)
