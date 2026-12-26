# Move between stacks

One command moves a project between a puddle, a pond and a lake, in any direction. Your tables, your views and the record of which days are loaded move with it, so you do not have to load anything again. [Choose your stack](choose-your-stack.md#pick-a-stack) says what each one is for.

The examples move a project to a lake. Use `puddle` or `pond` in the same place to move to one of those.

Administrators can also do this in Observatory: open **Lakehouse**, then **Upgrades**, then **Move to another stack**. The page shows what would be different on each stack and which SQL to change, and has the button to move and to go back. It needs [Phlo's helper](monitor-and-debug.md#start-stop-or-restart-a-service-from-the-browser) on the lakehouse's computer.

## Before you start

- The project folder has a `uv.lock` file. If not, run `uv sync`.
- Docker is running. You need it unless neither stack uses it.
- There is enough free disk space for a second copy of your tables.
- `phlo dev` and `phlo worker` are stopped, if you run either yourself.

To see all three stacks and what each would take, run `uv run phlo migrate stacks`. It changes nothing.

## 1. Check your SQL

This changes nothing:

```bash
uv run phlo migrate stack lake --check
```

A lake runs SQL on Trino, and the smaller stacks run it on DuckDB. The two differ in places. The command lists the SQL that will not work on the other one and, where it can, what to write instead. Fix those lines, then run the check again.

Phlo looks up the column types of your tables for this, so start the lakehouse first. Without them it cannot see, for example, that `ordered_on + 7` adds days to a date, or that a date is compared with text.

It also lists SQL that may give a different result. Read those lines. They do not stop the move.

A move between a puddle and a pond finds nothing here, because both use DuckDB.

Two more things to look for before you move to a lake:

- **`change_tracking`**: a lake does not support this argument, so remove it from your loads. Rows that were marked as deleted then show up as ordinary rows.
- **dbt incremental models with a `unique_key`**: set `incremental_strategy='merge'` on them. Without it, DuckDB replaces matching rows but Trino adds them a second time. This command finds them:

  ```bash
  uv run phlo duckdb portability workflows/transforms/dbt/models
  ```

## 2. Move

```bash
uv run phlo migrate stack lake
```

Building the new stack's Docker images takes most of the time. The command copies every table, reads it back, and compares it with the original. Then it starts the new stack. It does not run your loads.

If a step fails, the project is put back as it was. The old tables are only read, never changed.

## 3. Look at the result

```bash
uv run phlo status
```

Your assets should show the same days as before. Query a table or two as well.

What runs your loads (DBOS, Dagster or Airflow) and what builds your models (Phlo Transform or dbt) do not change.

| Moves with the project | Stays behind |
| --- | --- |
| Tables, with their column types and partitions | Older versions of the tables |
| Views. If one cannot be made, the command names it | The orchestrator's own list of runs, if it moves in or out of Docker |
| Which days are loaded, and when | |
| Where each load stopped, so the next one continues from there | |
| Secrets | |
| Runs in `phlo logs` | |
| Observatory, also to a puddle, where it is [an extra](run-a-puddle-or-pond.md#add-observatory-to-a-puddle) | What Observatory keeps for itself: incidents, query history and settings |

## Go back

As long as you have not loaded anything on the new stack, this returns to the old one:

```bash
uv run phlo migrate stack --undo
```

After a new load, it refuses, because the old tables do not have those rows. Move back with the rows instead. This overwrites the old tables. The example goes back to a puddle:

```bash
uv run phlo migrate stack puddle --replace
```

When you are happy with the new stack, you can delete the old data: the `.phlo/ducklake` folder of a puddle, or the Docker volumes of services you no longer run.

## If the command refuses

| It says | What to do |
| --- | --- |
| Some SQL does not work on the other stack | Fix the lines it lists, or add `--ignore-sql` to move anyway and fix them later |
| It cannot tell what the project runs on | You chose your own table store, query engine or catalogue. Move by hand, as below |

## Move by hand

Use these steps when the command cannot move your project, when uv does not install it, or to copy only some tables. They go from DuckLake to Iceberg.

1. Install the new packages next to the old ones, so that Phlo can still read the old tables:

   ```bash
   uv add "phlo[lake,puddle]"
   ```

2. In `phlo.yaml`, choose the new ones:

   ```yaml
   capabilities:
     defaults:
       table_store: iceberg
       catalog: nessie
       query_engine: trino
   ```

3. Save the record of which days are loaded. Leave out `--local` if your loads run in Docker:

   ```bash
   uv run phlo migrate history save --local
   ```

4. Start the new services:

   ```bash
   uv run phlo services init --force
   uv run phlo services start
   ```

5. Copy the tables. The first command only shows what would be copied. Run both in the container that runs your loads, which is `dagster-code` on Dagster:

   ```bash
   uv run phlo services exec dagster-code -- phlo migrate tables --from ducklake --dry-run
   uv run phlo services exec dagster-code -- phlo migrate tables --from ducklake
   ```

   To copy one table, add `--table raw.events`. A table that already has rows is skipped with an error unless you add `--replace`. If one table fails, the others are still copied.

6. Tell the new stack which days are loaded:

   ```bash
   uv run phlo migrate history load
   ```

   Do this before you load anything. Otherwise every day looks missing, and loading a day again with `merge_strategy="append"` adds its rows a second time.

7. Build your views, which are not copied. Do this first, because other models may read them.

8. Load and build as usual.
