# Try a model change before it goes live

`phlo try` builds a changed model, and everything downstream of it, on a private copy of your tables. It then shows what differs from the live tables: which rows appeared, disappeared or changed, and in which columns. The live tables are not written.

## Before you start

- A project whose models have run at least once. This works on every [stack](choose-your-stack.md), with models written for dbt or for Phlo Transform.
- The services running (`phlo services start`). A puddle has none, so skip this there. If you run Dagster yourself with `phlo dev`, add `--local` to the commands below.

You can do this from a page too, without touching the project's files: see [Change a model from Observatory](change-a-model.md).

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

To try several changed models together, name each of them: `uv run phlo try run orders_clean daily_revenue`.

If a model fails, for example because it still reads a column you renamed, you see the error next to that model. The models that did build are still compared. In a script, the command exits with status 1 when a model fails, and `--json` gives the result as data.

A partitioned model is built for the latest complete day. Name another with `--partition 2026-12-01`.

## 2. Tell it what identifies a row

To say that a row *changed*, phlo has to know which row it was. In dbt, it uses the model's `unique_key`, or the column of a `unique` test:

```yaml
models:
  - name: daily_revenue
    data_tests:
      - dbt_utils.unique_combination_of_columns:
          arguments:
            combination_of_columns: [day, country]
```

In Phlo Transform, it uses the model's `@key`, or the `key` of an incremental model:

```sql
-- @key day, country
select day, country, sum(amount) as revenue from raw.orders_clean group by day, country
```

When a model has neither, name the columns when you try it. This applies to the model you try, not to the ones downstream:

```bash
uv run phlo try run daily_revenue --key day --key country
```

Without a key, or when the key turns out not to be unique, a changed row counts as one removed and one added.

## 3. Look closer

```bash
uv run phlo try list
uv run phlo try inspect orders_clean-1 --table country_totals --rows 20
```

`inspect` always compares with the live tables as they were when the try started.

If the project has `access_policies`, a try shows counts but no rows. A changed model could copy a hidden column under another name.
A model can copy what a rule hides in another table, so rules on other tables, and lists of who may read what, hide the rows of every try. The counts stay.

## 4. Keep the change, or don't

A try is never published. When you like the result, commit the model and run it as usual:

```bash
uv run phlo materialize orders_clean+
```

A try is deleted after 7 days, the next time you start one. To delete it now:

```bash
uv run phlo try discard orders_clean-1
```

To delete all of them, use `--all` in place of the name.

While a try exists, table clean-up keeps the data files it reads, so storage that clean-up would free is freed after the try is gone.

## What to know

- **Your edit is live code.** phlo reads models from your project folder. If a schedule runs the model before you revert or finish the edit, it uses your change. The try tells you when the next scheduled run is.
- **Only models are built.** Sources are not loaded again, and exports downstream are not delivered. The try lists what it left out.
- **An old live table looks like a difference.** If a live table is older than the data it reads, building it again changes it even without your edit. The try warns you and gives the command that brings it up to date.
- **An incremental model adds to what is there.** It runs as it would live, on a copy of the live table.
- **One broken Phlo Transform model stops the try.** Phlo Transform checks every model before it builds any. If your edit breaks a model further down, the error names that model. Fix it, then try again.
- **dbt models must not name the live catalog.** A model that sets `database`, or a hook with the catalog's name in it, would write to the live tables. The try refuses to start and tells you which model it is. Use `{{ target.database }}` instead.
- **Tiny float differences are ignored.** Sums of floating point numbers can differ in their last digits between two runs of the same model, so values that agree to about nine digits count as equal.
- **Runs stay out of your history.** A try sends no alerts and leaves no run in the orchestrator. `phlo logs --runs` lists it, marked as a private copy, and `phlo why` ignores it unless you give its run id.

## Which projects can use it

`phlo try` works with the projects below. With anything else it refuses before it runs.

| Part | What it needs | Works with |
| --- | --- | --- |
| Tables | A way to make private copies | Iceberg on Nessie; DuckLake with a SQLite or Postgres catalogue |
| Query engine | A way to query each copy | Trino, DuckDB |
| Scheduler | A way to run on a copy | Dagster, DBOS |
| Models | A way to build only on a copy | dbt; Phlo Transform (its incremental models only while it keeps its records in the default SQLite file) |

If you write plugins, [ADR 0135](../architecture/decisions/0135-try-a-model-on-a-private-copy.md) describes how to support it.
