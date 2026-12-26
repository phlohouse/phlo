# Write, audit, publish: the rules

What a run includes, when it is published, and why it can be held. If this is new to you, start with [Write, audit, and publish](../concepts/write-audit-publish.md): it says what it is, when to use it and how to turn it on.

On this page, a **run** is one that goes through write, audit, publish. The **target** is where people read the tables: the Nessie branch `main`, unless you chose another. The run writes to its own branch, called `pipeline-run-` and an id.

## Choose what one run builds

```bash
uv run phlo materialize dlt_orders --partition 2026-12-15
uv run phlo materialize --select "group:orders" --partition 2026-12-15
uv run phlo materialize --select "+fct_orders"
```

Everything you select is built on one branch, checked, and published together. People never see a new `orders` next to an old `order_items`.

- **Assets with partitions and without can be in one run.** The ones with partitions build the partition you name. The others are built whole.
- **All partitions must be of the same kind.** Daily and monthly assets cannot share a run. Start one run for each.
- **An asset without partitions refuses `--partition`** when you name it alone.
- **A name that Phlo does not know, or a selection with nothing in it, is refused** before anything is written.

`phlo backfill` does the same for each partition in turn. It waits until one is published before it starts the next.

```bash
uv run phlo backfill --select "group:orders" --start-date 2026-12-01 --end-date 2026-12-07
```

## What a run reads

A run reads its own branch, so each step sees the rows that the step before it wrote.

- **dbt**: a source reads the branch if its `database` is the lake's catalogue, `iceberg`. Phlo writes a macro for this, `macros/phlo/route_sources.sql`. If your project has its own `source` macro, Phlo leaves it alone, and you must send sources to the branch yourself.
- **Phlo Transform**: sources and models read the branch.
- **Python**: `query_scalar`, `read_table` and the other readers in `phlo.helpers.io` read the branch if you give them `runtime`.
- **Quality checks and table exports**: they read the branch through their query engine, so use one that can, such as Trino. DuckDB cannot read a branch of Iceberg tables, and then the check or export fails.

Exported files are written during the run, but they are not delivered until it is published. A run that is never published delivers nothing.

## Wait until it is published

`phlo materialize` ends when the run has been accepted. Publishing comes later, usually within a minute of the last check. If the next step of a script needs the data, add `--wait`:

```bash
uv run phlo materialize --select "group:orders" --partition 2026-12-15 --wait --timeout 1800
```

- The command succeeds only if the run was published. With `--json`, `data.publication.commit_hash` is the commit it made.
- If the run was held or failed, the command fails and gives [the reason](#why-a-run-is-held).
- `--timeout` is in seconds. The default is an hour.
- On DBOS the command always ends after publishing, so `--wait` only matters for a run that is held.

`phlo backfill` always waits. `--timeout` is then for each partition. Without write-audit-publish there is nothing to wait for, and the command refuses `--timeout`. To limit how long an asset may run, set `max_runtime_seconds` on it.

## Scheduled and watched runs

`cron` and `watch` start these runs too. You do not have to change your workflows.

- Assets with the same `cron` are built in one run and published together. Those with partitions build the latest one. If their partitions are of different kinds, there is one run for each kind.
- A `watch` starts one run for each change, with the asset and its `with_assets`.
- A `cron` goes by the project's [`timezone`](configuration.md#project).
- An asset with `isolated_write` cannot be started by a schedule. Use `phlo materialize`.

If a schedule fires twice for the same moment, the data is still built once.

## When two runs want the same table

The second waits in line until the first is published, held or failed. It then starts from what the first one published. Schedule times that pass while it waits do not add more runs.

`phlo materialize` says what it waits for. It gives up after `--timeout` and has then built nothing. Ctrl-C also leaves the line.

Runs that change different tables do not wait for each other.

## Retries

- A step that fails and is tried again (`max_retries`) stays in the same run. The run is published once the step works.
- To try a whole run again, start a new one with `phlo materialize`. **Re-execute** in Dagster is refused.
- If Dagster's webserver does not answer when a `cron` or `watch` fires, the run waits in line and starts once it does. If Dagster refuses the run, Phlo tries again, five times in all.
- If the server stops while a run is being published, Phlo looks at the catalogue afterwards and finishes the job, without publishing twice. It asks for a person only if it cannot tell what happened.

## Start runs from the right place

| Start it from | Result |
| --- | --- |
| `phlo materialize`, `phlo backfill` | Works |
| `cron`, `watch` | Works |
| **Materialize** and **Backfill** in Observatory | Works. The run waits in line like any other. |
| Dagster's **Materialize**, Airflow's **Trigger DAG** | Fails at once and writes nothing |

## Why a run is held

`uv run phlo wap list` shows the runs that were not published, each with its reason. `--json` and `--wait` give the reason as a code:

| Reason | What happened | What to do |
| --- | --- | --- |
| `asset_checks_failed` | A check failed | Fix the data or the code, and start a new run |
| `dagster_run_failed`, `airflow_run_failed`, `dbos_run_failed` | A step failed | Read `uv run phlo why last-failed`, fix it, and start a new run |
| `approval_required` | A person must approve it | [Approve or reject it](#approve-before-publishing) |
| `approval_stale` | The data changed after someone approved it | Look at it and decide again |
| `approval_rejected` | Someone rejected it | Start a new run once the problem is fixed |
| `target_hash_drift` | The same table changed in the target after this run started | Start a new run |
| `audit_candidate_binding_missing` | A check did not say which data it looked at | Fix the check. See [Tie checks to the data](#tie-checks-to-the-data). |
| `audit_candidate_changed` | The data changed after the checks | Start a new run |
| `quality_evidence_unavailable` | Phlo could not read how the checks went | Phlo tries again. If it stays, start a new run |
| `merge_branch_returned_false` | The catalogue refused to publish, three times | Check that it runs. Phlo tries again. |
| `catalog_hash_unavailable` | The catalogue did not answer | Check that it runs. Phlo tries again. |
| `launch_rejected` | The run never started | Start a new run |
| `merge_outcome_unknown` | The target changed while Phlo was publishing, and Phlo cannot tell by whom | Look at the catalogue's history, and [tell Phlo what you found](#when-phlo-cannot-tell-whether-a-run-was-published) |
| `legacy_launch_context_missing` | The run was made by a much older Phlo | Start a new run |
| `independent_gold_review_required` | A second person must approve a table in the gold layer | Ask someone who did not start or approve it to publish the branch, then [tell Phlo](#when-phlo-cannot-tell-whether-a-run-was-published) |
| `wait_timeout` | `--wait` gave up | The run may still be published. Look at `uv run phlo wap list`. |

If other tables moved in the target and not this run's, the run is not held. Phlo puts it on top of the newer data and publishes it.

If you changed `wap` or `environments` in `phlo.yaml` while a run was going, that run is held too. Put the old settings back, or start a new run.

## When Phlo cannot tell whether a run was published

This happens in two cases:

- **`merge_outcome_unknown`.** Phlo was stopped while it published, and someone else changed the target at the same time. Look at the commits of the target branch, on the **Branches** page of Observatory or in Nessie. A publication by Phlo has the run's id in its commit.
- **`independent_gold_review_required`.** A second person must publish the branch, and Phlo does not see that they did.

Then say what you found, and how you know:

```bash
uv run phlo wap settle RUN_ID --published --reason "Its commit is in main"
uv run phlo wap settle RUN_ID --not-published --reason "Only another load is in main"
```

| You say | What Phlo does within a minute or so |
| --- | --- |
| `--published` | It records the run as published and deletes its branch. If the data is not in the target after all, it is lost, so Phlo asks you to confirm. It refuses if nothing was published to the target since the run started. |
| `--not-published` | It starts publishing again. The checks and a needed approval still count, and if the same table changed in the meantime, the run is held as `target_hash_drift`. Only for `merge_outcome_unknown`. |

The command never publishes anything by itself. Phlo keeps who said it, when and why with the run.

## Delete what was not published

Phlo keeps the branch of a failed or held run for 24 hours, so that you can look at the rows. To delete it sooner:

```bash
uv run phlo wap discard RUN_ID --reason "Bad extract, loading it again"
```

It is gone within a minute or so. Phlo keeps a record of who deleted it and why. A run that was published, or is still going, cannot be deleted this way. If a run waits for approval, reject it first.

## Approve before publishing

A run can wait, after its checks pass, until a person says yes. Turn it on for one asset or for all:

| For | Write |
| --- | --- |
| One Python asset | `approve=True` in its decorator |
| One dbt or Phlo Transform model | the tag `phlo:approve` |
| One dbt model, the other way | `meta: {phlo: {approve: true}}` |
| Every run | `wap.require_approval: true` in `phlo.yaml` |

```bash
uv run phlo wap list
uv run phlo wap approve RUN_ID --candidate HASH --reason "Row counts match the source"
uv run phlo wap reject RUN_ID --reason "Duplicate customers in the extract"
```

`HASH` is in the list. It stands for the exact data that waits. If the data changes afterwards, the approval no longer counts.

- You can also decide on the **Branches** page in Observatory, or with [`POST /api/v1/wap/runs/{logical_run_id}/approval`](http-api.md#wap).
- A rejection needs a reason. A decision cannot be changed.
- If [permissions](auth-and-access.md) are on, the person needs `lakehouse.approve`, or `lakehouse:operate` through the API.
- An asset with `approve=True` refuses to run without write, audit, publish.
- Airbyte and Kafka write to the tables themselves, so they refuse `approve=True`.

## Tie checks to the data

Phlo assumes that nothing else writes to a run's branch between the checks and publishing. To have it prove that, add this to `phlo.yaml`:

```yaml
wap:
  enabled: true
  require_candidate_bound_checks: true
```

Each check then records exactly which data it looked at, and Phlo publishes only that. In this mode:

- A run without checks is not published.
- A run is never put on top of newer data. If the target moved, it is held.
- Phlo's own checks work as they are. A check that you wrote for Dagster must record the data itself:

    ```python
    from phlo.orchestrators.wap.launch import bind_wap_audit

    with bind_wap_audit(context.run) as metadata:
        passed = count_bad_rows(context.run.tags["phlo/ref"]) == 0
    return dg.AssetCheckResult(passed=passed, metadata=metadata)
    ```

- A check that an asset returns along with its rows cannot be tied to them. Make it a separate check.

Wait until no runs are going before you change this setting.

## Publish somewhere other than main

Name the environments in `phlo.yaml`. The run branches off from the environment's `nessie_ref`, and is published to it:

```yaml
default_environment: stage
environments:
  stage:
    dagster_location: warehouse-code
    nessie_ref: qa
  prod:
    dagster_location: production-code
    nessie_ref: main
wap:
  enabled: true
  repository_location_name: warehouse-code
```

```bash
uv run phlo materialize dlt_orders --environment stage
```

Without `--environment`, Phlo uses `default_environment`. The branch must already exist. A name that is not in `phlo.yaml` is an error.

This does not move data from one environment to the other. To move code from staging to production, see [Promote code from staging](staging-promotions.md).

## Who published what

Publishing makes one commit in the catalogue. It names the person who started the run, then the schedule if there was one. It also records the run, the tables, the partition, the version of your code if Phlo knows it, and who approved it.

```bash
curl 'http://localhost:10003/api/v2/trees/main/history?max-records=5'
```

Without write, audit, publish, the catalogue records only that a table changed, and not who did it.

## What must be shared

Skip this if you use the stack that `phlo init` made: it is already so.

The part that starts runs, the part that does the work and the part that publishes must have the same `phlo.yaml` and the same `.phlo/` folder, on a disk that survives a restart. Keep that folder closed to people you do not trust, because Phlo believes what is in it.

If you start runs from a computer outside the stack, set `PHLO_OPERATIONS_JOURNAL_DIR` to a folder that every such computer shares. It is what stops the same run from starting twice.

[How a run is kept safe](../architecture/write-audit-publish.md) explains the mechanism.
