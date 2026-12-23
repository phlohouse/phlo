# Read from and deliver to warehouses

Phlo can copy tables from Snowflake, BigQuery or Databricks into your lakehouse, and copy finished tables back. You describe the warehouse once in `phlo.yaml`, then refer to it by name.

## Before you start

- A project with its services running.
- A user or service account in the warehouse for Phlo to sign in as. It needs to read the tables you copy from, and create tables in the schema you copy to.

Add the package for your warehouse, and `phlo-sling`, which does the copying:

```bash
uv add phlo-snowflake phlo-sling     # or phlo-bigquery, or phlo-databricks
```

## 1. Store the password or key

Run the line for your warehouse:

```bash
uv run phlo secrets set SNOWFLAKE_TOKEN       # a programmatic access token
uv run phlo secrets set BIGQUERY_KEY --stdin < service-account.json
uv run phlo secrets set DATABRICKS_TOKEN      # a personal access token
```

You refer to a secret as `${NAME}` in `phlo.yaml`, so the file never contains the value itself.

## 2. Describe the warehouse

Add it under `connections:` in `phlo.yaml`. This example has one of each type. Keep the one you need. You choose the name, here `warehouse`, `analytics` and `lakehouse`, from lower case letters, digits and `_`.

```yaml
connections:
  warehouse:
    type: snowflake
    account: acme-prod          # account identifier
    user: PHLO
    warehouse: LOAD_WH
    database: ANALYTICS
    schema: RAW
    role: LOADER
    token: ${SNOWFLAKE_TOKEN}   # or private_key: (PKCS#8 PEM), or password:
  analytics:
    type: bigquery
    project: acme-analytics
    dataset: raw
    location: EU
    key: ${BIGQUERY_KEY}        # or key_file:, or application_default: true
  lakehouse:
    type: databricks
    host: dbc-1234abcd-5678.cloud.databricks.com
    http_path: /sql/1.0/warehouses/abc123
    catalog: main
    schema: raw
    token: ${DATABRICKS_TOKEN}  # or client_id: and client_secret: for a service principal
```

Set exactly one way to sign in. Phlo never uses credentials it happens to find on your machine. For BigQuery, `application_default: true` allows that.

Check the settings, then connect and run a small test query:

```bash
uv run phlo connections list
uv run phlo connections test warehouse
```

The test runs inside the container that will load your data, so it shows whether that container can reach the warehouse. Add `--local` to test from your own machine instead.

### If the warehouse user cannot create stages

[Sling](https://docs.slingdata.io/connections/database-connections), the tool that copies the data, normally uploads files to a temporary area in the warehouse (a stage or a volume) and loads them from there. If your user may not create one, switch this off. Copying is then slower:

```yaml
connections:
  warehouse:
    type: snowflake
    # ...
    sling: {use_bulk: false}
```

This covers every copy to that connection, except a replication file you run with `phlo sling run --replication`. There, set it in the file under `defaults: target_options:`.

For BigQuery, the temporary area is a Google Cloud Storage bucket. Name it with `bucket:`. Anything else you put under `sling:` goes to Sling unchanged.

## 3. Copy a warehouse table into your lakehouse

Put the connection's name in `source_conn`:

```python
import phlo


@phlo.ingest.sling(
    stream_name="SALES.ORDERS",
    table_name="orders",
    source_conn="warehouse",
    group="sales",
    mode="incremental",
    primary_key="ORDER_ID",
    update_key="UPDATED_AT",
)
def orders(context):
    return None
```

To copy a table the other way, put the connection's name in `target_conn`.

## 4. Check each row as it is copied

To check every row against a schema, or to hide personal data with `pii`, read the table with dlt instead of Sling:

```python
import pandera.pandas as pa
import phlo
from dlt.sources.sql_database import sql_table
from phlo.connections import sqlalchemy_engine


class OrderSchema(pa.DataFrameModel):
    order_id: int
    customer: str
    amount: float


@phlo.ingest.dlt(
    table_name="orders",
    unique_key="order_id",
    group="sales",
    validation_schema=OrderSchema,
    partitioned=False,
)
def orders():
    return sql_table(
        credentials=sqlalchemy_engine("warehouse"),
        schema="SALES",
        table="ORDERS",
        backend="pyarrow",
        reflection_level="minimal",
    )
```

Keep `reflection_level="minimal"`. Without it, Snowflake's whole-number columns arrive as decimals and do not fit the `int` in the schema.

## 5. Send exports to a warehouse

An [export](export-files.md#4-store-the-passwords-of-the-destinations) writes files. To load those files into warehouse tables, use a destination of the form `connection://<name>/<schema>`. For BigQuery, the schema is a dataset:

```yaml
exports:
  destinations:
    acme_warehouse:
      to: connection://warehouse/ACME
      tables: {summary: ACME.MONTHLY_SUMMARY}   # optional renames
      mode: replace                              # or append
```

Each file goes to a table named `<export>_<output>`, unless you rename it with `tables`. With `mode: replace`, each run replaces the rows in the table. With `append`, each run adds rows, and sending the same run twice adds them once.

`uv run phlo exports test acme_warehouse` checks the connection without writing anything.

## Good to know

- If a connection's secret is missing, only the runs that use that connection fail.
- With a Databricks service principal, a Sling copy signs in with a token that lasts one hour, so a longer copy can fail.
- These three packages are a preview. They are tested against programs that imitate each warehouse, not against real Snowflake, BigQuery or Databricks accounts. Loading through a stage, volume or bucket is not tested at all.
- For another warehouse, a package can add its own connection type. [ADR 0134](../architecture/decisions/0134-named-warehouse-connections.md) describes how.
