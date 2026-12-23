# Connect BI tools, SQL clients and engines

`phlo connect` tells you what to type into Power BI, Tableau, Looker, Metabase, DBeaver, Spark, Databricks, Snowflake and other tools so that they can read your tables. Observatory shows the same on its **Connect** page.

## Before you start

The services must be running (`uv run phlo services start`). Run the commands in your project's folder.

## 1. See what can connect

```bash
uv run phlo connect
```

This lists every tool, and says why if one cannot connect to your project.

## 2. Get the steps for a tool

```bash
uv run phlo connect powerbi
uv run phlo connect duckdb --show-secrets
```

The steps show a placeholder for each password, such as `<TRINO_READER_PASSWORD>`. Add `--show-secrets` to fill in the real ones.

Tools for charts and SQL, such as Power BI and DBeaver, send their queries to Trino. Tools that process data themselves, such as Spark and Snowflake, read the table files directly. Steps 3 and 4 make each kind read-only.

## 3. Stop SQL tools from changing data

To begin with, Trino asks for no password, and any tool can change or delete tables. Turn on passwords, then add an account that can only read:

```bash
uv run phlo services init --query-auth
uv run phlo services restart
uv run phlo connect --reader on
```

Run `phlo connect` for your tool again. It now shows the account `phlo-reader`. To remove the account, use `--reader off`. To change its password, run `uv run phlo secrets rotate TRINO_READER_PASSWORD`.

## 4. Let Spark, PyIceberg and similar tools read the files

These tools ask the catalog where a table's files are. Phlo's own catalog answers with an address that works only inside its containers. Turn on a second, read-only catalog that answers with an address your tools can use:

```bash
uv run phlo connect --catalog on
```

This starts a service called `nessie-reader` on port 10013. Run `phlo connect` for your tool again to see the new steps. To remove it, use `--catalog off`.

The tools also need the keys to the file storage, and those keys can change and delete files. Treat them like an administrator's password.

### If your tables are in your own bucket

You do not need the second catalog. The tools read [your bucket](keep-tables-in-your-bucket.md) at its normal address. It is safest to create a separate key for them that can only list and read. What each kind of storage needs:

| Store | Tools sign in with | DuckDB reads files through | Spark and Databricks use |
| --- | --- | --- | --- |
| S3 (`provider: s3`) | `S3_ACCESS_KEY_ID` and `S3_SECRET_ACCESS_KEY` | DuckDB's own S3 support | `iceberg-aws-bundle`, `S3FileIO` |
| Cloud Storage (`provider: gcs`) | the service account key `GCS_SERVICE_ACCOUNT_KEY`, saved as a file (`GOOGLE_APPLICATION_CREDENTIALS`) | Python's `gcsfs` | `iceberg-gcp-bundle`, `GCSFileIO` |
| Azure (`provider: azure`) | the account key `AZURE_STORAGE_ACCOUNT_KEY` | Python's `adlfs` | `iceberg-azure-bundle`, `ADLSFileIO` |

For Google and Azure, `phlo connect duckdb` prints a few lines of Python instead of SQL. Snowflake needs its own permission on the bucket, and `phlo connect snowflake` shows how to give it.

## 5. Connect from another machine

By default only your own machine can connect. For a tool on another machine or in the cloud:

1. Turn on passwords (step 3), and set up a firewall that lets only those tools in.
2. In `phlo.yaml`, set the name that other machines use to reach this one:

   ```yaml
   connect:
     host: lake.example.com
   env:
     NESSIE_READER_S3_ENDPOINT: https://lake.example.com:10001/
   ```

3. Run `uv run phlo services init --publish-all-interfaces --force`, then `uv run phlo services start`.

## If a tool does not trust the certificate

Turning on passwords also encrypts the connection, with a certificate that Phlo made itself. Your tool has to be told to trust it. The steps from `phlo connect` say how, and the file to trust is `.phlo/certs/ca.crt`.

## Which tools are tested

The steps for Python, JDBC, Metabase, DuckDB, PyIceberg and Spark 3.5 have been run against a real Phlo project. The steps for Power BI, Tableau, Looker, Databricks and Snowflake follow each vendor's documentation and have not been tried.

To add a tool of your own to the list, see [Plugin API](../reference/plugin-api.md) and [ADR 0118](../architecture/decisions/0118-connect-tools-outside-the-stack.md).
