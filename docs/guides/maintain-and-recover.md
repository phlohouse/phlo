# Maintain and recover a deployment

Use the runbook that matches the state you need to change or recover:

- [Maintain an Iceberg table](maintain-a-table.md) creates and applies a bound compaction or snapshot-expiry plan.
- [Back up and restore a lakehouse](back-up-and-restore.md) captures every database, volume, secret and piece of project state, and restores it in place.
- [Manage catalog branches and migrations](manage-catalog-branches-and-migrations.md) isolates catalog changes and executes reviewed migration specs.
- [Recover a Dagster run](recover-a-dagster-run.md) re-executes or terminates a run through Dagster or the Phlo API.

## Related

- [Write-audit-publish](../concepts/write-audit-publish.md)
- [Evidence, audit, and compliance](../concepts/evidence-audit-and-compliance.md)
- [Prepare a Compose deployment for production](run-in-production.md#release-artifact-support-boundary)
