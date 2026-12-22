# Ingest data

This guide shows how to add an ingestion asset that pulls records from a REST API into an Iceberg table, validates them, and runs on a schedule. The same pattern applies to any source that dlt can read: files, databases, or Python objects.

## Before you start

- You have a project created with `phlo init`, and its local stack starts with `phlo services start`. [Your first pipeline](../getting-started/first-pipeline.md) walks through this.
- `phlo-dlt` and `phlo-pandera` are installed. Both are part of `phlo[defaults]`.
- You know the shape of the records you want to load.

## 1. Declare the schema

Create `workflows/schemas/users.py`. The schema is a Pandera `DataFrameModel`. Phlo validates every batch against it and derives the Iceberg table schema from it.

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

Field constraints such as `isin` become validation checks. A row that fails a check fails the run, because `strict_validation` defaults to `True`.

## 2. Write the asset

Create `workflows/ingestion/api/users.py`. The decorated function receives the partition date and returns anything dlt can load. Here it returns a dlt `rest_api` source.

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

What each argument does:

| Argument | Effect |
| --- | --- |
| `table_name="users"` | Names the table `users` and the Dagster asset `dlt_users`. |
| `unique_key="id"` | Rows with the same `id` are upserted. The column must exist in the schema. |
| `group="api"` | Groups the asset in the Dagster UI. It does not affect the table namespace. |
| `validation_schema=UserSchema` | Validates each batch and derives the table schema. |
| `cron="0 */6 * * *"` | Runs the asset every six hours through the running `phlo_cron_automation_sensor`. |
| `freshness_hours=(6, 24)` | Warns when the table is older than 6 hours and fails freshness checks after 24. |

The table lands in the `raw` namespace by default. Set `DLT_DEFAULT_NAMESPACE` in `.phlo/overrides/.env` to change it. The full parameter list is in [Python API](../reference/python-api.md#phloingestdlt).

## 3. Choose how rows are written

`merge_strategy` defaults to `"merge"`, which upserts on `unique_key`. Use `"append"` for immutable event streams where every row is new:

```python
@phlo.ingest.dlt(
    table_name="clicks",
    unique_key="click_id",
    group="api",
    validation_schema=ClickSchema,
    merge_strategy="append",
)
```

For reference data that has no natural partition, set `partitioned=False`. The asset runs without a partition key:

```python
@phlo.ingest.dlt(
    table_name="countries",
    unique_key="code",
    group="reference",
    validation_schema=CountrySchema,
    partitioned=False,
)
def countries():
    return load_country_list()
```

An unpartitioned source has no partition to read, so its function can leave out `partition_date`; one that declares it receives an empty string.

### Days with no data

A partitioned source that returns no rows for a day (a weekend, a holiday, an instrument that did nothing) is an empty load, not a failure. The run succeeds with status `no_data` and 0 rows, the table is left unchanged, and the asset's checks still run. `quality_checks` receive an empty frame with the table's columns, so a check such as `lambda frame: None if len(frame) else "no rows"` makes an empty day fail where that matters. To fail every empty run instead, set `allow_empty=False`. Unpartitioned sources still fail on no rows unless you set `allow_empty=True`. Failed DLT loader jobs always fail the run.

### Incremental sources

A source that uses `dlt.sources.incremental` continues from the last value it loaded. Phlo keeps that cursor in `.phlo/state/dlt/`, one file per table and partition, and moves it only after the table write succeeded, so a load that fails validation is read again on the next run. If the table no longer exists, the cursors of all its partitions are dropped and the source is read from its start. A cursor file that cannot be read fails the run instead of silently starting again. To start over on purpose, delete the file. Do the same after a [WAP](govern-a-dataset.md) candidate was rejected: the cursor has already moved past the rows that were never published.

### Preserve immutable versions

Use `merge_strategy="history"` when a source can replay immutable versions. Install `phlo-iceberg` as the table-store provider. Providers without atomic history support reject this mode before creating or writing a table.

Declare both identity columns and select the payload to compare:

```python
import dlt
import phlo
from pandera.pandas import DataFrameModel


class ExhibitVersionSchema(DataFrameModel):
    exhibit_id: str
    version_id: str
    description: str


@phlo.ingest.dlt(
    table_name="exhibit_versions",
    unique_key="exhibit_id",
    group="museum",
    validation_schema=ExhibitVersionSchema,
    merge_strategy="history",
    merge_config={
        "entity_key": "exhibit_id",
        "version_key": "version_id",
        "payload_columns": ["description"],
    },
)
def exhibit_versions(partition_date: str):
    return dlt.resource(
        [
            {
                "exhibit_id": "E-42",
                "version_id": "V-1",
                "description": "Bronze compass",
            }
        ],
        name="exhibit_versions",
        write_disposition="append",
    )
```

Materialise the same partition twice. The first run inserts one version. The second inserts zero rows and reports `rows_skipped=1`, despite new arrival metadata. Supply V-2 with a changed description to retain both versions. A later V-1 with a different description fails without changing the committed rows, schema, or policy properties.

Keep DLT extraction append-only so Phlo receives every observation. Do not configure upstream replacement or deduplication that hides conflicting versions. `unique_key` remains a required decorator argument, but history identity comes from `entity_key` and `version_key` together. Different exhibits can each have a V-1.

If your source already supplies a stable payload hash, replace `payload_columns` with `payload_hash_column="payload_hash"`. Never supply both. Include the hash column in your schema and every source row. Keep source arrival timestamps and `_phlo_` or `_dlt_` metadata out of comparison fields.

For a rejected conflict, inspect the failed operation's `rows_conflicting` count and correct the source version or payload. Do not overwrite the stored version. For an unknown commit outcome, inspect the reconciliation evidence before explicitly replaying the batch. The failed operation does not claim an inserted count.

Before changing identity or payload policy, stop all writers and perform a validated migration. Nonempty tables without a history policy cannot be adopted automatically. See the [history-mode reference](../reference/python-api.md#immutable-history-mode) for the concurrency guarantee, counts, and migration requirements.

### Decide what happens when the source schema changes

Set `on_schema_change` on `@phlo.ingest.dlt` when you want to choose, per source, how a changed upstream schema is handled. The table is defined by the first load; later loads are compared with it.

```python
@phlo.ingest.dlt(
    table_name="watering",
    unique_key="event_id",
    group="raw",
    validation_schema=Watering,
    on_schema_change="freeze",
)
def watering(partition_date: str): ...
```

- `evolve` adds new columns as nullable columns. Earlier rows read null.
- `freeze` fails the run, naming the new column, before anything is written. The table and its snapshot stay as they were.
- `discard_columns` drops the values of unknown columns and loads the rest.
- `discard_rows` drops rows that carry unknown columns and loads the rest.

Type changes follow the same choice but are never migrated. A new column that appears in a frozen source needs your decision: switch the policy to `evolve` or `discard_columns`, or change the source back, then re-run the partition. Omit `on_schema_change` to keep today's behaviour, the `schema_policy` described next, whose default is strict. The two cannot be combined; see the [reference](../reference/python-api.md#source-schema-change-policy) for how they relate and what Sling and Airbyte do (Sling applies it on a staged load, Airbyte is refused from its declared capabilities).

### Pseudonymise personal data before it lands

Set `pii` on `@phlo.ingest.dlt` to keep raw personal data out of the lakehouse. It maps a column to an action and runs on each row before anything is staged, so neither MinIO nor Iceberg ever holds the original value.

```python
@phlo.ingest.dlt(
    table_name="customers",
    unique_key="customer_id",
    group="raw",
    validation_schema=Customer,  # describes the stored shape, so it omits dropped columns
    pii={"email": "hash", "phone": "drop", "city": "redact"},
)
def customers(partition_date: str): ...
```

- `hash` stores a keyed HMAC-SHA256 hex digest. The same input gives the same digest in every run and every table of the project, so the column still joins, but the value cannot be recovered or guessed without the key. Values are hashed exactly as given: `Ada@x.com` and `ada@x.com` differ, so normalise in the source if you need them to match.
- `drop` removes the column. Remove it from `validation_schema` too; `unique_key` cannot be dropped, but it can be hashed.
- `redact` replaces every non-null value with `[REDACTED]`.

Nulls stay null. Only top-level columns are covered. `pii` and `on_schema_change` work on `@phlo.ingest.dlt` and `@phlo.ingest.sling`: DLT transforms rows as it extracts them, and with a policy set Sling writes parquet to a private temporary directory that Phlo reads, transforms, commits to Iceberg and deletes, so raw values never reach a queryable table. An engine that writes straight to its destination (Airbyte) declares that Phlo cannot see its rows, and Phlo refuses the policy with an error that says so. Leave `pii` out and nothing changes. The asset's `pii` metadata lists what was applied.

The key is `PHLO_PII_HASH_KEY` in the project's secrets. `phlo services init` generates it, and `phlo services start` generates it for a project created before this existed. If it is missing or shorter than 32 characters the run fails before reading the source and tells you how to create it; there is no unkeyed fallback. Keep it: a new key gives new digests, so earlier rows no longer join to new ones. Rotating means re-ingesting the table. See [manage secrets](manage-secrets.md) for reading and changing project secrets.

### Write only what changed

A source that hands back every record on every call (a full refetch) makes a plain merge rewrite the whole table each run. Set `change_tracking` to write only new or changed rows, and to mark records the source no longer returns as deleted:

```python
@phlo.ingest.dlt(
    table_name="papers",
    unique_key="paper_id",
    group="raw",
    change_tracking={
        "hash_exclude": ["fetched_at"],  # changes every call, so not a real change
        "soft_delete": True,  # keys missing from the batch get _phlo_deleted_at
        "current_view": True,  # raw_current.papers: live rows only
    },
)
def papers(partition_date: str): ...
```

`change_tracking=True` turns on the comparison alone. The run reports `rows_inserted`, `rows_updated`, `rows_unchanged` and `rows_deleted`, and a run where nothing changed commits nothing. With `soft_delete` every run must return all live records; for a child table built from parent records, `{"soft_delete": {"scope": ["paper_id"]}}` only deletes within the parents the batch carries. A run that returns no rows deletes nothing, so a source outage can't mark the whole table deleted. `@phlo.ingest.sling` takes the same argument (soft deletes need `mode="full-refresh"`, and a `where` clause needs a `scope` naming the columns it filters on). The table store must support it: DuckLake does, and a store that cannot is refused before the source is read. See the [reference](../reference/python-api.md#change-tracking).

A dlt source whose records hold lists of objects is split by dlt into child tables (`papers__authors`). Phlo refuses such a run and names the field, because those rows would otherwise be mixed into the parent table. Store the field as JSON (`columns={"authors": {"data_type": "json"}}` on the resource) or set `max_table_nesting=0` on the source.

### Choose a schema policy

Iceberg writes now default to `schema_policy="strict"`. Extra source columns fail the batch instead of disappearing with a warning. This is an intentional compatibility change.

To preserve new nullable columns, set `schema_policy="additive"` on `@phlo.ingest.dlt`. For example, a watering source can add optional `watering_method` without changing existing field IDs. Historical rows contain null in that column. Inspect the resulting schema and rows after the run.

To keep an existing pipeline that deliberately discards extra source columns, set `schema_policy="drop_extra"` on its decorator. This opt-in restores projection, not unsafe casting. Correct source types and supply every required field before retrying a rejected batch.

If you pass an explicit `table_schema`, declare the source's columns only. Phlo adds the load columns every row carries: `_dlt_load_id` and `_dlt_id`, plus `_phlo_row_id`, `_phlo_ingested_at`, `_phlo_partition_date` and `_phlo_run_id` when `add_metadata_columns` is on. A load column the schema already declares is kept as written. Choose `drop_extra` if you deliberately do not retain those columns: the schema is then used exactly as written. Before phlo added them, the first load of such a schema failed with `Unexpected columns ... _dlt_load_id` and could leave an empty table without the load columns, which later loads reject with `Unexpected column <table>._dlt_load_id`. That table holds no rows: drop it (for example `DROP TABLE iceberg.raw.orders` in Trino) and run the asset again. A required metadata column cannot be omitted or filled with null. For derived writes that omit provenance, explicitly migrate those fields to nullable first.

Use an [explicit schema migration](manage-catalog-branches-and-migrations.md) for renames, drops, type changes, or changes to existing nullability. Write policies never apply those migrations automatically. See the [schema-policy reference](../reference/python-api.md#iceberg-write-schema-policies) for compatibility and concurrency rules.

## 4. Run the asset once

Start the stack if it is not running, then launch a Dagster run for one partition:

```bash
phlo services start
phlo materialize dlt_users --partition 2025-01-15
```

The command streams the run log and ends with `Successfully materialized dlt_users`. If validation fails, the log lists the failing column and check, and the table is not updated.

The `cron` argument becomes a Dagster `on_cron` automation condition. Phlo registers `phlo_cron_automation_sensor`, which starts in the running state, so in steady state Dagster runs this asset every six hours without a manual command.

In a project with `wap.enabled`, a run needs a WAP launch prepared before it starts, so `cron` assets get a `phlo_wap_cron_<hash>` schedule instead: at each tick it prepares the launch and runs every asset that shares the cron and partitioning as one WAP run of the latest partition, published as one commit with the schedule as its author (see [Write-audit-publish](../concepts/write-audit-publish.md#scheduled-and-watched-runs)). Assets with `isolated_write` need launch context that only `phlo materialize` prepares, so you launch them through the CLI. If your project or a Dagster extension registers its own automation condition sensor, the assets it targets stay with that sensor and `phlo_cron_automation_sensor` covers only the rest.

## 5. Verify the table

```bash
phlo tables inspect raw.users
phlo tables history raw.users
```

`inspect` shows the columns from `UserSchema` plus four metadata columns that Phlo adds to every ingestion table: `_phlo_row_id`, `_phlo_ingested_at`, `_phlo_partition_date`, and `_phlo_run_id`. `history` shows one snapshot per successful run.

To see the rows:

```bash
phlo trino --catalog iceberg
```

```sql
SELECT id, email, plan, _phlo_partition_date FROM raw.users LIMIT 10;
```

## Load older partitions

To load a range of dates, use `phlo backfill`. It launches one Dagster run per partition and can run several in parallel:

```bash
phlo backfill dlt_users --start-date 2025-01-01 --end-date 2025-01-14 --parallel 4
```

## Ingest from other sources

- **Files.** Read the file inside the function and return a `dlt.resource` of rows. The `csv-batch` template in [Your first pipeline](../getting-started/first-pipeline.md) shows this.
- **Databases.** Use `@phlo.ingest.sling` from `phlo-sling` for table replication with `full-refresh` or `incremental` modes. `phlo init --template sling-replication` generates a working example. Sling assets are Dagster assets too. Run them with `phlo materialize`. `phlo sling run` executes a replication directly and skips Dagster.
- **Streams.** `phlo-kafka` and `phlo-airbyte` add provider-specific assets. [Packages](../reference/packages.md) lists what each package contributes.

## Related

- [Add quality checks](add-quality-checks.md) for rules beyond the schema.
- [Write-audit-publish](../concepts/write-audit-publish.md) explains how failed validation keeps bad data out of published tables.
