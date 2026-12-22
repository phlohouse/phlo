# Write, audit, and publish

Phlo separates writing data from auditing it and publishing it because each stage answers a different operational question.

## Why writing is separate

An ingestion or transformation asset produces a table. Its job is to read source data, apply the declared schema, and write a consistent table version. The asset owns source-specific concerns such as pagination, replication mode, partition keys, and merge behaviour.

Separating the write stage gives the table store one clear writer contract. Downstream checks can inspect the written relation rather than reimplementing source access.

## Why auditing is separate

A quality check evaluates whether data meets a rule. Rules can cover nulls, uniqueness, ranges, accepted values, freshness, or a Pandera schema.

Checks can be blocking or advisory. A blocking check prevents the run from being treated as successful. An advisory check records an observation without turning every anomaly into a write failure.

This distinction makes failure policy explicit. A source outage, a schema conversion failure, and a warning about row-count movement do not have the same operational meaning.

## Why publishing is separate

Publishing identifies the stable data surface that consumers may use. It attaches ownership, audience, consumer, freshness, and SLA metadata to a relation.

A table can exist without being a published product. Publication is the point at which the project declares that a relation has a consumer-facing contract.

## How the stages connect

The usual flow is:

1. An asset writes a table.
2. Contract and quality checks audit the result.
3. A publish declaration describes the consumer surface.
4. Catalog and lineage metadata expose the relation.

The stages may be implemented by different plugins, but they share asset keys, relation metadata, and dependency declarations.

## How this affects failures

Write failures point to source, schema, partition, catalog, or storage issues. Audit failures point to data values or contract rules. Publication metadata failures point to ownership, consumer, or governance declarations.

The distinction helps operators choose the relevant logs and retry boundary. It also keeps a remediation from weakening a contract merely to make a write complete.

## Why a write is not publication

A successful write proves that a provider produced a table version. It does not prove that the table is ready for every declared consumer or that its ownership metadata is complete.

The table may still be missing an audit result, contain values outside an accepted range, or have freshness below its contract. Treating every written table as published would erase those distinctions.

Publication therefore remains an explicit declaration. A project can write intermediate tables for later transformations without exposing them as consumer-facing products.

## Why audits use the written relation

Audits run against the relation that consumers would read. This makes checks sensitive to serialisation, type conversion, partition selection, and merge behaviour.

An audit that runs only against an in-memory source frame can miss errors introduced while writing the table. Query-backed checks also allow a provider to evaluate large tables without loading every row into the process.

The check provider decides how to execute a rule, but the rule's target remains a logical table. This keeps neutral rules portable across supported query engines.

## How blocking policy is selected

A blocking check contributes to the run's success decision. An advisory check contributes evidence and telemetry while allowing the write or publication stage to continue.

The policy is useful when a project needs to distinguish a hard contract from a signal that should be investigated. Freshness warnings and row-count movement can be advisory, while key uniqueness or required-column failures can be blocking.

Provider-specific checks can add richer failure details without changing the distinction between a blocking and advisory result.

## How publication metadata is consumed

Governance commands can inspect publication declarations, ownership, consumers, access roles, and service-level expectations. Other integrations can use the same metadata to generate access plans or read models.

The metadata does not grant access by itself. Operators still configure identity providers, backend roles, secret storage, and ingress controls.

This separation gives projects a stable declaration while leaving deployment-specific enforcement to the services that own each boundary.

## What the stages share

The stages share asset keys, relation references, dependency metadata, and run context. They differ in the question each stage answers and the failure policy it applies.

This shared vocabulary lets operators trace a published table back to its write and audit evidence.

## Launch a selection

A WAP launch can build one asset or a selection of them:

```bash
uv run phlo materialize dlt_orders --partition 2026-12-15
uv run phlo materialize --select "group:orders" --partition 2026-12-15
uv run phlo materialize --select "+fct_orders"
uv run phlo backfill --select "group:orders" --start-date 2026-12-01 --end-date 2026-12-07
```

The selection uses the same syntax as `--select` without WAP. Before it creates the branch, the launcher resolves the selection against the asset graph of the Dagster endpoint that will run it, counting only materializable assets of the WAP job in the configured code location. An unknown or empty selection is refused before any branch exists.

A selection may mix partitioned and unpartitioned assets, as most pipelines do: seeds and reference tables upstream, daily ingestion, staging and marts in the middle, exports and manifests downstream. As without WAP, it runs as one Dagster run: the partitioned assets build `--partition` and the unpartitioned ones are rebuilt whole, so the whole refresh is audited and published as one commit. Only a selection whose partitioned assets differ in partitioning (for example daily and monthly) is refused, since one partition key cannot apply to all of them; launch each partitioning separately. A partition the CLI chose by default is dropped when no selected asset is partitioned; an explicit `--partition` on unpartitioned assets is refused, and so is a selection with partitioned assets and `--no-default-partition`.

The resolved asset keys are sealed in the launch manifest, together with the partition key and which of the assets build it (`partitioning`). Dagster runs them as one run in dependency order on the one `pipeline-run-*` branch, so downstream assets read their upstreams' new output from the branch, not from the target. The worker refuses a run whose asset selection differs from the sealed one, as promotion does, so a run carrying copied tags cannot build other assets. Both also refuse a run of another partition, and each asset step checks its own partition: a sealed partitioned asset must build the sealed partition and every other asset must build unpartitioned, so a definition whose partitioning changed between launch and run is never published. Every selected asset's checks gate the branch, and the branch publishes as one commit whose `phlo.asset_selection` property lists the keys. Consumers never see a mix of new upstream and old downstream tables. `phlo backfill` does the same per partition: each partition's run also rebuilds the selection's unpartitioned assets, so every publication pairs the new partition with exports and reference tables built from it.

## What reads the run's branch

Everything a WAP run builds reads its upstreams from the run's `pipeline-run-*` branch, so a downstream asset sees the rows the same run just wrote and not the published target:

- **dbt.** phlo runs dbt against the run's catalog and adds a managed `source()` override (`macros/phlo/route_sources.sql`, written by phlo; do not edit it) that sends a source whose `database` names the lakehouse catalog (`database: iceberg`, as most projects declare it) to the run's catalog. A project with its own `source` macro keeps it, and must route sources itself. Seeds load into every WAP run that selects them, even when an earlier, unpublished run loaded the same seed file.
- **Exports and helpers.** `query_scalar`, `read_table` and the other `phlo.helpers.io` readers given the asset's `runtime` query the run's ref.
- **phlo-transform.** Models resolve sources and other models in the run's catalog.

An export built in a WAP run is written but held until the run is published: its set becomes `current.json`, and its `deliver_to` destinations receive it, only when promotion publishes the run (the report's `export_releases`). A run that fails its checks, is rejected or is discarded never changes what consumers read or receive.

## Retries and reruns

A step that fails and is retried by the orchestrator (`max_retries=`) stays in the same WAP run: the retry writes to the same branch, its evidence is recorded as another try of the step, and the run publishes once the retry succeeds. On Airflow a DAG run builds only the assets its launch names, so selecting one model of a dbt project builds only that model, and a task refuses an asset its launch did not seal.

If reconciling a published run's evidence keeps failing (a store that stays unreachable), the run settles after five promotion ticks with its evidence recorded as incomplete, rather than holding `--wait` and later runs of its assets in the queue indefinitely.

The first run on a brand-new lakehouse gives the empty target branch a first commit before it branches, so later runs share history with it and can be rebased onto it.

WAP needs a catalog with branches. On a catalog without them (DuckLake), a WAP launch is refused before anything is written, with the fix in the error; set `wap.enabled: false` there.

## Scheduled and watched runs

WAP runs do not need a person. An asset's `cron` and `watch` keep working with `wap.enabled`; each trigger prepares the WAP launch itself (staging ref, sealed launch manifest, operation journal claim, routing tags) and submits it through the same GraphQL path as `phlo materialize`:

- Assets that share a `cron` form one schedule, `phlo_wap_cron_<hash>`, evaluated in UTC. Each tick launches them as one WAP run: partitioned assets build the latest partition that exists at the tick and unpartitioned ones are rebuilt whole, so a scheduled refresh publishes as one commit. Only when assets on one cron have different partitionings does each partitioning (and the unpartitioned assets) get its own schedule; those runs publish separately.
- A watched asset's `phlo_watch_<key>` sensor launches the asset and its `with_assets` as one WAP run per distinct change key. Partitioned ones among them build the latest partition when the change is seen (also without WAP); watched assets whose `with_assets` have different partitionings are refused when definitions load.

The tick or sensor log says which logical run it launched. A launch's logical run ID derives from its trigger (the schedule and tick time, or the sensor and change key), so a retried tick or a change seen twice finds the existing report and never launches a second run. The publication commit names `schedule:<name>` or `sensor:<name>` as its author and records `phlo.trigger` (`cron` or `watch`). Under WAP no automation condition is left on cron assets, so no automation sensor can start a run that skips the launch. A failed preparation or submission fails the tick and retains the staging ref and report, as for a CLI launch. Assets with `isolated_write` still launch only from `phlo materialize`. On Airflow the same triggers start batch DAGs; see [Run phlo on Airflow](../guides/run-phlo-on-airflow.md). On DBOS each launch, however it was started, stages and publishes itself; see [Run phlo on DBOS](../guides/run-phlo-on-dbos.md#write-audit-publish-and-approvals).

## Wait for publication

`phlo materialize` returns once Dagster accepts a WAP run; the promotion sensor publishes it on a later tick. Scripts, CI jobs and external schedulers that need the data on the target pass `--wait`:

```bash
uv run phlo materialize --select "group:orders" --partition 2026-12-15 --wait --timeout 1800 --json
```

The command then follows the run until it is published, blocked or failed. It exits zero only when the run was published, and prints the target ref and the publication commit hash (`data.publication.commit_hash` in `--json`, with `reason_code` `materialization_published`). Otherwise it exits non-zero and the reason code is the report's failure reason, for example `asset_checks_failed`, `approval_required`, `approval_rejected`, `target_hash_drift` or `dagster_run_failed`, or `wait_timeout` after `--timeout` seconds (an hour by default). A blocked run may still be published later, for example once a person approves it; the wait ends so the caller can act. Without WAP, `phlo materialize` already returns once the run ended, so `--wait` changes nothing. On Airflow, `--wait` follows the batch the same way, bounded by `--timeout`, and a failed Airflow run ends it with `airflow_run_failed`. On DBOS the run publishes itself before the command ends, so `--wait` matters only for a run that is held (`dbos_run_failed` for a failed one).

`phlo backfill` always waits for each partition to be published before it starts the next; `--timeout` bounds each partition's wait (default `PHLO_WAP_BACKFILL_TIMEOUT_SECONDS`, an hour).

## Select a WAP publication environment

Branch-based WAP uses the selected environment's `nessie_ref` as both the base of its run-specific `pipeline-run-*` audit branch and the publication target. It does not implement cross-environment promotion.

Configure the target and the one supported WAP code location in `phlo.yaml`:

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

The promotion and cleanup sensors are registered whenever a compatible catalog is installed. Each tick reads `wap.enabled` from `phlo.yaml` and skips while it is false, so enabling or disabling WAP needs no code-location reload.

From the project directory, use `phlo materialize <asset-name> --environment stage`, or supply `--environment stage` to `phlo backfill`. Omitting the option selects `default_environment`. An explicit selection authorises the configured target; backend availability never selects another environment. An unknown environment is an error, not a fallback to `main`. The selected ref must already exist.

### Supported routing boundary

The launcher, worker and sensors must use the same configured code location, project identity and process backend. Environment selection does not construct another provider. Cross-location routing, run or asset capability overrides, unknown catalog implementations and unverified writer routing are rejected. Nessie supports non-`main` targets with the process Iceberg and Trino providers when their configured endpoints match the catalog. Snapshot WAP remains restricted to `main`.

All three processes must share trusted, durable `.phlo/wap-reports` storage under `PHLO_PROJECT_PATH`. Do not grant untrusted callers write access to this directory. Immutable, content-addressed launch manifests bind the environment, target ref, code location, strategy and backend fingerprint. The fingerprint excludes credentials; credential rotation does not change it. Endpoint aliases are not interchangeable. Configuration changes can block an existing run, but cannot redirect its writes or publication. Changing only the configured default does not redirect an existing run either.

Before running an asset function, the worker validates the launch binding and the run's actual remote origin. It waits up to 30 seconds for the trusted launcher to register the physical run ID returned by Dagster. Copied tags cannot register another run. A missing or lost launch response blocks execution and retains the branch. On backfill resume, the launcher can recover an accepted run through a read-only lookup using the retained operation key and verified execution seal. A missing or ambiguous lookup retains the unresolved identity without resubmitting. Authenticated remote submission requirements still apply.

Keyed materialization claims the shared operation journal before contacting Dagster. The claim binds the endpoint, job, asset selection, configuration, partition, and tags. A repeated key replays its receipt or performs read-only recovery. It cannot submit again after an uncertain response. API replicas use the configured shared operation controls. Standalone launchers require `PHLO_OPERATIONS_JOURNAL_DIR` on persistent storage shared by every launcher for the same endpoint. Separate journal directories do not coordinate. Do not mix file-backed launchers and PostgreSQL-backed API launchers for the same operation keys.

An existing Dagster run without a matching journal receipt blocks a new submission. Matching operation tags alone do not authorise adoption. Restore the shared journal before retrying an uncertain operation. An expired claim that never reached submission returns `NOT_SUBMITTED`; a fresh attempt needs a new operation key. Missing journal configuration rejects a WAP launch before submission. After you configure the journal, backfill resume prepares a new identity for that rejected partition and retains the old branch and rejection report.

One versioned report writer owns launch, publication and cleanup transitions. Acknowledged publication and cleanup receipts cannot regress. Cleanup does not replace the execution outcome. Promotion evidence delivery can resume after publication without repeating the catalog mutation, and pending reports remain discoverable after the sensor's recent-run window expires.

Backfills checkpoint each logical identity before preparation and submission. Only one backfill command can own a project's checkpoint at a time. `phlo backfill --resume` reconciles retained physical runs rather than creating replacement identities for uncertain submissions. Interrupted preparation requires review. Cancellation requests and unresolved publication outcomes retain their in-flight identity.

The `phlo/attempt` tag identifies the logical attempt. Runtime routing and evidence use the same positive-integer validation; physical parent-chain depth and step retry counts do not replace it. Ordinary Dagster re-execution advances the parent's logical attempt and preserves its logical run ID. WAP re-execution requires a new prepared launch because the existing execution seal authorises one physical run only. Start a new WAP materialization rather than copying tags onto a retry.

Publication pins the source hash when promotion begins, proves that it contains the captured target ancestor, then fast-forwards the target with Nessie's conditional reference assignment, with `expectedHash` set to the launch target hash. Ordinary Nessie merge permits conflict-free rebasing even with a target hash in its URL, so it is not a strict publication precondition. Missing or incomplete ancestry proof blocks publication. The report records `publication_method: ref_fast_forward`.

Before the assignment, Phlo merges the pinned source onto the pinned target in a scratch branch (`phlo-publish-<run branch>`) and fast-forwards the target to that merge commit instead of the bare source hash. Its first parent is the pinned target, so the assignment stays a strict fast-forward, and its second parent is the audited source, so its content is exactly what was audited. The commit records who published and why:

- `authors`: the signed-in person who launched the run from the API or Observatory, the person who started its trigger, or the host user of `phlo materialize` (`local:<user>`); then the schedule (`schedule:<name>`) or sensor (`sensor:<name>`) that launched it and the platform principal that ran it. A run with none of these is recorded as `unattributed`.
- `properties`: `phlo.run_id`, `phlo.dagster_run_id`, `phlo.job`, `phlo.asset_selection`, `phlo.version`, and when known `phlo.code_version`, `phlo.project_id`, `phlo.partition`, `phlo.trigger`, `phlo.approved_by` (the person who approved the candidate) and `phlo.published_source_hash` (the audited hash).
- `message`: the merge reason, when governance requires one.

Read it with `curl "$NESSIE/api/v2/trees/main/history?max-records=5"` or any Nessie client. The report's `target_hash_after` names the publication commit.

Who changed the data is recorded only for runs that publish through WAP. Without `wap.enabled`, Trino writes straight to the target through Nessie's Iceberg REST catalog, which records a generic message (`Update ICEBERG_TABLE ...`) and, without Nessie authentication, no author. To keep an audit trail of who changed which tables, turn on WAP: every run then publishes through a branch and an attributed commit. Signed branch merges from the API (`POST /api/v1/branches/{name}/merge`) record the person who merged, the signature they consumed (`phlo.signature_id`), the reviewer and incident.

By default, promotion does not bind check results to the hash they inspected. Keep the run-specific audit branch under one writer's control and do not change it after checks finish. Otherwise, a change before promotion pins its source hash can publish using earlier passing checks. Enable candidate-bound checks below to reject that stale evidence.

When the target moved after launch, a run that changed different tables than the target is rebased onto the target's head and published (the report's `rebases` lists each rebase); a run that changed the same table as the target, a run whose audits are candidate-bound, or a catalogue that cannot rebase keeps the run blocked instead of rebasing the audit onto new data ([ADR 0128](../architecture/decisions/0128-rebase-wap-runs-onto-a-moved-target.md)). Runs of the same assets do not race: a schedule tick, watched change, `phlo materialize` or backfill partition whose assets an earlier run is still writing waits in the launch queue (`.phlo/wap-queue`) and launches once that run is published, blocked or failed, so it stages on what the earlier run published. Further ticks or changes for the same assets and partition join the launch already waiting. `phlo materialize` prints what it waits for and gives up after `--timeout` (an hour by default) without launching. Ctrl-C while it waits leaves the line and launches nothing, also when the launch itself runs inside the stack (the command there is linked to yours and stops with it). A launcher that dies while it waits (killed, its container restarted) stops refreshing its place, and later launches of its assets stop waiting for it within a minute. A launch whose launcher died after preparing its branch but before the orchestrator took the run settles as `launch_rejected` (`launch_abandoned`) after ten minutes, and its branch is deleted if nothing was written to it. A temporary catalog read failure is recorded as `catalog_hash_unavailable`; target movement is recorded separately as `target_hash_drift`. Foreign-location runs cannot trigger publication or retention deletion. Acknowledged publication recovery replays evidence and cleanup without publishing again or replacing the recorded publication hash with a later target head. Cleanup is also conditional on the audited source hash, so a changed or recreated source branch is retained for review.

Views a run builds read the run's own query catalog (`iceberg_pipeline-run-<id>` in Trino), which is dropped once the run is published. After the merge and before cleanup, promotion rewrites each published view that names the run catalog to name the target's catalog instead, keeping its comment, security mode and location, and records the rewritten views in the report's `views_rebound`. If the query engine is unavailable the run stays `promotion_pending` with its catalog and branch kept, and the next sensor tick retries. Query engines whose views do not name a catalog do not declare this capability and nothing is rewritten.

Publication records its intent before it touches the catalog. If the process dies between that record and its acknowledgement, for example when the code server or the catalog is killed, the next sensor tick settles the outcome from the catalog instead of waiting for a person. The target at the pinned source hash, or at the publication commit of it, proves the conditional assignment landed, so the run is recorded as published without assigning again. The target still at its pinned hash, with the audit branch unchanged, proves it did not land, so the sensor repeats the same conditional assignment; if an earlier, delayed attempt lands first, the repeat is refused and the target at the source hash is recorded as published. A target anywhere else may belong to another writer, so the run is held with `merge_outcome_unknown`. The nightly [crash recovery test](../reference/crash-recovery.md) kills services at this point.

### Require candidate-bound checks

For branch WAP, opt in through `phlo.yaml`:

```yaml
wap:
  enabled: true
  require_candidate_bound_checks: true
```

Phlo's standalone callable checks capture the candidate branch and hash before execution and verify that the hash is unchanged afterwards. Their Dagster results include `phlo/wap_candidate` metadata. Promotion requires every executed check to identify the same candidate hash it will publish. Advisory checks retain their warning semantics, but must still identify their candidate. Runs without checks cannot publish in this mode.

Custom Dagster checks and in-band checks returned by asset functions must attach their own binding. Import `bind_wap_audit` from `phlo.orchestrators.wap.launch`, enter `with bind_wap_audit(context.run) as metadata` around the read-only check, and include that metadata in its result. Query the run's `phlo/ref` inside the scope. In-band checks are not automatically bound around the asset function because that function also writes data. Do not manufacture a binding after evaluating a check.

The helper checks branch stability; it does not freeze the branch, inspect arbitrary SQL, or prove the identity of comparison data outside the candidate. Checks must use the candidate ref, and the branch must remain under trusted writer control without concurrent resets. This mode conservatively rejects even unrelated candidate-branch commits after an audit.

A missing binding blocks publication with `audit_candidate_binding_missing`. A different branch or hash blocks it with `audit_candidate_changed`. Both retain the branch and leave the publication target unchanged, without recording promotion intent. A change during the helper's scope fails the check execution. Re-audit through a new WAP run after a candidate changes; do not edit old check events or reports.

The policy is part of the immutable launch context. Changing it blocks existing runs through configuration-drift validation; it cannot downgrade a run already launched in strict mode. Deploy launchers, workers and sensors together before enabling it. Snapshot WAP rejects this option because this binding covers Nessie branch identity, not Iceberg snapshot-promotion identity. Leaving the option disabled preserves existing custom-check and no-check behaviour.

### Approve before publish

Phlo can hold a WAP run after its checks pass until a person approves the exact candidate it will publish. Approval is off by default. Turn it on per asset with `approve=True`, or for every WAP run in the project:

```python
@phlo_ingestion(table_name="orders", unique_key="id", group="sales", approve=True)
def orders(): ...


@phlo.publish(table="marts.orders", approve=True)
def orders_mart(): ...
```

```yaml
wap:
  enabled: true
  require_approval: true
```

dbt models and phlo-transform models opt in with the `phlo:approve` tag, or with `meta: {phlo: {approve: true}}` in dbt. `wap.require_approval` needs `wap.enabled`; an asset declared with `approve=True` refuses to run outside a WAP run rather than publishing unreviewed. Ingestion engines that publish their own data directly (Airbyte, Kafka) cannot hold a candidate, so they refuse `approve=True`.

When the checks pass, the promotion sensor records `approval_required` and leaves the staged branch or snapshots unpublished. The candidate is the audit branch hash for branch WAP and the candidate snapshot IDs for snapshot WAP. Review and decide from the CLI, the API or the Observatory **Branches** page:

```bash
uv run phlo wap list
uv run phlo wap approve RUN_ID --candidate HASH --reason "Row counts match the source"
uv run phlo wap reject RUN_ID --reason "Duplicate customers in the extract"
```

The API route is `POST /api/v1/wap/runs/{logical_run_id}/approval` with `decision`, `candidate` and `reason`. It needs the `lakehouse:operate` scope and an `Idempotency-Key` header. The CLI commands are authorised as `lakehouse.approve`.

Each decision is written once to `.phlo/state/wap-approvals` and cannot be changed afterwards. It records who decided, when, through which channel, and which candidate they saw. Publication only proceeds if the candidate still matches when promotion starts. If the candidate changes after approval, the run is held again with `approval_stale` and needs a fresh decision. A rejection needs a reason; the run stops with `approval_rejected`, nothing is published, and the staged data is retained for review. Published runs carry the approval in their promotion evidence.

Approval is separate from `second_gold_reviewer` and from candidate-bound checks; when several are on, all of them must pass.

### Discard an unpublished run

A run that failed, was cancelled, never started (`launch_rejected`), failed its checks, was rejected or was held because the same table moved on (`target_hash_drift`) keeps its staging branch for audit until the cleanup sensor's retention period (24 hours) ends; its Trino query catalog is dropped as soon as the run ends, and recreated if something reads the branch again. To delete the branch sooner:

```bash
uv run phlo wap discard RUN_ID --reason "Bad extract, rerun launched"
```

The request is written to `.phlo/state/wap-discards`; the promotion sensor (or Airflow's promotion DAG, or the DBOS worker) deletes the branch and catalog on its next tick, after checking again that nothing of the run was published and none of its runs is still going. The report keeps who discarded it and why, and how it ended (a rejected run stays rejected). The command is authorised as `lakehouse.approve`.

### Runs started outside phlo

Under WAP every run must belong to a launch phlo prepared (a staging branch, a sealed manifest, routing tags). The Observatory's **Materialize** and **Backfill** buttons therefore queue WAP launches (`.phlo/wap-queue`) rather than starting runs: on Dagster the queued-launch sensor starts them; on Airflow the API starts a `phlo_wap_requests` DAG run that prepares the launch and triggers the asset's DAG, and the `phlo_wap_request_sweep` DAG (every five minutes) starts any queued request whose start was lost, such as when Airflow restarted part way through a large backfill; on DBOS the worker takes them. A partitioned WAP run on Dagster carries the run configuration Dagster derives for its partition, as its own launches do. They wait in line like any other launch, and the person who clicked is recorded as the publication's author. A run started from the orchestrator's own UI (Dagster's Materialize or Re-execute, Airflow's Trigger DAG) has no such launch: it fails at once, without retries, saying it was not started by phlo, and writes nothing.

### Review blocked or legacy runs

Existing unbound `main` runs are **not** automatically upgraded or published. They remain blocked with `legacy_launch_context_missing`, and their branches and data are retained rather than expired. Newly launched, bound runs targeting `main` remain supported.

1. Preserve the run report, immutable manifests, Dagster run origin and branch history before investigating. Do not edit tags or manifests to bypass the gate.
2. For a missing physical registration, verify the authenticated launch response and the exact physical run's project, origin and tags. If that identity cannot be independently established, leave the branch retained and launch a new run. There is no automatic registration-repair command.
3. For configuration drift, restore the reviewed original configuration if appropriate, then retry the same registered run. Otherwise launch a new run against the intended configured target. Do not retarget an old report.
4. For `target_hash_drift`, the run and the target changed the same table (`rebase_refused_on` names the target hash), which now happens only when a run already launched (for example an approval hold) is published after a later run of its table: audit a new run based on the current target. For `merge_outcome_unknown`, inspect authoritative catalog commit history and obtain an operator-reviewed merge receipt before any manual recovery; target movement alone is not proof that this run merged. The sensor reports `merge_outcome_unknown` only when the target moved somewhere other than the audited hash: see the recovery paragraph above.
5. For legacy runs, independently review their data and history, then relaunch with a new bound audit branch. Any manual publication or deletion requires a separately authorised operator procedure. Keep the old branch until that review and the applicable retention decision are complete.

Deploy the launcher, workers and sensors together. Restarting a registered worker is safe because registration is durable. A WAP backfill resume also checks its saved environment context; legacy backfill state without routing proof requires review and a new backfill rather than automatic migration.
