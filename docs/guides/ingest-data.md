# Write a load in Python

To load data with phlo, you write a Python function that returns the records for one day. phlo checks them, writes them to a table, and runs the function on a schedule. phlo calls such a function an *ingestion asset*. This guide explains each part of one, how to load past days, and how to read from sources other than an API.

For an API, [Load from an API](connect-your-first-api.md) is quicker: phlo writes most of the code.

## Before you start

You need a project. If you have none, [create one](../getting-started/first-pipeline.md#create-the-project). On a pond or a lake, start its services first.

## 1. Declare the schema

The schema lists the columns your data must have. phlo creates the table from it, and checks every load against it. Create `domains/users/schemas.py`:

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

A column whose name Python does not allow, such as `class`, gets its name from the field: `kind: str = pa.Field(alias="class")`.

By default, if any row breaks the schema, the run fails and the table is left as it was. The same happens if the data has a column you did not declare. [Control how rows are written](control-how-rows-are-written.md#decide-what-happens-when-the-source-schema-changes) shows how to accept new columns instead.

## 2. Write the asset

Create `domains/api/ingest/users.py`. The function receives the date to load and returns anything dlt can read: here, a REST API source.

```python
from __future__ import annotations

import phlo
from dlt.sources.rest_api import rest_api

from domains.users.schemas import UserSchema


@phlo.ingest.dlt(
    table_name="users",
    unique_key="id",
    group="api",
    validation_schema=UserSchema,
    cron="0 */6 * * *",
    freshness_hours=(8, 24),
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
| `group="api"` | Says which [domain](govern-a-data-product.md#say-which-domain-a-table-is-in) the table is in. Here it is Api. Dagster groups assets by it too. |
| `validation_schema=UserSchema` | Checks each batch and defines the table. |
| `cron="0 */6 * * *"` | Runs the asset every six hours while the stack is up. |
| `freshness_hours=(8, 24)` | Warns when the table is over 8 hours old, and fails its freshness check after 24. |

Tables land in the `raw` namespace. Set `DLT_DEFAULT_NAMESPACE` in `.phlo/overrides/.env` to change it. The [Python API](../reference/python-api.md#phloingestdlt) lists every argument.

## 3. Run it once

Load one day:

```bash
uv run phlo run dlt_users --partition 2025-01-15
```

When the run works, the command shows `✓ dlt_users loaded` and the number of rows. If the run fails, the output names the cause and the commands that show more.

`--partition` is the day to load. It must have ended. If you leave it out, phlo loads the latest complete day.

## 4. Look at the table

```bash
uv run phlo tables inspect raw.users
uv run phlo tables history raw.users
uv run phlo query "SELECT id, email, plan FROM raw.users LIMIT 10"
```

Besides your own columns, every row records where it came from:

| Column | Holds |
| --- | --- |
| `_phlo_partition_date` | The day the row was loaded for. |
| `_phlo_run_id` | The Dagster run that wrote it. |
| `_phlo_ingested_at` | When it was written. |
| `_phlo_row_id` | A unique id for the row. |
| `_dlt_load_id`, `_dlt_id` | dlt's own identifiers. |

`history` lists the versions of the table, one for each load that changed it.

## Load past days

`phlo backfill` loads every day in a range, oldest first:

```bash
uv run phlo backfill dlt_users --start-date 2025-01-01 --end-date 2025-01-14
```

Add `--parallel 4` to read four days from the source at a time, with DBOS or Dagster. Check first how many requests at once the source allows.

If some days fail, the command lists each with its error. Fix the cause, then load only what is missing:

```bash
uv run phlo backfill --resume
```

## Read from other sources

| Source | Use |
| --- | --- |
| A CSV file you have | [Turn a file into a table](set-up-observatory-locally.md#turn-a-file-into-a-table) in Observatory, without code |
| Files in a folder or bucket | [Load files](load-files.md) |
| Excel workbooks with the same layout, such as forms | [Load Excel workbooks](load-excel-workbooks.md) |
| A database | `@phlo.ingest.sling`, as in [Copy tables from another database](copy-tables-from-a-database.md). |
| Fivetran or Airbyte | [Sync Fivetran connections](sync-fivetran-connections.md), [Sync Airbyte connections](sync-airbyte-connections.md) |
| Anything Python can read | Return a list of dicts, a DataFrame, or a `dlt.resource` from the function above. |

[Packages](../reference/packages.md) lists every source package and its support level.

## How schedules run

On a puddle, start `uv run phlo worker` and leave it running. It starts the asset at the times in `cron`, and picks up a change to `cron` by itself. A pond does the same in a service.

On a lake, Dagster starts the asset while the services are running. A change to `cron` counts after `uv run phlo services restart --service dagster-code`. In the Dagster UI, look for `phlo_cron_automation_sensor`, which starts these runs.

To run every load, model and export at the same time each day, set the time once in `phlo.yaml` and leave `cron` out of the code:

```yaml
schedules:
  cron: 0 6 * * *
```

If the computer was off, or a day failed, the next scheduled run loads the missed days too. It looks back [seven days](../reference/configuration.md#schedules).

If your project uses [write-audit-publish](../concepts/write-audit-publish.md) (`wap.enabled` in `phlo.yaml`), assets with the same `cron` and partitioning run and go live together, from a schedule named `phlo_wap_cron_<hash>`. See [scheduled and watched runs](../reference/write-audit-publish.md#scheduled-and-watched-runs). Assets with `isolated_write` have no schedule there, and start only from `phlo run`.

## Next

- [Control how rows are written](control-how-rows-are-written.md) for append-only events, deletes, changing schemas, and personal data.
- [Add quality checks](add-quality-checks.md) for rules beyond column types.
- [Transform with dbt](transform-with-dbt.md) to build tables from this one.
