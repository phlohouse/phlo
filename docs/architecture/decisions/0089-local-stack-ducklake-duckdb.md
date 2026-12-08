# ADR 0089: A local stack on DuckLake and DuckDB

## Status

Accepted (2026-12-07).

- Decision owner: Phlo project maintainers
- Builds on ADR 0082 (declared capabilities, not engine names) and ADR 0088 (read-only query per engine).
- Issue: phlohouse/phlo#1404.

## Context

The default stack (Iceberg on MinIO, Nessie, Trino) needs half a dozen services before a project can ingest a row. For one person on one machine, or a small team trying Phlo, that is more than the data needs. DuckLake keeps tables as Parquet with snapshots and time travel and its catalogue in a database file, and DuckDB queries it in-process, so a project can run with no services beyond Dagster and its PostgreSQL.

## Decision

1. **Two provider packages.** `phlo-ducklake` provides `table_store`, `catalog` and `catalog_scanner`; `phlo-duckdb` provides `query_engine` and `read_only_query`. A project selects them with `capabilities.defaults: {table_store: ducklake, catalog: ducklake, query_engine: duckdb}`, or `phlo init --stack ducklake` writes that and depends on `phlo[ducklake]`.
2. **The catalogue is SQLite by default.** A DuckDB-file catalogue admits one writing process at a time, which blocks Dagster's run workers, the API and the CLI from sharing the lake. SQLite allows several. PostgreSQL and MySQL catalogues are a setting (`DUCKLAKE_CATALOG`) for a shared lake.
3. **Engines attach stores through a contract.** `EngineAttachableTableStore.engine_attachment(engine, read_only=...)` returns how an engine attaches the store (path, alias, options, extensions). DuckDB asks the selected table store and refuses one that cannot be attached; it never names DuckLake. An attachment can also carry session secrets, a default schema and the remote locations a locked-down read must reach; Iceberg uses them to offer DuckDB a read-only attachment of its REST catalog. dbt gets its whole output from the engine (`dbt_profile_output`), so a dbt project runs unchanged on either engine.
4. **Optional service roles.** Service manifests may declare `uses:` (optional) next to `requires:`. Dagster now `uses: [object_store]`: with no object store selected, the settings that read `{{object_store.*}}` are dropped instead of failing, so the local stack renders without MinIO. `phlo services` start lists only services the project rendered.
5. **No branches, so no WAP.** DuckLake has snapshots but no refs: it advertises neither refs nor promotion, writes go to `main`, and Write-Audit-Publish stays off. A ref other than `main` is refused.
6. **Observatory reads through existing contracts.** DuckLake implements `TableRevisionStore` with tables in the snapshot-table shape (row counts counted per snapshot, schemas per snapshot), so asset stats, history, schema history and rollback work. Asset previews use the selected engine's read-only path when it is not the Trino preview coordinator.
7. **Moving to the lakehouse stack.** Ingestion assets write through the table store, so they move by changing capability defaults and re-materialising. SQL is the risk: `phlo duckdb portability` reports DuckDB-only syntax in dbt models (`::` casts, `SELECT * EXCLUDE`, `GROUP BY ALL`, functions Trino lacks).

## Consequences

- `phlo init` keeps the lakehouse stack by default; nothing changes for existing projects.
- Discovery registers resource providers before asset providers, because dbt reads the selected engine while it builds specs. A profile phlo wrote carries a marker and follows the engine; a user's own profile for another engine is kept.
- The Query page and catalog browser remained Trino-only until ADR 0091.
- Support tier: preview, outside the v1 contract.

## Alternatives considered

- **DuckDB file as the catalogue.** Rejected: single-writer lock (decision 2).
- **Skip dbt and use DuckDB views.** Rejected: one transform path for both stacks is what makes the migration path real.
