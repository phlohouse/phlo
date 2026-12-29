# SQL models

This page lists what you can write in the SQL files and settings of [phlo-transform](../guides/transform-with-phlo-transform.md). A *model* is a SQL query in a file, which phlo-transform usually turns into a table or view. For dbt, use [its own documentation](https://docs.getdbt.com/).

## Where a model lives

| File | Model |
| --- | --- |
| `domains/shop/transform/orders.sql` | `shop.orders` |
| `domains/shop/transform/gold/orders.sql` | `gold.orders` |
| `domains/shop/transform/gold/daily/orders.sql` | `gold.daily.orders` |
| `transforms/gold/orders.sql` | `gold.orders` |

A model is in the `transform/` folder of its [domain](project-layout.md#the-folder-of-a-domain). The first folder inside `transform/` is the *namespace*, which becomes the schema. A file placed directly in `transform/` gets the name of the domain. Several domains can have models in the same namespace, such as `gold`. The table has the same name as the model, except that a further folder becomes part of it: `gold.daily.orders` is kept in the table `gold.daily__orders`.

Models that belong to no domain can be in `transforms/`, at the top of the project. The folders work the same there. A file placed directly in it gets the `default_namespace` set in `phlo.toml`.

Inside a model, refer to another model by name, as if it were a table. phlo-transform works out which to build first.

## Lines at the top of a model

Each of these lines is a comment that starts with `-- @`, placed above the SQL:

```sql
-- @incremental key=order_id
-- @owner sales
-- @tags daily, finance
-- @not-null customer_id
select order_id, customer_id, total
from raw.orders
```

| Line | Meaning |
| --- | --- |
| `-- @table` | Keep the result as a table. |
| `-- @view` | Keep only the query, and run it each time someone reads it. |
| `-- @ephemeral` | Keep nothing. The query becomes part of the models that read it. |
| `-- @incremental ...` | Add to the table instead of building it again. See below. |
| `-- @key a` | `a` is unique and never empty. phlo tests both. With `a, b`, the pair is unique. |
| `-- @not-null a, b` | `a` and `b` are never empty. phlo tests each. |
| `-- @owner sales` | Who looks after the model. |
| `-- @tags daily, finance` | Words to choose models by. |
| `-- @id finance.orders` | A name other than the one the file gives. |

If phlo-transform does not recognise a line, it builds the model without it and gives the warning `PARSE003`. `phlo transform check` shows the warning.

### Add to a table

| Line | What a run does |
| --- | --- |
| `-- @incremental key=order_id` | Updates rows whose key is there already, and adds the others. |
| `-- @incremental partition=order_date` | Replaces the days that the query returns, and leaves the others. |
| `-- @incremental window=updated_at` | Adds rows that are later than the latest one of the last run. |
| `-- @incremental append` | Adds every row that the query returns. |

`key` and `partition` can name several columns, with commas between them. `key` also adds the tests of `@key`.

With `append`, a run that you repeat adds the rows again. Choose `key` if you are not sure.

The whole table is built again when the key changes, or when a column is added or removed. To rebuild it yourself, run `phlo transform run --select NAME --full-refresh`.

## Tests

Each `.sql` file in `tests/` is a test. It passes if its query returns no rows. With `-- @warn` at the top, any rows it returns give a warning and stop nothing.

## Small tables from CSV files

Each `.csv` file in `seeds/` becomes a table, named after the file. These files are called *seeds*, and suit short lists such as country codes. Name their schema in `phlo.toml`:

```toml
[seeds]
schema = "ref"
```

A model then reads `seeds/labels.csv` as `ref.labels`.

## Settings for a folder

A `transform.toml` file in a domain's `transform/` folder holds settings for all of its models. This example is `domains/finance/transform/transform.toml`:

```toml
owner = "finance"
tags = ["month-end"]
materialized = "view"

[folder."gold/daily"]
materialized = "table"
schema = "gold_daily"
```

| Setting | Meaning |
| --- | --- |
| `materialized` | `table`, `view` or `ephemeral` |
| `owner`, `tags` | The same as the lines in a model |
| `schema` | The schema of the tables. Their names then begin with the namespace, such as `gold_daily.gold__daily__orders`. |

A `[folder."..."]` heading names a folder below `transform/`.

With the line `namespace = "finance"`, every model of the domain is in that namespace, and the folders become part of the tables' names.

In `transforms/`, the file belongs in a namespace's folder, such as `transforms/gold/`. Put settings for the whole project in `phlo.toml`. A line in a model wins over the folder's settings, and these win over `phlo.toml`.

## Settings for the project

These go in `phlo.toml`:

| Setting | Meaning |
| --- | --- |
| `include` | [Other files to read](../guides/transform-with-phlo-transform.md#split-phlotoml). It goes above the first section. |
| `[transform]` `default_namespace` | The namespace of models directly in `transforms/` |
| `[transform]` `default_materialization` | `table` or `view` |
| `[transform]` `default_schema` | One schema for all models. The namespace then becomes part of the table's name. |
| `[transform]` `default_catalog` | The catalogue of the tables, where the engine has more than one |
| `[seeds]` `schema` | The schema of the tables from CSV files |
| `[seed."labels"]` `schema` | The same, for one file |
| `[dependencies]` `cross_pipeline` | Whether a pipeline may read another's models: `allow`, `warn` or `error` |
| `[phlo_transform.sources]` | [Which asset writes a table](../guides/transform-with-phlo-transform.md#a-table-that-phlo-cannot-place) |
| `[phlo_transform.schedules]` | [When models are built again](../guides/transform-with-phlo-transform.md#rebuild-models-on-a-schedule) |

These settings apply to one model:

```toml
[model."analytics.events".incremental]
strategy = "time-window"
column = "updated_at"
overlap = "2h"

[model."analytics.orders".contract]
enforced = true

[model."analytics.orders".columns]
order_id = { type = "bigint", nullable = false }
```

`overlap` makes each run read again a little of what the last run covered, to catch rows that arrive late. [Promise a model's columns](../guides/transform-with-phlo-transform.md#promise-a-models-columns) explains the `contract` and `columns` settings, and has a command that writes them.

## Choose models

`--select` and `--exclude` accept the following, and you can use each more than once:

| Write | It means |
| --- | --- |
| `orders` | This model, if only one has that name |
| `finance.orders` | This model |
| `finance.*` | Every model whose name starts with `finance.` |
| `tag:daily` | Every model with this tag |
| `namespace:finance` | Every model in this namespace |
| `source:raw.orders` | Every model that reads this table |
| `changed` | Every model that differs from what was built last |
| `+orders` | The model and everything it is built from |
| `orders+` | The model and everything built from it |

```bash
uv run phlo transform run \
  --select tag:daily --exclude 'finance.*'
```

## Look at models

| Command | Shows |
| --- | --- |
| `phlo transform list` | Every model with its table and what it reads, the CSV files and the tests |
| `phlo transform check` | Mistakes in the SQL and the settings, without running anything |
| `phlo transform plan` | What a run would build, and why |
| `phlo transform explain orders` | One model: its columns and where each comes from, its tests, and who reads it |
| `phlo transform lineage` | Which model reads which, as text or for another tool with `--format openlineage` |
| `phlo transform test` | The result of the tests, without building the models |
| `phlo transform doctor` | Whether the settings, the query engine and the record of what was built are in order |

All of these commands accept `--json`. [Commands](cli.md) lists every option.
