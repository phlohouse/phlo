# See what a table is built from

Before you change or delete a table, you want to know who uses it. When a number looks wrong, you want to know where it comes from. Both questions are about *lineage*: which table is built from which. The idea is explained in [Lineage](../concepts/lineage.md).

There are two places to look:

| Where | What it shows | What it needs |
| --- | --- | --- |
| Observatory, **Data** then **Map** | What your code says now | Observatory |
| `phlo lineage` in a terminal | What the runs read and wrote | A package and a PostgreSQL database |

Use the map unless you want the answer in a script, or want to put a drawing into a document.

## Look at the map

[Open Observatory](set-up-observatory-locally.md) and choose **Data**, then **Map**. Choose a table to see which tables it is built from and which are built from it. If a table has failed, the map also says who will notice.

## Ask in a terminal

### 1. Add the package

```bash
uv add phlo-lineage
```

The package keeps what it learns in PostgreSQL. A lake and a pond already have PostgreSQL, so restart the services and go on to step 2:

```bash
uv run phlo services restart
```

A puddle has no PostgreSQL. Use one that you already have, by storing its address:

```bash
uv run phlo secrets set LINEAGE_DB_URL
```

The address looks like `postgresql://user:password@db.example.com:5432/lineage`. phlo makes its own tables there, in a schema called `phlo`.

### 2. Run your tables once

phlo records lineage while a table is built, so a table shows up after its next run. Run your tables, for example:

```bash
uv run phlo run --select "dlt_events+" --partition 2025-01-15
uv run phlo lineage status
```

### 3. Ask what a table is built from

In this example, the load `dlt_events` writes `raw.events`. The model `clean_events` reads that table, `totals` reads `clean_events`, and `names` reads `totals`. Put your own names in their place.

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

*Upstream* is everything that `totals` is built from, directly or indirectly. *Downstream* is everything built from `totals`. `--depth 1` shows only the direct neighbours, and `--direction upstream` shows only that side.

A load appears as three entries: `events` is the source that it reads, `dlt_events` is the load itself, and `raw.events` is the table that it writes.

### 4. Ask what would break

```bash
uv run phlo lineage impact raw.events
```

This lists everything that is built from the table, and counts it. Add `--json` to use the answer in a script.

### Put a drawing into a document

```bash
uv run phlo lineage export totals \
  --format mermaid --output totals.md
```

The file shows the table with everything upstream and downstream of it. GitHub and many wikis draw Mermaid text as a picture when it is in a code block that starts with <code>```mermaid</code>. `--format dot` is for Graphviz, and `--format json` for scripts.

## Follow one column

With dbt, you can also ask where a column comes from. phlo reads this from the manifest, a file in which dbt describes your project. Import it once, and again after you change a model. The first two commands below do that, and the last two ask about a column:

```bash
uv run phlo dbt compile
uv run phlo lineage column import-dbt \
  --manifest dbt/target/manifest.json
uv run phlo lineage column upstream marts.fct_orders \
  --column revenue
uv run phlo lineage column downstream silver.stg_orders \
  --column amount
```

In these two column commands, write the schema in front of the table's name, as in `marts.fct_orders`. You did not need to for `totals` above.

phlo reads the SQL of each model, so it can follow a column that is renamed, passes through a macro or is part of a sum. It cannot follow a model in Python, or one whose SQL depends on what is in the database. For those models, it matches columns by name. In the JSON output, such a column has the source `dbt_heuristic`, and all others have `dbt_sql`.

phlo reads the SQL in the same way to let [a label hide a column](../reference/access-policies.md#hide-everything-with-a-label) in every table that is made from it.

With phlo-transform, one command shows a model with the origin of each of its columns. It needs neither the package nor a database:

```bash
uv run phlo transform explain analytics.totals
```

## If a table is missing

| What you see | What to do |
| --- | --- |
| `Total Assets: 0` | Run a table. Runs made before you added the package were not recorded. |
| Still nothing on a puddle | Check the address: `uv run phlo secrets list` has to name `LINEAGE_DB_URL`. |
| Something outside phlo that reads a table is missing | phlo cannot see it. Record it as a [consumer](govern-a-data-product.md). |
