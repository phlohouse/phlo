# WAP Failure Lab

A runbook-style Phlo lakehouse that exists to answer one question: when a
Write-Audit-Publish run misbehaves - bad data, flaky sources, schema drift,
racing partitions - what exactly happens to the branch, the report in
`.phlo/wap-reports/`, and main?

Six scripted scenarios each drive `phlo materialize`, inspect the WAP report
(schema `phlo.wap_report.v2`), query Trino counts, and inspect Nessie refs.
Every intentional failure fixture breaks exactly one named invariant, and the
container-free pytest suite proves it.

The project owns its uv environment and deterministic fixtures. It does not
depend on another example's runtime state.

## Illustrated end-to-end guide

Open [the annotated workflow guide](guide/index.html) in a browser to follow the complete pipeline, with actual input/output examples, check failures and recorded WAP reports. See [guide instructions](guide/README.md) for offline use and source files.


## What it exercises

| Area | Coverage |
|---|---|
| Ingestion | One core dataset (`sensor_batches`: batch_id, sensor_id, reading_value, recorded_at, batch_date, quality_flag) ingested by two assets from the same reader and contract: `dlt_sensor_batches` (strict/blocking) and `dlt_sensor_batches_relaxed` (`strict_validation=False`) |
| WAP branch lifecycle | Branch creation per launch, promotion merging to main, post-promotion cleanup, retained branches for failed runs, failed-run retention (retention expiry itself is not exercised) |
| Quality | Pandera contract (not-null, bounds, flags) plus domain checks `assert_batch_ids_unique` and `assert_recordings_near_partition`; blocking versus warning semantics are the central lesson |
| Retry | Env-or-file armed one-shot source failure with a durable attempt counter file; asset declares `max_retries=3` |
| Schema change | Additive optional column `reading_quality_score`; old rows stay NULL, old readers unaffected |
| Concurrency | Overlapping submissions on distinct branches with disjoint ids; conflicts retain recovery branches |
| Transforms | One minimal dbt model `batch_summary` (count per sensor) proving downstream only ever sees promoted rows |
| Data plane | Blessed Iceberg stack (MinIO + Nessie + Trino), WAP branch promotion |

## Layout

```text
scripts/generate_fixtures.py    deterministic scenario batches under generated-data/scenarios/
scripts/run_scenario.py         drives one scenario end to end and asserts outcomes
scripts/inspect_branches.py     lists pipeline-run-* refs older than N minutes
scenarios/<name>/SCENARIO.md    steps + expected outcome per scenario
workflows/ingest/batches.py     strict + relaxed ingestion assets over the inbound staging dir
workflows/schemas/contracts.py  SensorBatchSchema incl. optional reading_quality_score
workflows/quality/validators.py domain checks following the quality_checks protocol
workflows/retry/transient.py    transient failure injection + attempt counter
workflows/schedules/lab.py      three stopped schedules
workflows/transforms/dbt/       single-model dbt project (batch_summary)
tests/                          fast deterministic container-free suite
```

The pipeline reads ONLY `generated-data/inbound/`. WAP launches execute inside
the Dagster service where CLI-side environment variables do not reach assets,
so `run_scenario.py` stages the chosen scenario's files into inbound before
each launch; `generate_fixtures.py` defaults inbound to the valid_publish
batch.

## Run the lakehouse

Use a full Phlo repository checkout and keep this example in its original
directory. The locked environment installs Phlo and its providers from relative
editable source paths in that checkout.

From this directory:

```bash
uv sync --locked --group dev
uv run python scripts/generate_fixtures.py
uv run pytest -q
uv run ruff check .
```

Start the platform:

```bash
uv run phlo services init --force --no-dev --profile observability
uv run phlo services start --build
uv run phlo services start --profile observability
uv run phlo doctor
```

Run scenarios (in this order for a fresh catalog):

```bash
uv run python scripts/run_scenario.py valid_publish      # clean promote
uv run python scripts/run_scenario.py quality_failure    # fail-closed evidence
uv run python scripts/run_scenario.py retry_recovery     # fail once, recover
uv run python scripts/run_scenario.py schema_change      # additive migration
uv run python scripts/run_scenario.py concurrent_runs    # overlapping submissions
uv run python scripts/run_scenario.py warning_only       # non-blocking lesson
```

Inspect results:

```bash
uv run python scripts/inspect_branches.py --older-than-minutes 60
uv run phlo trino --execute 'SELECT count(*), count(DISTINCT batch_id) FROM iceberg.raw.sensor_batches'
uv run phlo catalog tables
```

## Expected results

Fixture counts (byte-stable across regenerations):

| Scenario file | Partition | Rows | Flavor |
|---|---|---|---|
| valid_publish/batches-2026-08-20 | 2026-08-20 | 12 | clean baseline (s-001..s-004 x3) |
| quality_failure/batches_null_reading | 2026-08-20 | 6 | b-1004 has null reading_value |
| quality_failure/batches_duplicate_batch_id | 2026-08-20 | 7 | b-2003 appears twice |
| retry_recovery/batches-2026-08-22 | 2026-08-22 | 10 | clean; failure injected at runtime |
| schema_change/batches-2026-08-23 | 2026-08-23 | 8 | carries reading_quality_score |
| concurrent_runs/partition_a | 2026-08-20 | 12 | s-101..s-104, b-6001..b-6012 |
| concurrent_runs/partition_b | 2026-08-21 | 8 | s-201..s-204, b-7001..b-7008 |
| warning_only/batches_stale-2026-08-24 | 2026-08-24 | 7 | recorded 23 days before partition |

Live outcomes asserted by `run_scenario.py`:

- valid_publish: report `promoted` with `target_hash_after != target_hash_before`;
  main gains exactly 12 rows; branch removed after promotion; rebuilding
  `batch_summary` yields batch_count 3 per sensor.
- quality_failure: Dagster run fails on the strict contract; main row count and
  ref hash unchanged; report retained with a `dagster_run_id`; violating branch
  still present for audit.
- retry_recovery: attempt counter file reads exactly `2`; report `promoted`;
  main gains exactly 10 rows; branch gone.
- schema_change: optional `reading_quality_score` is
  present; every pre-change row has NULL score; partition gains 8 rows.
- concurrent_runs: both launches precede report polling and use different
  branches. At least one publishes; each successful batch adds its exact row
  count and removes its branch. A failed batch adds zero rows and retains its
  branch. Existing rows remain accounted for.
- warning_only: relaxed run succeeds despite its failed check; the relaxed
  table gains 7 rows ON MAIN. Under the neutral severity contract (ADR 0048 /
  #817) the WARN-only failure is non-blocking, so the promotion sensor merges
  the branch and the report ends `promoted` with `passed_with_warnings`
  aggregate quality evidence (severity `warn`, not blocking). See
  scenarios/warning_only/SCENARIO.md - warnings are durable evidence, never a
  promotion gate.

## Append semantics and repeat runs

These assets append physical rows. Run this sequence once against a fresh,
isolated catalog. Repeating a successful fixture adds its rows again; retries
here fail before the source yields any data and do not prove replay safety
after a committed write. The optional score column may exist from initial
creation; the schema scenario checks new values and preservation of old rows.

For current-checkout development, activate the repository environment before
running the scripts. The runner invokes `phlo` and `dbt` from PATH directly;
`PHLO_EXECUTABLE` and `DBT_EXECUTABLE` can select absolute executable paths.
It never resolves the example's pinned git dependencies in a nested `uv run`.
Set `TRINO_HOST` and `TRINO_PORT` for host-side queries and dbt builds. The
Dagster worker must use the same checkout and shared staged fixture directory.

## Expected failures

Each labeled fixture breaks exactly ONE invariant, proven by
tests/test_wap_failure_lab.py:

- `batches_null_reading`: null reading_value fails the blocking Pandera
  contract; uniqueness and staleness checks stay green.
- `batches_duplicate_batch_id`: b-2003 repeated fails
  `assert_batch_ids_unique`; contract and staleness stay green.
- `batches_stale`: recordings 23 days before their partition fail
  `assert_recordings_near_partition` (> 7-day window); contract passes -
  which is what makes it the warning_only fixture.
- The transient failure is not a fixture but an injected runtime fault
  (attempt 1 of an armed run raises once).

To reproduce the strict fail-closed path live:
`run_scenario.py quality_failure`.

## Schedules

Three schedules register with Dagster, all STOPPED so an example checkout never
launches work unexpectedly:

| Schedule | Cron | Job |
|---|---|---|
| hourly relaxed feed | `10 * * * *` | re-ingest staged batches without blocking checks |
| daily batch ingestion | `30 2 * * *` | strict ingest of the current inbound staging |
| weekly reconciliation | `0 4 * * 1` | full WAP pass over every asset |

Asset settings are justified by behavior: max_retries=3 with a 5-second delay
on the strict asset absorbs transient source outages (retry_recovery); append
writes preserve each delivery as raw evidence; identity partitioning by
batch_date gives exact per-partition count assertions.

## Profile maturity

Blessed Iceberg stack (MinIO + Nessie + Trino). CI-first: pytest needs no
containers because reports, validators, retries, and concurrency are exercised
as pure functions against synthetic payloads copied from the real report
schema.

## Platform requirements and known semantics

Requires the standard phlo platform images matching the other examples.
Temporal contract fields are typed natively (DLT normalizes ISO-8601 during
staging); batch_date becomes a timestamptz daily identity partition.

### Evidence boundaries

The runner correlates each WAP report to the exact logical run ID returned by
`phlo materialize --json`. Missing and unfinished reports fail the scenario.
The happy path exports the exact logical run's durable ingestion report to
`.phlo/lab-run-evidence/` and requires input, staged, output, lineage, artifact,
snapshot, quality, and catalog evidence. Runner and worker must share the
same evidence store configuration. It runs `dbt build` and compares its complete aggregate with SQL
against main. This separate dbt invocation has no shared WAP run identity;
it does not claim integrated transformation evidence in the WAP report.
Concurrent same-table commits may conflict safely even with disjoint batch
IDs. Submissions overlap before polling; this does not force a particular
scheduler interleaving or require both catalog commits to succeed.

Failed Dagster runs must terminalize with retained branches. WARN-only checks
remain non-blocking evidence while the WAP branch still isolates publication.
Reference inspection uses `NessieResource` because the Iceberg REST catalog
interface does not enumerate branches. CLI launches submit work to the Dagster
service, so fixtures and retry markers must be visible to that worker.

## Dataset constraint demonstration

Run the separate [constraint demonstration](scripts/constraints_demo.py) from
the **Phlo repository root**, not this example directory. It uses the root
development environment and starts disposable Trino 477, Nessie 0.108.3,
MinIO, and PostgreSQL containers. Docker must be running. It does not contact
this example's existing services or require its generated fixtures.

```bash
make setup
uv run --locked python examples/lakehouses/wap-failure-lab/scripts/constraints_demo.py \
  --output .amp/in/artifacts/constraints-after.json
jq '{feature_available, publication_blocker, publication_warning, main_total, candidate_total_after_recovery}' \
  .amp/in/artifacts/constraints-after.json
```

The script defines `raw.orders`, `raw.customers`, and `gold.summary` as real
Iceberg tables on Nessie `main`, then forks `candidate`. A duplicated customer
dimension row multiplies one order's revenue after a join. The summary's
composite keys remain unique, and every revenue value remains non-negative.
Those checks alone permit the incorrect total of 52.00 instead of 41.00.

A lakehouse author can declare the additional checks without provider-specific
SQL or dataframe code:

```python
from phlo import grain, range_between, reconcile_aggregate
from phlo.quality import rules


@rules(
    table="gold.summary",
    asset_key="revenue",
    rules=[
        range_between("revenue", min_value=0),
        grain("tenant", "customer"),
        reconcile_aggregate(
            name="revenue_conserved",
            source="raw.orders",
            source_column="amount",
            target_column="revenue",
            source_filters={"status": "settled"},
            target_filters={"status": "settled"},
            source_partition_column="sold_on",
        ),
    ],
    backend="trino",
    partition_column="day",
    rolling_window_days=None,
)
def revenue_quality():
    pass
```

The runnable script also resolves logical asset references with `phlo.ref`,
records quality evidence in SQLite, and binds the exact project, run, attempt,
and check identities to Dataset policy. It rereads publication state and audit
records through a new PostgreSQL store instance. Expected observations are:

- Correct main data passes. The multiplied candidate fails reconciliation
  with source 41.00, target 52.00, and delta 11.00.
- Blocker policy leaves `gold.summary` in durable `draft` state with a blocked
  publication audit event. Warning policy records a committed publication.
- The advisory quality run remains failed with `warn` severity and a
  non-blocking asset-check declaration. A warning does not turn a failure into
  a pass.
- Repeated composite identities fail grain. After repair and a candidate-only
  order worth 13.00, candidate revenue 54.00 passes while main remains 41.00.
  Both source and target must resolve to the candidate for that check to pass.

The script detects whether the new factories exist, so the identical procedure
can run against the pre-feature checkout with its existing range, unique, and
null checks. That baseline permits the multiplied total and publishes it.
Each JSON output includes source revision, implementation-module hashes, and
the procedure hash for comparison. Every container is removed on exit.

This demonstrates **Dataset policy publication**, not a physical Nessie merge
or a `phlo materialize` WAP launch. The script deliberately permits workflow
promotion before it tests the separate publication policy. Main is never merged
or overwritten. It invokes the registered public quality checks directly with
a runtime context; it does not exercise Dagster scheduling. The
[constraint reference](../../../docs/reference/quality-checks.md#dataset-grain)
defines empty, null, partition, provider, and discovery semantics.
