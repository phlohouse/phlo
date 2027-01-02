# Glossary

The words that you meet in these pages, each in a sentence or two. A link leads to the page that explains it with an example.

![A domain holds pipelines and their assets. An asset writes a table, and a table offered to others is a data product. A job picks assets and starts runs.](../images/words-that-fit-together.svg)

## Words that phlo uses in its own way

| Word | Means |
| --- | --- |
| Asset | Something phlo can build, usually one table. `@phlo.ingest.dlt(table_name="orders")` makes the asset `dlt_orders`, which writes the table `raw.orders`. See [Assets, partitions, and schedules](assets-partitions-and-schedules.md). |
| Blocking check | A check that stops what comes next when it fails. The others only warn. |
| Capability | A job that some package has to do, such as storing tables or running queries. See [Packages and capabilities](plugins-and-capabilities.md). |
| Data product | What you offer to others: a table with an owner and a promise, or several such tables under one name. See [Governance and data products](governance-and-data-products.md). |
| Domain | Everything about one topic, such as sales: its loads, models, checks, metrics and reports. Each domain has a folder in `domains/`. See [One folder for each domain](how-phlo-works.md#one-folder-for-each-domain). |
| Evidence pack | One signed ZIP file with the audit log, the approvals and a description of the system. See [Evidence, audit, and compliance](evidence-audit-and-compliance.md). |
| Export | An asset that writes files, and can send them to someone. See [Export and send files](../guides/export-files.md). |
| Flo | The AI helper in Observatory. It answers questions about your lakehouse, writes SQL and drafts, and offers to do things for you. It is off until you choose a model. See [Flo, the AI helper](../guides/ask-flo.md). |
| Job | A set of assets that run together. |
| Go live, put live | New data or new code becomes what everyone reads or runs. |
| Lake, pond, puddle | The three stacks, from big to small. See [Choose your stack](../guides/choose-your-stack.md). |
| Lakehouse | Everything that phlo runs for you: the tables, the services and the code. A puddle is a lakehouse too. Elsewhere the word means files with a table format and a catalogue on top, so that they behave like a database. See [Warehouses, lakes and lakehouses](warehouses-lakes-and-lakehouses.md). |
| Observatory | phlo's web page, with your tables, runs and checks. |
| Package | What you install to get a tool, such as `phlo-trino`. See [Packages and capabilities](plugins-and-capabilities.md). |
| Pipeline | The code that loads data and changes it: the files in a domain's `ingest/` and `transform/`. |
| Plugin | The code in a package that adds something to phlo. You meet the word only when you [write one](../guides/write-a-plugin.md). |
| Private copy | A copy of the tables that phlo makes for you, to try a change or to check a run before it goes live. Nobody else reads it. |
| Problem | Something that needs a person: a load that failed, a check that fails, a late table, or what somebody reported. See [Keep track of a problem](../guides/keep-track-of-a-problem.md). |
| Project | The folder with your code and `phlo.yaml`. |
| Publish | To offer a table to others, with an owner and a promise. See [Governance and data products](governance-and-data-products.md). |
| Run | One time that phlo built one or more assets. It has a number, a start, an end and a result. |
| Service | A program that keeps running, such as Trino or Observatory. `phlo services status` lists yours. |
| Stack | The set of tools that store your tables, run your queries and start your loads. |
| Staging | The second copy of a project, where a team tries its code before production. |
| Tool | What you add to your stack, such as Trino or dbt. A tool that keeps running has a service. |

## Words from data engineering

| Word | Means |
| --- | --- |
| Atomic | It happens completely or not at all. See [Transactions and concurrent writes](transactions-and-concurrent-writes.md). |
| Backfill | Loading days that are in the past. |
| Batch | Loading everything that came in during a while, in one go. See [Batch and streaming](batch-and-streaming.md). |
| Branch | A second version of the tables that you make yourself, and can change without touching the real ones. |
| Bronze, silver, gold | Raw data, clean data, and answers. See [Bronze, silver and gold](bronze-silver-and-gold.md). |
| Catalogue | The list of tables, and of the files that belong to each. The code writes it as `catalog`. See [Files and table formats](files-and-table-formats.md). |
| CDC, change data capture | Reading each insert, update and delete from a database's own log. See [Full and incremental loads](full-and-incremental-loads.md#change-feed-cdc). |
| Compaction | Rewriting many small files into a few large ones. See [Partitioning and small files](partitioning-and-small-files.md#small-files). |
| Contract | The columns that you promise to keep, and who relies on them. See [Schema changes and contracts](schema-changes-and-contracts.md). |
| DAG | The drawing of what is made from what, without loops. See [Orchestration](orchestration.md). |
| Dimension | A table that describes things, such as customers. Also a word to group a metric by. See [Star schemas](star-schemas.md). |
| Downstream | Everything that is made from a table. See [Lineage](lineage.md). |
| ELT, ETL | Storing data before you change it, or after. See [ETL and ELT](etl-and-elt.md). |
| Fact | A table of events with numbers to add up, such as sales. See [Star schemas](star-schemas.md). |
| Freshness | How old the newest data in a table is. See [Freshness and service levels](freshness-and-service-levels.md). |
| Grain | What one row of a table is, such as "one item in an order". |
| Idempotent | You can do it twice and the result is the same as once. See [Retries without duplicates](retries-without-duplicates.md). |
| Incremental load | A load that copies only what is new or changed. See [Full and incremental loads](full-and-incremental-loads.md). |
| Label | A word that says what is in a column, such as `personal`. One rule can hide every column that has it. See [Hide everything with a label](../reference/access-policies.md#hide-everything-with-a-label). |
| Late data | Data that arrives after the day it belongs to was loaded. See [Late data](late-data.md). |
| Lineage | The map of which table is made from which. See [Lineage](lineage.md). |
| Merge | Writing rows so that a row with a known key replaces the old one. Also: bringing a branch back to the real tables. |
| Metric | A number with an exact definition, such as revenue. See [Metrics and the semantic layer](metrics-and-the-semantic-layer.md). |
| Model | A SQL file that builds one table from others. |
| Orchestrator | The program that starts everything in the right order and at the right time. See [Orchestration](orchestration.md). |
| Parquet | A kind of file that keeps each column together. See [Rows and columns](rows-and-columns.md). |
| Partition | One slice of a table, usually a day. See [Assets, partitions, and schedules](assets-partitions-and-schedules.md#partitions). |
| PII | Data that points to a person. See [Privacy and access](privacy-and-access.md). |
| Query engine | The program that answers SQL, such as Trino or DuckDB. See [How a query runs](how-a-query-runs.md). |
| RPO, RTO | How much data you may lose, and how long a repair may take. See [Backups and recovery](backups-and-recovery.md). |
| Schema | The columns of a table and their types. Also: a folder of tables in a database, such as `raw`. |
| Semantic layer | One list of all metrics and their rules. See [Metrics and the semantic layer](metrics-and-the-semantic-layer.md). |
| SLA, SLO, SLI | What you promise, what you aim for, and what you measure. See [Freshness and service levels](freshness-and-service-levels.md#promise-something). |
| Slowly changing dimension | A description that changes now and then, such as a customer's address. See [Slowly changing dimensions](slowly-changing-dimensions.md). |
| Snapshot | A version of a table at one moment. |
| Table format | What turns a set of files into a table with versions, such as Iceberg or DuckLake. See [Files and table formats](files-and-table-formats.md). |
| Unique key | The column that tells rows apart, such as an order number. |
| Upstream | Everything that a table is made from. See [Lineage](lineage.md). |
| WAP, write-audit-publish | Writing to a private copy, checking it, and only then putting it live. See [Write, audit, and publish](write-audit-publish.md). |

## Programs that phlo works with

| Name | What it does |
| --- | --- |
| Airflow, Dagster, DBOS | Start loads and models in order. You use one of them. |
| ClickHouse, DuckDB, Trino | Answer SQL queries |
| dbt, phlo-transform | Build tables from SQL files |
| dlt, Sling | Copy data into tables |
| Delta Lake, DuckLake, Iceberg | Table formats |
| MinIO, RustFS, SeaweedFS | Keep files, like Amazon S3 does, on your own machines |
| Nessie | Keeps the list of Iceberg tables, with branches |
| Pandera | Checks columns, types and allowed values |

If you change phlo itself, the exact words to use in the code are in [Domain vocabulary](../contributing/domain-vocabulary.md).
