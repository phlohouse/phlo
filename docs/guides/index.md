# How-to guides

Each guide has the steps for one job, in your own project. Read only the one you need. The order does not matter.

If you have not used Phlo before, these pages are the wrong place to start. Take [the course](../learn/index.md), or [try Phlo in ten minutes](../getting-started/first-pipeline.md).

## Get data in

| I want to | Guide |
| --- | --- |
| Load from an API | [Load from an API](connect-your-first-api.md) |
| Load from anything else that Python can read, or load past days | [Write a load in Python](ingest-data.md) |
| Load spreadsheets, documents, emails or logs | [Load files](load-files.md) |
| Load Excel forms that all have the same layout | [Load Excel workbooks](load-excel-workbooks.md) |
| Fetch only what changed since last time | [Load records by when they changed](data-intervals.md) |
| Add rows without updating, replace everything, or keep rejected rows | [Control how rows are written](control-how-rows-are-written.md) |
| Copy tables from Postgres, MySQL, SQL Server or another database | [Copy tables from another database](copy-tables-from-a-database.md) |
| Copy tables from Snowflake, BigQuery or Databricks | [Read from and deliver to warehouses](connect-warehouses.md) |
| Load events from Kafka | [Load messages from Kafka](load-from-kafka.md) |
| Use the Fivetran or Airbyte I already have | [Fivetran](sync-fivetran-connections.md), [Airbyte](sync-airbyte-connections.md) |

## Model and check it

| I want to | Guide |
| --- | --- |
| Stop bad rows | [Add quality checks](add-quality-checks.md) |
| Build tables with SQL | [Phlo Transform](transform-with-phlo-transform.md), which a puddle and a pond start with, or [dbt](transform-with-dbt.md), which a lake starts with. Both work on every stack |
| Bring my dbt project | [Adopt a dbt project](adopt-a-dbt-project.md) |
| Fix rows or make a table by hand | [Change tables with SQL](change-tables-with-sql.md) |
| See what a change to a model does, before it is live | [In a terminal](try-a-model-change.md), [in the browser](change-a-model.md) |
| Add, rename or drop a column | [Evolve a schema](evolve-a-schema.md) |
| Test my code without loading anything | [Test a project](test-a-project.md) |

## Use it

| I want to | Guide |
| --- | --- |
| Let a program read my tables | [Expose data](expose-data.md) |
| Connect Power BI, Tableau, DBeaver, Spark and others | [Connect BI tools, SQL clients and engines](connect-tools.md) |
| Give everybody the same number for revenue | [Define metrics](define-metrics.md) |
| Ask in plain words, and have descriptions and SQL drafted | [Ask phlo, with a model of your choice](ask-phlo.md) |
| Sort reviews, tickets and other texts with SQL | [Sort and read texts with SQL](ask-a-model-in-sql.md) |
| Explore in a notebook | [Use notebooks](use-notebooks.md) |
| Show people a page with charts that keeps itself up to date | [Write a report](write-reports.md) |
| Send somebody a file | [Export and send files](export-files.md) |

## Choose what it runs on

| I want to | Guide |
| --- | --- |
| Decide between a puddle, a pond and a lake | [Choose your stack](choose-your-stack.md) |
| Start a puddle or a pond | [Run a puddle or a pond](run-a-puddle-or-pond.md) |
| Have a puddle load while my computer is off | [Run a puddle on Fly.io](run-a-puddle-on-fly.md) |
| Let colleagues open a puddle's Observatory | [Share a puddle through Tailscale](share-a-puddle.md) |
| Move to a larger or smaller one | [Move between stacks](move-between-stacks.md) |
| Open the web interface | [Set up Observatory](set-up-observatory-locally.md) |
| Keep my tables in S3, Google Cloud or Azure | [Keep tables in your own bucket](keep-tables-in-your-bucket.md) |
| Keep my tables in ClickHouse | [Keep tables in ClickHouse](keep-tables-in-clickhouse.md) |
| Add Superset, Kafka, Hasura and other tools | [Add or remove a tool](add-a-tool.md) |
| Use another scheduler | [Airflow](run-phlo-on-airflow.md), [DBOS](run-phlo-on-dbos.md) |

## Keep it running

| I want to | Guide |
| --- | --- |
| Find out why something failed | [Monitor and debug](monitor-and-debug.md) |
| See what runs now, without a browser | [Watch your lakehouse in a terminal](watch-in-a-terminal.md) |
| Write down a problem, and who looks at it | [Keep track of a problem](track-an-incident.md) |
| Know what a table is built from, and what a change would break | [See what a table is built from](see-what-a-table-is-built-from.md) |
| Look up a `PHLO-` code | [Troubleshoot Phlo errors](troubleshoot-errors.md) |
| Repair a failed run | [Recover a failed run](recover-a-failed-run.md) |
| Get a message when something fails | [Send alerts](send-alerts.md) |
| Run Phlo on a server for other people | [Run in production](run-in-production.md) |
| Put a new version of my project live, and go back | [Put a version live](put-a-version-live.md) |
| Make a backup | [Back up and restore](back-up-and-restore.md) |
| Move to a newer Phlo | [Upgrade Phlo](upgrade-phlo.md) |
| Make a slow table faster, or free disk space | [Maintain a table](maintain-a-table.md) |
| Try a change on a copy of all tables | [Try changes on a branch](manage-catalog-branches-and-migrations.md) |
| Run Phlo from CI, cron or a program of my own | [Use Phlo in scripts](use-phlo-in-scripts.md) |
| Collect logs and timings of every service | [Add observability](add-observability.md) |

## Protect it

| I want to | Guide |
| --- | --- |
| Add sign-in, hide columns, open it to other machines | [Secure the stack](secure-the-stack.md) |
| Share passwords with my team safely | [Manage secrets](manage-secrets.md) |
| Say who owns a table, or group tables into a data product | [Govern a data product](govern-a-data-product.md) |
| Give everyone a website to look tables up | [Fill a data catalogue](fill-a-data-catalogue.md) |
| Delete old rows | [Delete data past its retention window](retain-data.md) |
| Show an auditor what happened | [Collect and verify evidence](collect-evidence.md) |

To add a feature to Phlo itself, [write a plugin](write-a-plugin.md).

## About the examples

Many guides use a table called `raw.events`. A function called `csv_events` loads it, and Phlo calls that load `dlt_events`. Put your own names in their place. If you would like to run an example exactly as it is written, [this page](../getting-started/first-pipeline.md) makes that table.

The commands are for a [lake](choose-your-stack.md#pick-a-stack), the default stack. On a puddle or a pond, write `phlo query "SELECT ..."` in place of `phlo trino query "SELECT ..."`, and leave `iceberg.` out of table names. The commands `phlo tables ...` do not exist there: `phlo duckdb tables` lists the tables, and `phlo query "SELECT column_name, data_type FROM information_schema.columns WHERE table_name = 'events'"` shows the columns of one.
