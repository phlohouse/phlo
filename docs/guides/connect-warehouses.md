# Read from and deliver to warehouses

Most companies already keep their data in a cloud warehouse: Snowflake, BigQuery or Databricks. Phlo can read tables from one into the lakehouse, and deliver tables back into one, with the warehouse named once in `phlo.yaml`. Sling, dlt and export deliveries all use that one name, and its credentials stay in the project's secrets.

Connections are off until `phlo.yaml` names one.

## Before you start

- A project created with `phlo init`, with its stack running.
- The package for your warehouse: `uv add phlo-snowflake`, `uv add phlo-bigquery` or `uv add phlo-databricks` (or the `phlo[snowflake]`, `phlo[bigquery]` and `phlo[databricks]` extras). Add `phlo-sling` too to read with Sling or to deliver exports.
- A user or service account the warehouse lets phlo sign in as, with read access to the tables you read and create-table rights in the schema you deliver to.

## 1. Keep the credential in secrets

```bash
uv run phlo secrets set SNOWFLAKE_TOKEN       # a programmatic access token
uv run phlo secrets set BIGQUERY_KEY --stdin < service-account.json
uv run phlo secrets set DATABRICKS_TOKEN      # a personal access token
```

A `${NAME}` anywhere in a connection's settings is read from these secrets, so `phlo.yaml` holds no credential.

## 2. Name the warehouse

Add it under `connections:` in `phlo.yaml`. The name is yours (lower case, letters, digits and `_`); `type` picks the package that serves it, and the other keys are its settings.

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

Each type asks for exactly one way to sign in and refuses settings it does not know, so a typo fails before anything connects. Nothing falls back to credentials found on the machine: BigQuery uses the environment's Google credentials only when you set `application_default: true`.

Check every connection's settings and secrets without connecting, then connect to one and run a trivial query:

```bash
uv run phlo connections list
uv run phlo connections test warehouse
```

`phlo connections test` runs inside the orchestrator container, where pipelines run; add `--local` to run it on this machine instead.

### Settings Sling needs

`sling:` passes extra [Sling connection properties](https://docs.slingdata.io/connections/database-connections) through as written. Sling loads warehouses in bulk through a stage, volume or bucket by default; when the user may not create one, turn bulk loading off:

```yaml
connections:
  warehouse:
    type: snowflake
    # ...
    sling: {use_bulk: false}
```

phlo carries `use_bulk: false` into every write to that connection, from assets, `phlo sling run` and export deliveries. A replication YAML file you run with `phlo sling run --replication` sets it under `defaults: target_options:` itself. BigQuery bulk loads stage files in a Google Cloud Storage bucket, named with `bucket:`.

## 3. Read a warehouse table with Sling

`source_conn` takes the connection's name:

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

`target_conn` takes a connection's name the same way, so an asset can also copy a table into a warehouse. Ad hoc, `phlo sling run --source warehouse --stream SALES.ORDERS --target ...` works too.

## 4. Read a warehouse table with dlt

`phlo.connections.sqlalchemy_engine` gives dlt's SQL source an engine signed in with the connection's settings:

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

`reflection_level="minimal"` lets the validation schema decide column types. With full reflection, Snowflake's integer columns (`NUMBER(38,0)`) arrive as decimals, and the lakehouse table refuses to narrow them to the schema's `int`.

## 5. Deliver exports into a warehouse

A `connection://<name>/<schema>` destination loads each CSV or Parquet output of an [export](deliver-exports.md) into a table of that schema (for BigQuery, that dataset) through Sling:

```yaml
exports:
  destinations:
    acme_warehouse:
      to: connection://warehouse/ACME
      tables: {summary: ACME.MONTHLY_SUMMARY}   # optional renames
      mode: replace                              # or append
```

By default each output lands in `<export>_<output>`. `replace` swaps each table's rows for the run's; `append` adds them, tagged with `_phlo_export_run` and `_phlo_export_row` and merged on that pair, so delivering the same run again adds nothing. `phlo exports test acme_warehouse` runs the connection's probe and writes nothing.

## How it works

The `connection_type` capability turns a connection into what each engine needs: Sling properties, a SQLAlchemy engine, and a probe. Each warehouse package provides one type; core names none, so another package can add a type (Redshift, Postgres outside the stack) the same way. `phlo.yaml` wins over an environment variable of the same name, and a connection is read only when something names it, so one connection's missing secret never stops another's run.

A Databricks service principal signs in with OAuth. Sling takes tokens only, so phlo asks the workspace for an access token (valid for an hour) when a Sling run starts.

## Tested against emulators

phlo's live tests run each warehouse against an emulator, in a fresh lakehouse, under the vendor's own host names: fakesnow for Snowflake, goccy's BigQuery emulator, and a DuckDB-backed emulator of Databricks' SQL warehouse protocol. They prove reads with Sling and dlt, `phlo sling run` and export deliveries, but not each vendor's bulk loading paths, which the emulators lack. The packages are preview until they have run against real accounts.
