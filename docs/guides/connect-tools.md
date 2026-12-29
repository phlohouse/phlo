# Connect BI tools, SQL clients and engines

`phlo connect` tells you what to type into Power BI, Tableau, Looker, Metabase, DBeaver, Spark, Databricks, Snowflake and other tools so that they can read your tables. Observatory shows the same on its **Connect** page.

## Before you start

On a pond or a lake, the services must be running (`uv run phlo services start`). A puddle needs none, but load a table first. Run the commands in your project's folder.

## 1. See what can connect

```bash
uv run phlo connect
```

This lists every tool, and what it connects to in your project. If a tool cannot connect, it says why and what would make it possible.

What your stack has decides how a tool connects:

| Tool | Puddle and pond | Lake |
| --- | --- | --- |
| Power BI, Tableau, Metabase | Reads the files, with a DuckDB connector made by MotherDuck | Sends SQL to Trino |
| DBeaver, JDBC, Python | Reads the files, with the DuckDB driver | Sends SQL to Trino |
| DuckDB | Reads the files | Reads the files |
| Looker | Cannot connect | Sends SQL to Trino |
| PyIceberg, Spark, Databricks, Snowflake | Cannot connect | Read the files |

Looker needs a SQL server, and the last row reads only Iceberg tables. A puddle and a pond have neither. You can still [send a copy](export-files.md) to a database or warehouse that those tools read, or move the project with `uv run phlo migrate stack lake`.

## 2. Get the steps for a tool

```bash
uv run phlo connect powerbi
uv run phlo connect duckdb --show-secrets
```

The steps show a placeholder for each password, such as `<TRINO_READER_PASSWORD>`. Add `--show-secrets` to fill in the real ones. The Connect page of Observatory has a button for that while only your own computer can open it.

The next section is about a puddle or a pond. For a lake, go on with step 3.

## Tools on a puddle or a pond

There is no SQL server here. A tool uses DuckDB to open the lakehouse itself: the catalogue, and the files behind it. That has consequences:

- **phlo's rules do not apply.** Roles, hidden columns and row rules work in Observatory and in phlo's own queries. A tool that opens the files sees every table in full. The steps make each tool read-only, but the person using it can change that. Give this only to people who may see everything. For others, [send a file](export-files.md) or use a lake.
- **A puddle works on one computer.** Its catalogue is a file in the project's folder, so the tool must run on the same machine. A pond keeps its catalogue in PostgreSQL and its files in a bucket, so a tool on another machine can reach it once you [let it in](#5-connect-from-another-machine).
- **The tool's DuckDB must be new enough.** An older one stops with a message about the catalogue version. The steps name the version you need.

A pond needs a password for its catalogue and keys for its files, and most tools have no field for them. So the steps begin with a few lines of SQL that you run once in the DuckDB command line. DuckDB then remembers the connection under a name, such as `phlo_shop_1f0c22ab`, and the tool opens that name. DuckDB keeps it in `.duckdb/stored_secrets` in your home folder, and does not encrypt it. Run the lines again after you change a password.

## 3. Stop SQL tools from changing data on a lake

To begin with, Trino asks for no password, and any tool can change or delete tables. Turn on passwords, then add an account that can only read:

```bash
uv run phlo services init --query-auth
uv run phlo services restart
uv run phlo connect --reader on
```

Run `phlo connect` for your tool again. It now shows the account `phlo-reader`. To remove the account, use `--reader off`. To change its password, run `uv run phlo secrets rotate TRINO_READER_PASSWORD`.

## 4. Let Spark, PyIceberg and similar tools read the files

These tools ask the catalogue where a table's files are. phlo's own catalogue answers with an address that works only inside its containers. Turn on a second, read-only catalogue that answers with an address your tools can use:

```bash
uv run phlo connect --catalog on
```

This starts a service called `nessie-reader` on port 10013. Run `phlo connect` for your tool again to see the new steps. To remove it, use `--catalog off`.

The tools also need the keys to the file storage, and those keys can change and delete files. Treat them like an administrator's password.

### If your tables are in your own bucket

You do not need the second catalogue. The tools read [your bucket](keep-tables-in-your-bucket.md) at its normal address. It is safest to create a separate key for them that can only list and read. What each kind of storage needs:

| Store | Tools sign in with | DuckDB reads files through | Spark and Databricks use |
| --- | --- | --- | --- |
| S3 (`provider: s3`) | `S3_ACCESS_KEY_ID` and `S3_SECRET_ACCESS_KEY` | DuckDB's own S3 support | `iceberg-aws-bundle`, `S3FileIO` |
| Cloud Storage (`provider: gcs`) | the service account key `GCS_SERVICE_ACCOUNT_KEY`, saved as a file (`GOOGLE_APPLICATION_CREDENTIALS`) | Python's `gcsfs` | `iceberg-gcp-bundle`, `GCSFileIO` |
| Azure (`provider: azure`) | the account key `AZURE_STORAGE_ACCOUNT_KEY` | Python's `adlfs` | `iceberg-azure-bundle`, `ADLSFileIO` |

For Google and Azure, `phlo connect duckdb` prints a few lines of Python instead of SQL. Snowflake needs its own permission on the bucket, and `phlo connect snowflake` shows how to give it.

## 5. Connect from another machine

By default only your own machine can connect. For a tool on another machine or in the cloud:

1. On a lake, turn on passwords (step 3). Set up a firewall that lets only those tools in.
2. In `phlo.yaml`, set the name that other machines use to reach this one:

   ```yaml
   connect:
     host: lake.example.com
   env:
     NESSIE_READER_S3_ENDPOINT: https://lake.example.com:10001/ # only on a lake
   ```

3. Run `uv run phlo services init --publish-all-interfaces --force`, then `uv run phlo services start`.

## If a tool does not trust the certificate

Turning on passwords also encrypts the connection, with a certificate that phlo made itself. Your tool has to be told to trust it. The steps from `phlo connect` say how, and the file to trust is `.phlo/certs/ca.crt`.

## Which tools are tested

On a lake, the steps for Python, JDBC, Metabase, DuckDB, PyIceberg and Spark 3.5 have been run against a real phlo project.

On a puddle and a pond, the steps for Python, JDBC, Metabase and DuckDB have been run, and on a puddle those for DBeaver too. Power BI and Tableau themselves have not been tried. The SQL for Tableau was run through the DuckDB JDBC driver, and the address for Power BI through the DuckDB ODBC driver on Linux.

The steps for Looker, Databricks and Snowflake, and those for Power BI and Tableau on a lake, follow each vendor's documentation and have not been tried.

To add a tool of your own to the list, see [Plugin API](../reference/plugin-api.md) and [ADR 0118](../architecture/decisions/0118-connect-tools-outside-the-stack.md) and [ADR 0184](../architecture/decisions/0184-tools-connect-through-what-the-stack-has.md).
