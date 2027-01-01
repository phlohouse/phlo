# ADR 0128: Rebase WAP Runs onto a Moved Target

## Status

Accepted (2026-12-17).

- Decision owner: phlo project maintainers
- Amends the publication rule in [Write-Audit-Publish](../../concepts/write-audit-publish.md) that target movement always blocks publication.

## Context

A branch-based WAP run stages on a branch of its target as it was at launch and publishes by a strict fast-forward of the target to the audited branch. If anything else published to the target in between, the run was held as `target_hash_drift` and had to be launched again.

That was rare while people launched runs by hand. Scheduled and watched runs now launch under WAP on Dagster and Airflow, so two runs are often staged at once: two schedules at the same minute, a schedule and a file watch, a person and a schedule. The second one to finish was always held, even when the two runs wrote different tables, so a lakehouse with a few schedules kept piling up held runs.

## Decision

1. **A run whose target moved is rebased when that is safe.** At promotion, if the target is no longer where the run launched from, the catalogue replays the run's branch on top of the target's current head and the run is published from there, still as a strict fast-forward.
2. **Only different tables are combined.** The catalogue refuses the replay when the run and the target changed the same content key since launch (Nessie's merge conflict). The run then stays held as `target_hash_drift` and the report records `rebase_refused_on`. What a run audited is therefore exactly what it publishes for its own tables.
3. **Capability, not engine.** A catalogue offers `rebase_branch(name, onto=, expected_hash=, onto_hash=)`; Nessie implements it with a scratch branch at the target head, a merge of the run's branch and a compare-and-swap of the run's branch to the result, whose first parent is the target head. Catalogues without it keep the old rule.
4. **Strict modes keep the old rule.** Runs launched with `require_candidate_bound_checks` bind their audits to the candidate hash, so they are never rebased. Approval still has to match the candidate that was approved before any rebase.
5. **Runs of the same assets launch one after another.** A schedule tick, watched change, `phlo materialize` or backfill partition whose assets an earlier run is still writing (launched, running or waiting for promotion), or an earlier queued launch of them, waits in the project's launch queue (`.phlo/wap-queue`, `phlo.orchestrators.wap.serial`) and prepares its launch only once that run has settled, so it stages on the target the earlier run published. On Dagster the tick returns and the `phlo_wap_queued_launches` sensor starts it; on Airflow the batch's `start_batch` task waits, bounded by the batch's run timeout. A trigger that fires while a launch of the same assets and partition is still waiting joins that launch instead of queueing another, since the waiting launch reads its sources when it starts; a schedule faster than its runs keeps one launch waiting, not a growing backlog. A blocked run (an approval hold, failed checks) counts as settled so it does not stop the schedule; a run left unsettled for six hours, or past an Airflow batch deadline, no longer holds anything. A launch a person asked for (`phlo materialize`, each `phlo backfill` partition) waits in line in the command, says what it waits for, gives up after its `--timeout` (an hour by default) without launching, and is never joined by a trigger. Checking for earlier runs and marking a launch as starting is one step under the queue's lock, since two launches that checked at the same moment could otherwise both start; a launcher confirms its mark before it submits the run, so one that was paused and overtaken runs nothing (`docs/architecture/formal/WapLaunchQueue.tla`).
6. **The report says what happened.** The publication intent records each rebase (`from`, `to`, `launched_on`, `onto`) under `rebases`; the launch identity fields stay unchanged.

## Consequences

- Overlapping scheduled, watched and manual runs that write different tables all publish, each as its own commit.
- Scheduled and watched runs that write the same table publish in turn instead of blocking each other; a tick launches later than its time while the run before it is open, but still builds the partition its tick named.
- A person's `phlo materialize` of a table a schedule is still writing waits for that run instead of being held; it returns later than before.
- A held approval run can still block when it is approved after a later run of its table published; relaunch it to audit against the newer data.
- A rebased run's tables can be downstream of tables the other run changed: its audits ran against the upstream data as it was at launch. That matches publishing the two runs one after the other in launch order.
