# phlo-dbos

Run a phlo project's assets on the machine you are on: no Dagster, no server, no Docker.

`phlo materialize` runs the selected assets in its own process, independent ones
side by side. [DBOS](https://github.com/dbos-inc/dbos-transact-py) checkpoints
every step in a database (a SQLite file, or Postgres), so a run that is killed
carries on from its last finished step. `phlo worker` is the one process to keep
running when the project has schedules.

```bash
phlo init notes --orchestrator dbos
cd notes && uv sync
phlo materialize "dlt_events+"
phlo status
phlo worker      # cron schedules, watches, alerts and retention
```

A project on a pond or a lake (`--stack pond`, `--stack lake`) runs the same worker as one
service, `dbos-worker`, with Write-Audit-Publish, `approve=` holds and the Observatory.

Preview. See the [guide](../../docs/guides/run-phlo-on-dbos.md),
[ADR 0136](../../docs/architecture/decisions/0136-dbos-as-an-orchestrator-without-services.md) and
[ADR 0139](../../docs/architecture/decisions/0139-dbos-worker-in-the-lakehouse-stack.md).
