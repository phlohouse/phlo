# ADR 0160: Iceberg tables, a Nessie catalogue and Trino queries for the lake

## Status

Accepted (back-filled 2026-12-24).

- Original decision: October 2025
- Evidence: [#12](https://github.com/phlohouse/phlo/pull/12) (2025-10-14, DuckLake added); [`f35e088b`](https://github.com/phlohouse/phlo/commit/f35e088b319947f59e2cee67e044d32065f37d51) (2025-10-16, notes on what failed); [#13](https://github.com/phlohouse/phlo/pull/13) (2025-10-21, commit [`6e57423a`](https://github.com/phlohouse/phlo/commit/6e57423ace03719584a0cbb1df57591c9a03d1a7), DuckLake replaced), with `spec.md` and `task.md` in that commit
- Decision owner: Phlo project maintainers

## Context

The first version of the project kept Parquet files that DuckDB read. #12 put DuckLake on top of them, with its catalogue in PostgreSQL and its files in MinIO.

Notes from two days later record what went wrong. Loading one partition worked. Loading three at the same time hung for more than three minutes and never finished, so a backfill was not possible. dbt built its models in a temporary in-memory database and not in the lake.

The plan in #13 asked for a stack that is open, runs under Docker Compose and keeps state out of its services.

## Decision

1. **Iceberg is the table format.** The plan names ACID commits, schema evolution, partitioning and reading a table as it was at an earlier time.
2. **Nessie is the catalogue.** It adds branches, tags and commits over several tables, so a set of tables can be built on a branch and published with one merge.
3. **Trino is the query engine**, for people and for dbt. The plan recommended Trino and allowed Spark. Spark was never added.
4. **MinIO holds the files** by default. Any object store can take its place.
5. **DuckDB stays for quick reads** and is not the engine of the lake.

The first four are still the first choice when several providers are installed and the project names none, as the family defaults `iceberg`, `nessie`, `trino` and `minio` in `phlo.capabilities.resolver`.

## Consequences

- Several writers can commit at once, and publishing through a branch became possible ([ADR 0164](0164-write-audit-publish-as-an-opt-in-project-policy.md)).
- The lake needs several services and a few gigabytes of memory. That is too much for a small project, which is why the stacks `puddle` and `pond` exist ([ADR 0140](0140-puddle-pond-and-lake.md)).
- DuckLake came back in December 2026 as the store of those smaller stacks ([ADR 0089](0089-local-stack-ducklake-duckdb.md)). The lake did not change.

## Alternatives considered

- **Stay with DuckLake.** Rejected at the time for the two failures above.
- **Spark in place of Trino.** Allowed by the plan and never built.
- **Delta Lake, Hudi or another catalogue.** No comparison was recorded at the time. Looking back on 2026-12-24, the catalogue decides it: the plan wanted branches over several tables, and Nessie offers them for Iceberg tables. Delta can be used as another table store, without branches.

## Related

- [ADR 0089](0089-local-stack-ducklake-duckdb.md), [ADR 0137](0137-carry-load-history-between-stacks.md) and [ADR 0140](0140-puddle-pond-and-lake.md)
