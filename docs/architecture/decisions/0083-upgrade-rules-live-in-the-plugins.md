# ADR 0083: Upgrade rules for PostgreSQL major versions and Trino row counts live in their plugins

## Status

Accepted (2026-12-05).

- Decision owner: Phlo project maintainers
- Builds on ADR 0070 (phlo upgrade), ADR 0074 (PostgreSQL major and Nessie upgrades) and ADR 0082 (declared capabilities).

## Context

After the `upgrade:` block in `service.yaml` took over image-change rules, the upgrade engine still named two services. It knew PostgreSQL's major version, dumped and reloaded its data, and passed a `--postgres-major-by-upgrade` flag. It also counted Iceberg tables by running `trino` inside the `trino` container.

## Decision

1. **`upgrade.major_change: reload-from-backup`** in a service's manifest says `phlo upgrade` moves that service across a major image version by reloading its data from the upgrade's backup. The engine reads the declaration, finds the image major change in the plan, and records `major_changes: {service: {from, to}}`.
2. **The package that owns the service registers how.** A `DataReload` object under the `phlo.upgrade_reloads` entry point carries the reload function and the options a rollback passes to the backup restore. `phlo-postgres` registers the PostgreSQL one. A service with `major_change` but no registered reload fails apply before it changes anything it cannot undo.
3. **`upgrade.row_check`** declares the command, a SQL statement listing `schema.table` and one counting a table (`{table}` is the quoted name). `phlo-trino` declares its own. The engine counts every running service that declares one, before and after, and fails the upgrade if a count changed. With more than one such service the journal keys carry the service name.
4. The internal flag is now `--major-by-upgrade`. `--postgres-major-by-upgrade` still works.

Defaults are unchanged: with `phlo-postgres` and `phlo-trino` installed, plans, journals and checks behave as before, apart from the renamed journal fields (`reloading`, `reloads`) and plan field (`major_changes`).

## Consequences

- A different database or query engine can take part in `phlo upgrade` from its own package.
- The backup engine itself still dumps PostgreSQL by name, because the lakehouse backup format has a `postgres` part. Making backup parts pluggable is separate work.
