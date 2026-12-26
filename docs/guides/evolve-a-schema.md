# Evolve a schema

When your data gains, loses or renames a column, two things have to change: the schema file in your project, and the table. You edit the schema file. Phlo shows how the table differs and changes it when you say so.

You need a project and a table. If the project has services, they have to run. This works for tables in Iceberg, DuckLake, ClickHouse and Delta, so on a lake, a puddle and a pond alike. The examples add and then rename a column of `raw.events`, whose schema is `EventsSchema` in `workflows/schemas/csv.py`. Put your own names in their place.

## Know which changes are safe

| Change | What Phlo does |
| --- | --- |
| Add a column that may be null | Adds it. Old rows read null. |
| Rename a column | Renames it and keeps the values, if you name both columns with `--rename`. |
| Accept nulls in a column | Changes the column. |
| Widen a number, such as 32-bit to 64-bit, or a decimal to more digits | Changes the type. |
| Drop a column | Warns, then drops it. Old values stay readable through earlier snapshots until those expire. ClickHouse has no snapshots, so there Phlo asks for approval. |
| Stop accepting nulls | Asks for approval. Refused while the column holds nulls. |
| Change to another type, such as number to text | Refused, also with approval. Add a new column instead. |
| Add a column that may not be null | Asks for approval. Refused while the table has rows, because they hold no value for it. |

A change applies completely or not at all. ClickHouse renames first and makes the other changes after that, so there a failure can leave only the renames.

On Delta, Phlo can add a column that may be null. It shows other changes but does not make them.

## 1. Edit the schema

Add the new column to your schema and let it be null, because the rows you already have hold no value for it:

```python
class EventsSchema(pa.DataFrameModel):
    """CSV demo event records."""

    event_id: str
    id: int
    name: str
    value: int
    source: str | None = pa.Field(nullable=True)
```

## 2. See what would change

```bash
uv run phlo migrate schema plan raw.events
```

```text
Migration Plan: raw.events
Classification: safe
Requires approval: No

┏━━━━━━━━┳━━━━━━━━┳━━━━━┳━━━━━━━━┳━━━━━━━━━━━━━━━━┓
┃ Field  ┃ Change ┃ Old ┃ New    ┃ Classification ┃
┡━━━━━━━━╇━━━━━━━━╇━━━━━╇━━━━━━━━╇━━━━━━━━━━━━━━━━┩
│ source │ add    │     │ string │ safe           │
└────────┴────────┴─────┴────────┴────────────────┘
```

Nothing has changed yet.

## 3. Apply it

```bash
uv run phlo migrate schema apply raw.events
uv run phlo materialize dlt_events --partition 2025-01-15
```

The first command changes the table. The run uses the edited schema, and proves that the two agree. `phlo tables inspect raw.events` now lists `source`.

## Rename a column

Rename the field in the schema, for example from `source` to `origin`. On its own, that looks to Phlo like one column dropped and another added, and the plan says so:

```text
│ origin │ add    │        │ string │ safe           │
│ source │ drop   │ string │        │ warning        │
```

Applied like that, the old values would be lost. Tell Phlo that it is a rename:

```bash
uv run phlo migrate schema plan raw.events --rename source=origin
```

```text
│ source │ rename │ source │ origin │ safe           │
```

Check that the plan says `rename`, then apply it with the same option:

```bash
uv run phlo migrate schema apply raw.events --rename source=origin
```

Models and dashboards that read the old name break at this moment, so change them in the same release. For a table with many consumers, add the new column, fill both for a while, and drop the old one later.

To keep the instruction in version control, write it to a file. Add your rename under `renames:`, then pass the file to `plan` and `apply` with `--migration-file`:

```bash
uv run phlo migrate schema scaffold-yaml raw.events --output migrations/events-rename.yaml
```

```yaml
renames:
  source: origin
```

## Change a type

Phlo changes a type only when every value stays the same:

| Table store | What can change |
| --- | --- |
| Iceberg | 32-bit to 64-bit, and a decimal to one with more digits and the same number of decimal places. |
| DuckLake, ClickHouse | The same, any whole number to a bigger type, a whole number of at most 32 bits to a 64-bit floating-point number, and a decimal to one with more decimal places and at least as many digits before the point. |
| Delta | Nothing. |

For any other change, add a column with the new type, fill it from the old one in the ingestion function or a dbt model, move the consumers across, and then drop the old column.

## Check changes in CI

`phlo schema diff` compares a schema with an earlier commit, without a running stack:

```bash
uv run phlo schema diff EventsSchema --old main
```

The output classifies the change as safe or breaking. Add `--json` to read that in a script.

When a script applies a migration, add `--non-interactive` to `phlo migrate schema apply`. It then fails, rather than waits, when a change needs approval. After a person has reviewed the plan, pass `--yes`.

## Let the source add columns

The steps above are for changes that you decide. When a source adds a column by itself, `on_schema_change` decides whether the run fails, accepts it, or ignores it. See [Control how rows are written](control-how-rows-are-written.md#decide-what-happens-when-the-source-schema-changes).

## Related

- [Schema changes and contracts](../concepts/schema-changes-and-contracts.md) explains why the two descriptions are kept apart.
- [Manage catalog branches and migrations](manage-catalog-branches-and-migrations.md) to try a change on a branch first.
- [Errors](troubleshoot-errors.md) for schema and table error codes.
