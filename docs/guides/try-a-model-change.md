# Try a model change before it goes live

`phlo try` builds a changed model, and everything downstream of it, on a private copy of your tables. It then shows what differs from the live tables: which rows appeared, disappeared or changed, and in which columns. The live tables are not written.

## Before you start

- A project whose models have run at least once. A [puddle, a pond and a lake](choose-your-stack.md) can all do it as `phlo init` creates them, with models in dbt or in phlo-transform, run by Dagster or DBOS.
- The stack running (`phlo services start`). A puddle needs nothing running. Any other DuckLake project on Dagster can also run without containers: add `--local`.

## 1. Edit the model and try it

Change the model's SQL, save the file, and name the model:

```bash
uv run phlo try run orders_clean
```

```text
Trying orders_clean and 2 models downstream
Live tables are not changed by this run.

  orders_clean     ok   0.8s
  daily_revenue    ok   0.7s
  country_totals   ok   1.0s
  Built for 2026-12-21

Compared with live

  Table                Rows before   Rows after   Added   Removed   Changed
  raw.orders_clean           4,500        4,320       0       180         0
  raw.daily_revenue             80           80       0         0        75
  raw.country_totals             4            4       0         0         4

  raw.country_totals, matched on country
    revenue   4 of 4 rows changed
      DE   594915.76  ->  568038.03
      ES   599614.26  ->  572298.37
      FR   547647.93  ->  529969.58

Try orders_clean-1 is kept for 7 more days.

Run: phlo try inspect orders_clean-1
```

If a model fails, because it still reads a column you renamed for example, the try shows the error next to that model and compares the ones that were built. The command then exits with status 1, so it also works as a check in a script. `--json` returns the same result as data.

A partitioned model is built for the latest complete day. Name another with `--partition 2026-12-01`.

## 2. Tell it what identifies a row

To say that a row *changed*, phlo has to know which row it was. In dbt it uses the model's `unique_key`, or the column of a `unique` test:

```yaml
models:
  - name: daily_revenue
    data_tests:
      - dbt_utils.unique_combination_of_columns:
          arguments:
            combination_of_columns: [day, country]
```

For a phlo-transform model, or when a dbt model has neither, name the key for one try. It applies to the model you try, not to the ones downstream:

```bash
uv run phlo try run daily_revenue --key day --key country
```

Without a key, or when the key turns out not to be unique, a changed row counts as one removed and one added.

## 3. Look closer

```bash
uv run phlo try list
uv run phlo try inspect orders_clean-1 --table country_totals --rows 20
```

`inspect` compares with the live tables as they were when the try started, so the answer does not move while you think about it.

Columns that `access_policies` mask are shown as `(masked)`, and a table with a row filter shows counts but no rows.

## 4. Keep the change, or don't

A try is never published. When you like the result, commit the model and run it as usual:

```bash
uv run phlo materialize orders_clean+
```

A try is deleted after 7 days, the next time you start one. To delete it now:

```bash
uv run phlo try discard orders_clean-1
```

While a try exists, table clean-up keeps the data files it reads, so storage that clean-up would free is freed after the try is gone.

## What to know

- **Your edit is live code.** phlo reads models from your project folder. If a schedule runs the model before you revert or finish the edit, it uses your change. The try tells you when the next scheduled run is.
- **Only models are built.** Sources are not loaded again, and exports downstream are not delivered. The try lists what it left out.
- **An old live table looks like a difference.** If a live table is older than the data it reads, building it again changes it even without your edit. The try warns you and gives the command that brings it up to date.
- **An incremental model adds to what is there.** It runs as it would live, on a copy of the live table.
- **Every phlo-transform model has to compile.** phlo-transform checks the whole workspace before it builds anything, so an edit that breaks a model downstream stops the try before it starts. The error names that model.
- **Fixed catalog names are refused in dbt.** A model that sets `database`, or a hook that names the live catalog, would write the live tables. The try stops before dbt starts and names the model. Use `{{ target.database }}` instead.
- **Tiny float differences are ignored.** Sums of floating point numbers can differ in their last digits between two runs of the same model, so values that agree to about nine digits count as equal.
- **Runs stay out of your history.** A try sends no alerts and leaves no run in the orchestrator. `phlo logs --runs` lists it, marked as a private copy, and `phlo why` ignores it unless you give its run id.

## Which projects can use it

`phlo try` asks the installed plugins what they can do, and refuses, before anything runs, when one of them cannot take part.

| Part | What it must offer | Offered by |
| --- | --- | --- |
| Table store | Private copies, or a catalog with branches | Iceberg on Nessie; DuckLake with a SQLite or Postgres catalogue |
| Query engine | A query catalog per copy | Trino, DuckDB |
| Orchestrator | Runs on a private copy | Dagster, DBOS |
| Models | Building only on the copy they are given | dbt, phlo-transform (its incremental models need the default SQLite state) |

A plugin joins in by implementing the matching capability: see [ADR 0135](../architecture/decisions/0135-try-a-model-on-a-private-copy.md).
