# See what a table is built from

Before you change or delete a table, you want to know who uses it. When a number looks wrong, you want to know where it comes from. Both questions are about *lineage*: which table is built from which. The idea is explained in [Lineage](../concepts/lineage.md).

There are two places to look:

| Where | What it shows | What it needs |
| --- | --- | --- |
| Observatory, **Data** then **Map** | What your code says now | Nothing |
| `phlo lineage` in a terminal | What the runs read and wrote | A package and a PostgreSQL database |

Use the map unless you want the answer in a script, or want to put a drawing into a document.

## Look at the map

[Open Observatory](set-up-observatory-locally.md) and choose **Data**, then **Map**. Choose a table to see what feeds it and what it feeds. If a table has failed, the map also says who will notice.

## Ask in a terminal

### 1. Add the package

```bash
uv add phlo-lineage
```

It keeps what it learns in PostgreSQL. A lake and a pond have one, so restart the services and go on with step 2:

```bash
uv run phlo services restart
```

A puddle has no PostgreSQL. Name one that you have, by storing its address:

```bash
uv run phlo secrets set LINEAGE_DB_URL
```

The address looks like `postgresql://user:password@db.example.com:5432/lineage`. Phlo makes its own tables there, in a schema called `phlo`.

### 2. Run your tables once

Phlo records lineage while a table is built, so a table shows up after its next run:

```bash
uv run phlo materialize --select "dlt_events+" --partition 2025-01-15
uv run phlo lineage status
```

### 3. Ask what a table is built from

```bash
uv run phlo lineage inspect totals
```

```text
totals
├── [upstream]
│   ├── clean_events
│   ├── dlt_events
│   ├── events
│   └── raw.events
└── [downstream]
    └── names
```

*Upstream* is what `totals` is built from, near and far. *Downstream* is what is built from `totals`. `--depth 1` shows only the nearest ones, and `--direction upstream` only one side.

A load appears as three things: `events` is the source that it reads, `dlt_events` the load itself, and `raw.events` the table that it writes.

### 4. Ask what would break

```bash
uv run phlo lineage impact raw.events
```

This counts and lists everything that is built from the table. Add `--json` to use the answer in a script.

### Put a drawing into a document

```bash
uv run phlo lineage export totals \
  --format mermaid --output totals.md
```

The file has the table with everything before and after it. GitHub and many wikis draw Mermaid text as a picture when it is in a code block that starts with <code>```mermaid</code>. `--format dot` is for Graphviz, and `--format json` for scripts.

## Follow one column

With dbt, you can also ask where a column comes from. Phlo reads that from the file that dbt writes about the project. Read it once, and again after you change a model:

```bash
uv run phlo dbt compile
uv run phlo lineage column import-dbt \
  --manifest workflows/transforms/dbt/target/manifest.json
uv run phlo lineage column upstream fct_orders --column revenue
uv run phlo lineage column downstream stg_orders --column amount
```

Phlo matches columns by name: `amount` in one model and `amount` in the model that reads it. It does not follow a column that gets a new name on the way, and it knows only the columns that the models' YAML files list.

With Phlo Transform, one command shows a model with the origin of each of its columns. It needs neither the package nor a database:

```bash
uv run phlo transform explain analytics.totals
```

## If a table is missing

| What you see | What to do |
| --- | --- |
| `Total Assets: 0` | Run a table. Nothing is recorded about runs from before you added the package. |
| Still nothing on a puddle | Check the address: `uv run phlo secrets list` has to name `LINEAGE_DB_URL`. |
| A table that something outside Phlo reads is not there | Phlo cannot see it. Write it down as a [consumer](govern-a-dataset.md). |
