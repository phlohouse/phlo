# Ingest data

An ingestion asset is a Python function that returns records for one day. Phlo validates them, merges them into a table, and runs the function on a schedule. This guide explains each part of that asset, how to load past days, and how to read from sources other than an API.

To build one step by step against a real API, follow [Connect your first API](connect-your-first-api.md).

## Before you start

- You have a project whose stack starts with `phlo services start`. [Build your first pipeline](../getting-started/first-pipeline.md) creates one.
- `phlo-dlt` and `phlo-pandera` are installed. Both come with `phlo[defaults]`.

## 1. Declare the schema

The schema lists the columns a batch must have. Phlo checks every batch against it and creates the table from it. Create `workflows/schemas/users.py`:

```python
from __future__ import annotations

import pandera.pandas as pa


class UserSchema(pa.DataFrameModel):
    """Users pulled from the accounts API."""

    id: int
    email: str
    created_at: str
    plan: str = pa.Field(isin=["free", "team", "enterprise"])
```

By default, a batch that breaks the schema fails the run and leaves the table unchanged. That includes a batch with a column you did not declare. [Control how rows are written](control-how-rows-are-written.md#decide-what-happens-when-the-source-schema-changes) shows how to accept new columns instead.

## 2. Write the asset

Create `workflows/ingestion/api/users.py`. The function receives the date to load and returns anything dlt can read: here, a REST API source.

```python
from __future__ import annotations

import phlo
from dlt.sources.rest_api import rest_api

from workflows.schemas.users import UserSchema


@phlo.ingest.dlt(
    table_name="users",
    unique_key="id",
    group="api",
    validation_schema=UserSchema,
    cron="0 */6 * * *",
    freshness_hours=(6, 24),
)
def api_users(partition_date: str):
    return rest_api(
        client={"base_url": "https://api.example.com"},
        resources=[
            {
                "name": "users",
                "endpoint": {"path": "/users", "params": {"updated_on": partition_date}},
            }
        ],
    )
```

| Argument | What it does |
| --- | --- |
| `table_name="users"` | Names the table `raw.users` and the asset `dlt_users`. |
| `unique_key="id"` | Updates a row that has the same `id`, so a retry never duplicates it. |
| `group="api"` | Groups the asset in the Dagster UI. |
| `validation_schema=UserSchema` | Checks each batch and defines the table. |
| `cron="0 */6 * * *"` | Runs the asset every six hours while the stack is up. |
| `freshness_hours=(6, 24)` | Warns when the table is over 6 hours old, and fails its freshness check after 24. |

Tables land in the `raw` namespace. Set `DLT_DEFAULT_NAMESPACE` in `.phlo/overrides/.env` to change it. The [Python API](../reference/python-api.md#phloingestdlt) lists every argument.

## 3. Run it once

Restart the code server so that Dagster loads the new file, then materialise one day:

```bash
uv run phlo services restart --service dagster-code
uv run phlo materialize dlt_users --partition 2025-01-15
```

The command streams the run and ends with `Successfully materialized dlt_users`. If it fails, the output names the step, the cause, and the command that shows more.

The partition must be a day that has ended. Without `--partition`, Phlo loads the latest complete day.

## 4. Look at the table

```bash
uv run phlo tables inspect raw.users
uv run phlo tables history raw.users
uv run phlo trino --catalog iceberg --execute "SELECT id, email, plan FROM raw.users LIMIT 10"
```

Besides your own columns, every row records where it came from:

| Column | Holds |
| --- | --- |
| `_phlo_partition_date` | The day the row was loaded for. |
| `_phlo_run_id` | The Dagster run that wrote it. |
| `_phlo_ingested_at` | When it was written. |
| `_phlo_row_id` | A unique id for the row. |
| `_dlt_load_id`, `_dlt_id` | dlt's own identifiers. |

`history` lists the table's snapshots, one for each load that changed it.

## Load past days

`phlo backfill` starts one run for each day in a range, several at a time if you ask:

```bash
uv run phlo backfill dlt_users --start-date 2025-01-01 --end-date 2025-01-14 --parallel 4
```

If some days fail, the command lists each with its error. Fix the cause, then load only what is missing:

```bash
uv run phlo backfill --resume
```

## Read from other sources

| Source | Use |
| --- | --- |
| Files in a folder or bucket | [Load files](load-files.md) |
| A database | `@phlo.ingest.sling` from `phlo-sling`. `phlo init --template sling-replication` creates a working example. |
| Fivetran or Airbyte | [Sync Fivetran connections](sync-fivetran-connections.md), [Sync Airbyte connections](sync-airbyte-connections.md) |
| Anything Python can read | Return a list of dicts, a DataFrame, or a `dlt.resource` from the function above. |

[Packages](../reference/packages.md) lists every source package and its support level.

## How schedules run

`cron` becomes a Dagster automation condition, and Phlo's `phlo_cron_automation_sensor` starts the runs. The sensor is on by default, so there is nothing to enable.

In a project with `wap.enabled`, each cron has its own `phlo_wap_cron_<hash>` schedule instead. All the assets that share the cron and partitioning then run and publish together. See [scheduled and watched runs](../concepts/write-audit-publish.md#scheduled-and-watched-runs). Assets with `isolated_write` start only from `phlo materialize`.

## Next

- [Control how rows are written](control-how-rows-are-written.md) for append-only events, deletes, changing schemas, and personal data.
- [Add quality checks](add-quality-checks.md) for rules beyond column types.
- [Transform with dbt](transform-with-dbt.md) to build tables from this one.
