# Domain glossary

What Phlo means by its main words: project, workflow, asset, table, job, run and Dataset. They are easy to mix up, and the docs, the commands and Observatory all use them in exactly this way.

For the names of tools and other terms, see the [reference glossary](../reference/glossary.md). The decision behind these words is in [ADR 0052](../architecture/decisions/0052-domain-vocabulary.md).

## How they fit together

```text
project
└── workflow modules (workflows/)          authored code
    └── declare assets                     executable lineage nodes
        ├── each asset writes or reads tables   physical storage
        └── assets are selected by jobs         orchestrator groupings
                └── a job launches runs         one execution each

table ──promote──▶ Dataset                 governed product over a table
```

- A **project** contains workflow modules.
- A **workflow** module declares one or more **assets**.
- An **asset** usually materialises one **table**. A table can exist without
  an asset (for example, a table created outside Phlo and found in the
  catalog).
- A **job** selects a set of assets. A **run** is one execution of a job or
  an asset selection.
- A **Dataset** is identified by a table and adds governance state to it. It
  is never the table itself.

## Core terms

### Table

A physical storage object in the lakehouse: an Iceberg or Delta table in a
catalog namespace, on a catalog branch. Tables are what queries read.
Observatory models a table as `ObservatoryTable`, which carries an optional
`asset_id` naming the asset that writes it.

### Asset

An executable node in the lineage graph. Discovery turns decorators in
workflow modules into `AssetSpec` objects
(`src/phlo/capabilities/specs.py`) with a key, group, kinds, dependencies,
checks, and run behaviour. Orchestrator adapters turn those specs into
runtime definitions, such as Dagster assets. An asset key names the asset,
not the table: `@phlo.ingest.dlt(table_name="orders")` produces the asset key
`dlt_orders`, which writes the table `raw.orders`.

### Dataset

A governed, published data product backed by a table. Core owns its identity,
workflow state, publication state, and readiness
([ADR 0051](../architecture/decisions/0051-dataset-authority.md)). Before
promotion a Dataset is a **candidate** with ID `candidate:<table_id>`; after
promotion its ID is `<table_id>`. Write "Dataset" with a capital D when you
mean this governed product, and "table" when you mean storage.

`@phlo.publish(table=...)` marks a table as a Dataset. It declares who owns the
table and who it is for; it does not copy or write anything, and it is not an
asset you can run. To copy a table to another database, see
[Expose data](../guides/expose-data.md).

### Workflow

Authored project code: the Python modules under the project's workflow path
(`workflows/` in the default template) that declare assets, checks, and their
settings (`workflows.<namespace>.settings` in `phlo.yaml`). Observatory's
workflow wizard writes new workflow modules into this path.

A workflow is a definition. It is never an execution; that is a run.

### Job

An orchestrator definition that selects a set of assets to execute together.
In the default stack these are Dagster jobs, defined in workflow modules or
shipped by packages (for example the Iceberg maintenance jobs in
`phlo-dagster`). `/api/v1/jobs` lists them, with the job name as
each item's `id`.

### Run

One execution of a job or an asset selection, with an ID, a status, start
and end times, and the assets it touched. `phlo materialize`, `phlo backfill`,
asset `cron` schedules, and the Dagster UI all launch runs. Run evidence
([ADR 0048](../architecture/decisions/0048-blessed-run-evidence-composition.md))
is the structured record of a run.

### Operation

A recorded platform action that is not a data run, such as a backup, a
restore, an upgrade, or table maintenance. Core keeps these in the durable
operation journal (`src/phlo/operations/journal.py`). Observatory also shows
WAP promotion reports as operations, read from its own operation journal.

### Pipeline

Not a Phlo domain object. Older presentation and API names used "pipeline"
for two unrelated concepts:

- The Observatory **Jobs** page lists jobs and their runs. Its existing
  `/pipelines/$jobName` URLs remain stable compatibility contracts.
- `ObservatoryDatasetProduction` describes a Dataset's production stages
  and latest operation. `ObservatoryDatasetPipeline`, the profile `pipeline`
  field, and the production `last_run` field were removed in 0.19.0.

New code should say job, run, or Dataset production stages. Do not add new
Phlo domain types, fields, or routes named "pipeline". Native provider concepts
such as DLT pipelines retain their provider terminology. The
[public name inventory](../reference/public-name-compatibility.md) records
replacements, removal releases, and retained contracts.

## Words with more than one meaning

| Word | Meaning to use | Other meaning in the codebase | How to tell them apart |
| --- | --- | --- | --- |
| publish | Data-plane materialisation through a publish-target provider (`publish_table`) | The Dataset publication transition (`draft → published → retired`) | Say "publish internally" or "publication transition" for the governance change, as ADR 0051 requires |
| workflow | Authored workflow modules | Dataset workflow state (`claimed → review → promoted` or `rejected`); Nessie branch workflows in the API | Say "Dataset workflow state" or "branch workflow" for the other senses |
| pipeline | None as a Phlo domain object | Legacy job URLs, deprecated Dataset production names, and native provider terms | Say "job" or "production stages" outside provider contracts |
| asset | Executable lineage node | The table an asset writes | Say "table" for storage |

## Related terms

- **Candidate**: a table not yet promoted to a Dataset, identified as
  `candidate:<table_id>`.
- **Branch**: a versioned catalog reference used to isolate, compare, merge, or
  publish table changes.
- **Check**: a quality validation attached to an asset, reported as a
  structured result.
- **Capability** and **provider**: a stable contract and the package component
  that fulfils it. See [plugins and capabilities](plugins-and-capabilities.md).
