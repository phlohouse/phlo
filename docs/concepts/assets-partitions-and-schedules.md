# Assets, partitions, and schedules

Assets are the units Dagster runs, partitions let you process a known slice of data, and schedules and sensors remove manual repetition. After reading this page, you can choose an asset, select its partitions, and understand which Dagster feature starts the run.

## Assets and asset keys

An asset is an `AssetSpec` discovered from an installed provider. The specification carries an asset key, group, dependencies, checks, partition information, and provider metadata before the asset function runs.

DLT assets use keys such as `dlt_<table>`. dbt assets use the translated dbt model key, and the `DBT_NAMESPACED_ASSET_KEYS` setting controls whether project namespaces are included.

## Dependencies and the asset graph

Use `depends_on` in provider-neutral flow declarations when an asset depends on another asset. Use `ref` and `source` when a transformation refers to a logical relation.

dbt dependencies come from the manifest `depends_on.nodes` values. A dbt source can carry `phlo_asset_key` metadata, which Phlo uses when it creates lineage edges.

## Partitions

Partitioned assets use a daily `PartitionSpec` in the provider asset specification. dbt and DLT assets can expose daily partitions.

dbt models and snapshots are daily partitioned. dbt seeds are not: a seed holds static reference data, so it is one table that a partitioned run loads at most once, and daily models depend on it as usual. phlo reloads a seed only when its CSV file, its config or its relation changed since its last successful load for that dbt target, and its tests still run when the load is skipped. A full refresh of the seed (from the Observatory asset page or the assets API) always reloads it. The record of past loads lives in `target/.phlo/seed-loads.json` in the dbt project; deleting it makes the next run reload every seed.

`phlo materialize` defaults an omitted partition to the latest complete day of the default daily partitioning (today's partition only exists once the day ends). Pass another completed date with `--partition`, or pass `--no-default-partition` when you explicitly do not want the default.

To build several partitions in one call, pass them in the order you want them built: `--partition 2026-08-04,2026-08-05` or `--partition-range 2026-08-04..2026-08-09` (daily, both ends included). Each partition is its own Dagster run, run one after another in a single process, so the definitions load once. The command stops at the first failed partition; `--keep-going` carries on and still exits non-zero if any partition failed. The output and `--json` report each partition as `success`, `failure` or `not_run`, with its run ID. With WAP enabled, materialize one partition per call or use `phlo backfill`.

## How a run happens

`phlo materialize` launches a Dagster asset run in the configured container backend. The Dagster UI can launch the same asset from the asset graph, and a provider decorator's `cron` value becomes a Dagster schedule through the definitions builder.

The `--no-contract-refresh` option skips the automatic schema contract refresh before materialisation. When WAP is enabled in `phlo.yaml`, `phlo materialize` accepts an asset name or `--select` and launches the whole selection as one Dagster run on one `pipeline-run-*` branch, so the refresh is audited and published as one commit (see [Write-audit-publish](write-audit-publish.md#launch-a-selection)).

## Selecting several assets

The `--select` value is forwarded to Dagster's [asset selection syntax](https://docs.dagster.io/guides/build/assets/asset-selection-syntax). Dagster accepts `*`, `tag:<tag>`, an asset key, and graph clauses: a `+` before or after an asset key adds every asset upstream or downstream of it.

```bash
uv run phlo materialize --select "tag:provider=dlt"
uv run phlo materialize --select "dlt_orders"
uv run phlo materialize --select "*"
uv run phlo materialize --select "+event_summary"
```

`+event_summary` selects `event_summary` and everything upstream of it, however many layers away. `++event_summary` stops after two layers. Comma-separated terms combine, as in `--select "dlt_orders,dlt_customers"`. The `--dry-run` option prints the Dagster command without launching a run. With WAP, the selection is resolved to asset keys before the branch is created. Unpartitioned assets can sit in the same selection as partitioned ones and are rebuilt whole in the same run; the partitioned assets must share one partitioning.

## Backfills

`phlo backfill` runs a partitioned asset across `--start-date` and `--end-date`, an explicit comma-separated `--partitions` list, or a saved run resumed with `--resume`. It launches one Dagster materialisation per partition and accepts `--parallel`, `--delay`, `--dry-run`, and `--json`.

`phlo backfill --select "group:orders" --start-date ... --end-date ...` backfills a selection: each partition is one run of every selected asset, and unpartitioned assets in the selection are rebuilt in each partition's run. WAP backfills serialise partitions through promotion because each branch is based on the current catalog snapshot, and each partition's whole selection publishes as one commit. `phlo backfill --resume` continues after an interrupted run.

## Schedules and sensors

A provider decorator such as the DLT decorator can pass `cron` into the discovered asset specification. Phlo turns that value into a Dagster automation condition, or with WAP enabled into a WAP schedule that launches each tick as one audited run. Observatory lists the assets and their crons on the job page, where the automatic runs can be paused and resumed. The dormant `phlo.schedule` decorator was removed in 0.19.0.

The WAP sensors promote an audited branch and clean up stale branches in Nessie, which supports refs and promotion. Their intervals are controlled by `PHLO_WAP_PROMOTION_INTERVAL_SECONDS` and `PHLO_WAP_CLEANUP_INTERVAL_SECONDS`.

The maintenance sensor evaluates table maintenance policy and triggers expiry or optimisation work. The failure alert sensor scans failed runs and sends configured alerts.

## Where to look next

Read [Write-audit-publish](write-audit-publish.md) for branch isolation, [Ingest data](../guides/ingest-data.md) for asset authoring, and [CLI](../reference/cli.md) for command options.
