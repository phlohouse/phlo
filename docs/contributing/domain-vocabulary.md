# Domain vocabulary

What Phlo means by its main words: project, domain, pipeline, asset, table, data product, job and run. The docs, the commands, the API and Observatory all use them in exactly this way.

This page is for people who change Phlo itself. For what the words in the docs mean, see the [glossary](../concepts/glossary.md). The decision behind these words is in [ADR 0223](../architecture/decisions/0223-one-folder-for-each-domain.md).

## How they fit together

![A domain holds pipelines and their assets. An asset writes a table, and a table offered to others is a data product. A job picks assets and starts runs.](../images/words-that-fit-together.svg)

- A **project** contains **domains**, one folder for each topic.
- A domain contains **pipelines**, and the checks, metrics, reports and exports
  that use their data.
- A pipeline declares one or more **assets**.
- An **asset** usually writes one **table**. A table can exist without
  an asset (for example, a table created outside Phlo and found in the
  catalog).
- A **job** selects a set of assets. A **run** is one execution of a job or
  an asset selection.
- A **data product** is what a domain offers to others. It adds an owner, a
  promise and a state to a table. It is never the table itself.

## Core terms

### Domain

Everything about one topic, such as sales. In a project it is the folder
`domains/<name>/`, with a part for each kind of file: `ingest/`, `transform/`,
`checks/`, `metrics/`, `reports/`, `exports/` and `schemas.py`
(`src/phlo/project_layout.py`). Each asset has a domain too, which
`src/phlo/domains.py` works out
([ADR 0222](../architecture/decisions/0222-every-table-has-a-domain.md)).

### Table

A physical storage object in the lakehouse: an Iceberg or Delta table in a
catalog namespace, on a catalog branch. Tables are what queries read.
Observatory models a table as `ObservatoryTable`, which carries an optional
`asset_id` naming the asset that writes it.

### Asset

An executable node in the lineage graph. Discovery turns decorators in
pipeline modules into `AssetSpec` objects
(`src/phlo/capabilities/specs.py`) with a key, group, kinds, dependencies,
checks, and run behaviour. Orchestrator adapters turn those specs into
runtime definitions, such as Dagster assets. An asset key names the asset,
not the table: `@phlo.ingest.dlt(table_name="orders")` produces the asset key
`dlt_orders`, which writes the table `raw.orders`.

### Data product

What a domain offers to others. There are two kinds, and the Data products page
lists both:

- A table that code declares with `@phlo.publish(table=...)`. Core owns its
  identity, review state, publication state and readiness
  ([ADR 0051](../architecture/decisions/0051-dataset-authority.md)). Before
  promotion it is a **candidate** with ID `candidate:<table_id>`; after
  promotion its ID is `<table_id>`.
- Several tables under one name, made in Observatory.

`@phlo.publish` says who the table is for. It does not copy or write anything,
and it is not an asset you can run. To copy a table to another database, see
[Expose data](../guides/expose-data.md).

### Pipeline

Code that loads data and changes it: the files in a domain's `ingest/` and
`transform/`. The Python modules declare assets, and their settings are in
`pipelines.<namespace>.settings` in `phlo.yaml`. `phlo pipeline create` and
Observatory's **Add a source** write new ones.

A pipeline is a definition. It is never an execution; that is a run. A tool can
have pipelines of its own, such as those of dlt. Name the tool when you mean
one of them.

### Job

An orchestrator definition that selects a set of assets to execute together.
In the default stack these are Dagster jobs, defined in pipeline modules or
shipped by packages (for example the Iceberg maintenance jobs in
`phlo-dagster`). `/api/v1/jobs` lists them, with the job name as
each item's `id`.

### Run

One execution of a job or an asset selection, with an ID, a status, start
and end times, and the assets it touched. `phlo run`, `phlo backfill`,
asset `cron` schedules, and the Dagster UI all launch runs. Run evidence
([ADR 0048](../architecture/decisions/0048-blessed-run-evidence-composition.md))
is the structured record of a run.

### Operation

A recorded platform action that is not a data run, such as a backup, a
restore, an upgrade, or table maintenance. Core keeps these in the durable
operation journal (`src/phlo/operations/journal.py`). Observatory also shows
WAP promotion reports as operations, read from its own operation journal.

## Words with more than one meaning

| Word | Meaning to use | Other meaning in the codebase | How to tell them apart |
| --- | --- | --- | --- |
| publish | Data-plane materialisation through a publish-target provider (`publish_table`) | The publication transition of a data product (`draft → published → retired`) | Say "publish internally" or "publication transition" for the governance change, as ADR 0051 requires |
| pipeline | Code in a domain that loads and transforms | A tool's own pipelines, such as those of dlt, and the name Dagster's API gives to jobs | Name the tool |
| asset | Executable lineage node | The table an asset writes | Say "table" for storage |

## Words we no longer use

| Word | Say |
| --- | --- |
| workflow | domain for the folder, pipeline for the code, job for what a schedule starts |
| Dataset | data product for what is offered, table for what is stored |
| materialize, as a command | run |

These words stay where another tool uses them for something of its own, such as
GitHub's workflows, BigQuery's datasets and Dagster's materializations.
`scripts/check_vocabulary.py` finds the others.

## Related terms

- **Candidate**: a table not yet promoted to a data product, identified as
  `candidate:<table_id>`.
- **Branch**: a versioned catalog reference used to isolate, compare, merge, or
  publish table changes.
- **Check**: a quality validation attached to an asset, reported as a
  structured result.
- **Capability** and **provider**: a stable contract and the package component
  that fulfils it. See [plugins and capabilities](../concepts/plugins-and-capabilities.md).
