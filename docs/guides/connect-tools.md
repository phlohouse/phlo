# Connect BI tools, SQL clients and engines

This guide connects tools that run outside the stack (Power BI, Tableau, Looker, Metabase, DBeaver, JDBC and Python clients, DuckDB, PyIceberg, Spark, Databricks and Snowflake) to a phlo lakehouse. `phlo connect` prints the values to type and the steps for each tool, and the Observatory **Connect** page shows the same.

## Before you start

- The stack is running (`phlo services start`).
- You run the commands in the project folder.
- For read-only sign-in on the SQL endpoint, query sign-in is on: `phlo services init --query-auth` (it turns on TLS too).

## 1. See what can connect

```bash
uv run phlo connect
```

The list shows each endpoint (the Trino SQL endpoint, the Iceberg REST catalogue, the object store, or a DuckLake catalogue), who can sign in and whether they can change data, and the tools that can use them. A tool that cannot connect says why.

## 2. Get the steps for a tool

```bash
uv run phlo connect powerbi
uv run phlo connect duckdb --show-secrets
```

Recipes name each password or key (for example `<TRINO_READER_PASSWORD>`) and never print it. `--show-secrets` fills them in from the project's secrets, on this machine only. Observatory never shows secret values.

BI tools and SQL clients go through Trino. Engines read Iceberg tables directly: they ask the catalogue where a table's files are and read them from the object store.

## 3. Give BI tools a read-only identity

Without query sign-in, Trino checks no password and every tool can change every table. With it on, tools sign in as `admin` until you add a read-only identity:

```bash
uv run phlo connect --reader on
```

This records `connect: {reader: true}` in `phlo.yaml`, generates `TRINO_READER_PASSWORD`, and recreates Trino so tools can sign in as `phlo-reader`, which can run `SELECT` and nothing else. `phlo connect --reader off` removes it. `phlo secrets rotate TRINO_READER_PASSWORD` changes the password.

## 4. Give engines a read-only catalogue

Iceberg clients such as Spark and PyIceberg read table files at the object store address the catalogue gives them, and the stack's own catalogue gives its internal one (`minio:9000`), which no machine outside the stack can reach. Turn on the read-only catalogue:

```bash
uv run phlo connect --catalog on
```

This records `connect: {catalog: true}` and starts `nessie-reader`: a second Nessie server on the same catalogue (port 10013 by default), whose rules allow only reads, and which gives tools the address the object store publishes on the host. Engine recipes use it as soon as it runs. `phlo connect --catalog off` removes it.

Tools still read table files with the object store's own keys, which can change files directly. Treat those keys like an administrator password.

When the tables are in your own bucket (see [Keep tables in your bucket](keep-tables-in-your-bucket.md)), tools read it at the bucket's own address with the project's own credential, and the stack's own catalogue works for them too, because the bucket has no separate internal address:

| Store | Tools sign in with | DuckDB reads files through | Spark and Databricks use |
| --- | --- | --- | --- |
| S3 (`provider: s3`) | `S3_ACCESS_KEY_ID` and `S3_SECRET_ACCESS_KEY` | DuckDB's own S3 support | `iceberg-aws-bundle`, `S3FileIO` |
| Cloud Storage (`provider: gcs`) | the service account key `GCS_SERVICE_ACCOUNT_KEY`, saved as a file (`GOOGLE_APPLICATION_CREDENTIALS`) | Python's `gcsfs` | `iceberg-gcp-bundle`, `GCSFileIO` |
| Azure (`provider: azure`) | the account key `AZURE_STORAGE_ACCOUNT_KEY` | Python's `adlfs` | `iceberg-azure-bundle`, `ADLSFileIO` |

DuckDB's own Cloud Storage support takes only HMAC keys and its Azure support reads `abfss://` only through the Data Lake API, so for those stores the DuckDB recipe is a few lines of Python that register the same filesystem phlo itself uses. Better than the project's credential: create an identity that may only list and read under the location and give tools that instead. Snowflake reaches an AWS bucket through an IAM role it assumes, a Cloud Storage bucket through a service account it creates, and an Azure container through an app you consent to; the Snowflake recipe shows the steps.

## 5. Reach the stack from another machine

Ports are published on `127.0.0.1`. For tools on other machines or in the cloud (Databricks, Snowflake, the Power BI service):

1. Set the host name tools use in `phlo.yaml`:

   ```yaml
   connect:
     host: lake.example.com
   env:
     NESSIE_READER_S3_ENDPOINT: https://lake.example.com:10001/
   ```

2. Run `phlo services init --publish-all-interfaces --force`, behind TLS and a firewall that lets the tools' addresses through.

## Trust the stack's certificates

With TLS on, each recipe says how its tool trusts the stack's certificate authority (`.phlo/certs/ca.crt`): a trust store path for JDBC tools, `SET ca_cert_file` for DuckDB, `ssl.cabundle` and `AWS_CA_BUNDLE` for PyIceberg, or the operating system's store for Power BI.

## What was checked

These recipes were run against a live stack: the Python `trino` client, the Trino JDBC driver, Metabase, DuckDB, PyIceberg and Spark 3.5 with Iceberg 1.10, with and without TLS and sign-in. The DuckDB, PyIceberg and Spark recipes were also run against tables in an Azure container (the Azurite emulator under Azure's own host names) and a Cloud Storage bucket (fake-gcs-server). Power BI, Tableau, Looker, Databricks and Snowflake follow their vendors' documentation for Trino and Iceberg REST catalogues and need accounts or Windows to try.

## Write your own

A package adds an endpoint with `get_connect_endpoints()` and a tool with `get_connect_clients()` on its resource provider. See [Plugin API](../reference/plugin-api.md) and [ADR 0118](../architecture/decisions/0118-connect-tools-outside-the-stack.md).
