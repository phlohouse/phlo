# Schema evolution and contracts

Your table has columns that other people use in queries and charts. Then you need to change one. This page is about doing that without a surprise for them.

## Safe and breaking changes

| Change | Effect on someone's query |
| --- | --- |
| Add a column | Usually none. It ignores the new one. |
| Remove or rename a column | It fails. |
| Change a type | It may fail, or give a different answer without any error. |
| Change what a value means, such as euros to cents | It still runs, and the answer is wrong. |

Phlo can find the first three for you. It cannot see the last, so tell people yourself.

## A contract is a promise

A *contract* is a saved copy of the columns and types that people can count on. When you change something, Phlo compares the new version with the saved one and says whether the change is safe.

![A saved contract with event_id, name and value compared with a change. The added column source is safe, the missing column name is a warning, and value from int to float is breaking.](../images/contract-check.svg)

## Try it

A schema is the list of a table's columns and their types. Compare the one in your code with the table. Nothing has changed yet, so they match:

```bash
uv run phlo migrate schema diff raw.events
```

```text
No schema changes detected for raw.events
```

Now save what the table looks like today. This is the contract. The first command writes it to a file that you can keep in git, and the second stores it so that Phlo can compare it later:

```bash
uv run phlo migrate schema export-contract raw.events --output contracts/events.json
uv run phlo contracts snapshot --table raw.events --schema-file contracts/events.json
```

Now make a change that looks harmless. In `workflows/schemas/csv.py`, change `value: int` to `value: float`, then look again:

```bash
uv run phlo migrate schema diff raw.events
```

```text
Classification: breaking
Requires approval: Yes

  Field   Change        Old     New       Classification
  value   narrow_type   int64   float64   breaking
```

Why breaking? A `float64` (a number with decimals) cannot hold every large whole number exactly, so someone who compares or groups by `value` could get other results. You have not changed the table yet, so now is the time to ask the people who use it.

Store the new version and compare it with the one before:

```bash
uv run phlo migrate schema export-contract raw.events --output contracts/events.json --force
uv run phlo contracts snapshot --table raw.events --schema-file contracts/events.json
uv run phlo contracts check --table raw.events --fail-on breaking
```

The check fails. Run it in CI, the checks that run on each pull request, and nobody can merge such a change by accident. Change the field back to `int` before you go on.

## How to make a breaking change

Do it in steps, so that nobody has to change at the same moment as you:

1. Add the new column next to the old one, and fill both.
2. Tell the people who use the table. Give them a date.
3. When nobody uses the old column any more, remove it.

[Evolve a schema](../guides/evolve-a-schema.md) shows the commands for adding, renaming and removing columns.

## If something goes wrong

| You see | Do this |
| --- | --- |
| A run fails because a column does not match | The schema in your code and the table differ. `uv run phlo migrate schema diff raw.events` shows how. |
| The source sends a column you do not know | [Decide what happens](../guides/control-how-rows-are-written.md#decide-what-happens-when-the-source-schema-changes) with `on_schema_change`. |

## More about the idea

[Schema changes and contracts](../concepts/schema-changes-and-contracts.md) and [Data products and ownership](../concepts/data-products-and-ownership.md).

## Next

[Observability](09-observability.md) shows how to see what is going on.
