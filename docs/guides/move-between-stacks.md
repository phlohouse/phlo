# Move between stacks

One command moves a project between a puddle, a pond and a lake, in either direction. Your tables, the record of which days are loaded and your views go along, so nothing has to be read from your sources again. The [stacks](choose-your-stack.md#pick-a-stack) guide says what each is for.

## Before you start

- The project is installed with uv and has a `uv.lock`.
- Docker runs, unless both stacks do without it.
- There is room on disk for a copy of your tables as Parquet files while the move runs.

Check your SQL first. This changes nothing:

```bash
uv run phlo migrate stack lake --check
```

Between a puddle and a pond there is nothing to find: both use DuckDB. To or from a lake, the command lists SQL that the other engine refuses or reads differently, such as `::` casts, `SELECT * EXCLUDE` and DuckDB-only functions, with the form to write where there is one. It covers your models and the masks and filters in `access_policies`. These stop the move; `--ignore-sql` moves anyway. SQL whose result depends on the types of your columns is listed to look at, and doesn't stop it.

`uv run phlo duckdb portability workflows/transforms/dbt/models` also flags dbt's incremental models with a `unique_key` but no `incremental_strategy`: dbt-duckdb replaces matching rows there while dbt-trino appends them, so set `incremental_strategy='merge'`, which both run.

A lake's tables have no `change_tracking`, and the move stops when an ingestion asset uses it. Remove it from the asset first. Soft-deleted rows then stay in the table as ordinary rows, and the `_current` view that hid them is not created.

## Move

Stop `phlo dev` or `phlo worker` if one runs on your machine, then:

```bash
uv run phlo migrate stack pond
```

The command:

1. stops the services, starts only the stores, and exports every table and the record of loaded days to files in the project;
2. changes `pyproject.toml` and `phlo.yaml` to the new stack, installs its packages and checks that it can do what your assets ask for;
3. builds the images the new stack needs, which takes most of the time;
4. loads the tables, reads each one back and compares the row counts and, for each column, the empty values, the lowest, the highest and the total;
5. tells the orchestrator which days are loaded, without running anything, creates your views, and starts the new stack.

Your orchestrator and your SQL engine stay as they are: a project on DBOS and phlo-transform still is after the move. A lake runs DBOS in one `dbos-worker` service.

If a step fails, your files, packages and services are put back as they were. The old tables are only read, never changed.

## What moves

| Item | After the move |
| --- | --- |
| Tables | Current rows, column types, NOT NULL columns and partitioning |
| Views | Created again; one that fails is named, and the move goes on |
| Snapshot history and time travel | Stays with the old tables |
| Loaded partitions and run evidence | Moved, each at the time it really loaded |
| Files source state and dlt cursors | Kept: they live in `.phlo/state/`, so incremental sources continue where they stopped |
| Generated secrets, the PII hash key included | Kept, so hashed values still match |
| Runs in `phlo logs` | Kept: they are files in `.phlo/runs/` |
| The orchestrator's own list of runs | Stays behind when it kept them on your machine and now runs in Docker, or the other way round |
| Observatory | A puddle has none, so its settings in `phlo.yaml` wait for the next stack that does |

A project that uses a table store, query engine or catalogue of its own choice is refused, because the command cannot tell what it runs on. [Move those by hand](#move-by-hand).

## Go back

```bash
uv run phlo migrate stack --undo
```

This returns to the old tables as you left them. It is refused once the new stack has loaded something, because those rows are not in the old tables. Move back with them instead, which overwrites the old tables:

```bash
uv run phlo migrate stack puddle --replace
```

Once you are happy with the new stack, remove what the old one kept: the `.phlo/ducklake` folder of a puddle, or the storage volumes of the services you no longer run.

## Move by hand

Use these steps when uv does not install your project, or to copy only some tables between two kinds of store, such as DuckLake and Iceberg.

1. Install the new providers next to the old ones, so the old tables can still be read:

   ```bash
   uv add "phlo[lake,puddle]"
   ```

2. In `phlo.yaml`, select the new providers:

   ```yaml
   capabilities:
     defaults:
       table_store: iceberg
       catalog: nessie
       query_engine: trino
   ```

3. Save which days are loaded and the run evidence, while the old record can still be read:

   ```bash
   uv run phlo migrate history save --local
   ```

   `--local` is for an orchestrator on this machine. Leave it out when it runs in the project's Docker stack.

4. Regenerate and start the services:

   ```bash
   uv run phlo services init --force
   uv run phlo services start
   ```

5. Copy the tables. Run it in the orchestrator's container, which reaches the stores by their service names and sees the project's `.phlo/ducklake` folder. With Dagster:

   ```bash
   uv run phlo services exec dagster-code -- phlo migrate tables --from ducklake --dry-run
   uv run phlo services exec dagster-code -- phlo migrate tables --from ducklake
   ```

   Each table is exported, imported in one commit and its row count checked on both sides. A table that already has rows is refused unless you pass `--replace`; `--table raw.events` copies one table. A failed table is reported, the rest still run, and the command exits non-zero.

6. Give the saved history to the new stack, so that it shows those days as loaded:

   ```bash
   uv run phlo migrate history load
   ```

   Nothing runs. Each load keeps the time it really happened, so freshness checks don't take old data for new, and loading the history twice adds nothing.

7. Rebuild the views. They are not copied, and an incremental model that reads one fails until it exists, so materialise your view models first.

8. Materialise as usual. Ingestion merges into the copied tables, and models carry on from the copied state.

Load the history before you backfill. Without it the new orchestrator shows every day as missing. Loading a day again is harmless with `merge_strategy="merge"`, but with `"append"` it adds the rows a second time.
