# Try changes on a branch, and import old data

Two tools for changing tables with care. A **branch** is a second version of the whole catalogue: you change tables on it, look at the result, then merge it or throw it away. A **data migration** loads an old file into a table from a written-down spec, so the import can be reviewed and repeated.

To change a table's columns, use [Evolve a schema](evolve-a-schema.md) instead.

## Try a change on a branch

This needs the Nessie catalogue, which the default stack uses. A new branch copies no data. It starts as another name for the same tables, and stores only what you change.

![The branches main and dev share file A. After two rows are deleted on dev, its table uses file C in place of file B, while main still has all six rows.](../images/branch-of-a-table.svg)

### 1. Create the branch

Create a small table on `main` first, so there is something to drop later:

```bash
uv run phlo trino --catalog iceberg --execute "create table raw.watering as select 1 as id"
uv run phlo branch create dev
```

The `iceberg_dev` catalogue in Trino always reads and writes the branch called `dev`; `iceberg` reads and writes `main`. For a branch with another name, use the tools that take a branch themselves, such as `phlo tables list --ref <branch>`.

To start from the tables as they were earlier, name a commit after `main`. The history of a table lists its commits:

```bash
uv run phlo tables history raw.events
uv run phlo branch create dev --from main@d765dd89
```

If `dev` already exists, `phlo branch list` shows it. Delete it first for a clean start: `phlo branch delete dev`.

### 2. Change tables on it

```bash
uv run phlo trino --catalog iceberg_dev --execute \
  "create table raw.targets as select 1 as id, 'alpha' as name, 12 as target"
uv run phlo trino --catalog iceberg_dev --execute "drop table raw.watering"
```

Nothing on `main` has changed. Anyone who reads `raw.watering` there still finds it.

### 3. See what a merge would do

```bash
uv run phlo branch merge dev --dry-run
```

```text
Changes dev brings to main
┏━━━━━━━━━┳━━━━━━━━━━━━━━┓
┃ Tables  ┃ Table Name   ┃
┡━━━━━━━━━╇━━━━━━━━━━━━━━┩
│ New     │ raw.targets  │
│ Dropped │ raw.watering │
└─────────┴──────────────┘
Nothing was merged (--dry-run)
```

The list holds what changed on `dev` since you created it. `phlo branch diff dev` compares the two branches as they are now, so it also lists tables that changed on `main` in the meantime.

### 4. Merge it, or throw it away

```bash
uv run phlo branch merge dev
```

All of the branch's changes appear on `main` in one step, and the branch is deleted. Add `--no-delete-source` to keep it. To drop the changes instead:

```bash
uv run phlo branch delete dev
```

This deletes every change that was made only on the branch. It asks first; `--yes` skips the question in a script.

### When a table changed on both branches

```text
Error: these branches cannot be merged

Changed on both: raw.targets
```

The catalogue merges whole tables, not rows, so it does not choose between two versions of one. Nothing has been merged. Create a new branch from `main` and make the change there again.

Scheduled runs keep writing to `main` while you work, so a branch that changes a busy table soon conflicts. Keep branches short. For a check before every publish, use [write-audit-publish](../concepts/write-audit-publish.md), which gives each run its own branch.

## Import an old file

Use this for data that arrives once, such as a spreadsheet a team kept by hand. For files that keep arriving, use [Load files](load-files.md).

### 1. Describe the data

Save the columns and rules as `workflows/schemas/targets.py`:

```python
import pandera.pandas as pa


class Targets(pa.DataFrameModel):
    """Monthly targets that used to live in a spreadsheet."""

    id: int = pa.Field(unique=True)
    name: str
    target: float = pa.Field(ge=0)
    valid_from: pa.typing.Series[pa.DateTime]

    class Config:
        coerce = True
```

`coerce = True` turns the text in the file into these types. If the table does not exist, it is created with them.

### 2. Write the migration

Save this as `migrations/targets.yaml`:

```yaml
name: targets
version: "1"
description: Load the targets kept in a spreadsheet
source:
  type: csv
  path: data/old_targets.csv
destination:
  table: raw.sales_targets
  write_mode: merge
  unique_key: id
column_mapping:
  label: name
options:
  quality_schema: workflows/schemas/targets.py::Targets
```

`column_mapping` renames columns, from the name in the file to the name in the table. Columns you leave out keep their names.

| `write_mode` | What a second run does |
| --- | --- |
| `append` | Adds the rows again. |
| `merge` | Updates rows with the same `unique_key` and adds the rest. |
| `overwrite` | Replaces the table's rows with the file's. |

### 3. Check it, then run it

```bash
uv run phlo migrate validate migrations/targets.yaml
uv run phlo migrate run migrations/targets.yaml --dry-run
```

The dry run reads the whole file and applies the schema, but writes nothing. A bad row stops it:

```text
Error: the migration failed

Reason: Column 'target' failed element-wise validator number 0: greater_than_or_equal_to(0) failure cases: -1.0 (index=1)
```

Then run it:

```bash
uv run phlo migrate run migrations/targets.yaml
```

```text
Migration completed: targets
Rows read: 2
Rows written: 2
```

`phlo migrate status` lists earlier runs, and `phlo tables history raw.sales_targets` shows the write.

### If it stops halfway

Rows are written in chunks of 50,000 (`options.chunk_size`), and each chunk is its own commit. If a later chunk is refused, the earlier ones stay. With `merge` or `overwrite`, fix the file and run it again. With `append`, a second run adds the first chunks again, so prefer `merge` for a file larger than one chunk.

### If the file has other columns than the table

`destination.schema_policy` decides:

| Value | A column the table does not have |
| --- | --- |
| `strict` (default) | Stops the migration. |
| `additive` | Is added to the table, empty for older rows. |
| `drop_extra` | Is left out. |

No setting changes the type of an existing column or fills a missing required one.

## Related

- [Evolve a schema](evolve-a-schema.md) to add, rename or remove columns.
- [Back up and restore](back-up-and-restore.md) before a change you cannot repeat.
- [Files and table formats](../concepts/files-and-table-formats.md) for how a table can have versions.
