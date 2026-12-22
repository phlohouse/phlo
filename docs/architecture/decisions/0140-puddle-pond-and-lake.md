# ADR 0140: Three stacks named puddle, pond and lake

## Status

Accepted (2026-12-22).

- Decision owner: Phlo project maintainers
- Applies to `phlo.cli.templates.stacks`, the `phlo` extras of the same names, `phlo.operations.stack_move` and `phlo.operations.stack_copy`.
- Builds on [ADR 0089](0089-local-stack-ducklake-duckdb.md) (DuckLake and DuckDB), [ADR 0136](0136-dbos-as-an-orchestrator-without-services.md) and [ADR 0139](0139-dbos-worker-in-the-lakehouse-stack.md) (DBOS), and replaces points 1 and 3 of [ADR 0138](0138-move-between-stacks-with-one-command.md) (moves).

## Context

`phlo init` offered two stacks named after what they are made of, `ducklake` and `lakehouse`. The names did not say which to pick, and there was nothing between a project on one laptop and a lakehouse with a dozen containers. A team sharing one machine had to run Trino, Nessie and Dagster, or share a SQLite file.

## Decision

1. **The names say how much there is to run.** `puddle` is for one person without Docker, `pond` for a small team sharing one machine, `lake` for many people and tools at once. `lake` is what `lakehouse` was and stays the default. `phlo init` prints the one-line description of the stack it used and lists all three in its help.
2. **A stack is one entry of data.** It states its extra, providers, SQL dialect, services, settings and the orchestrator and SQL engine it starts with. The commands name no engine or store. The extra has the stack's name, and orchestrators have extras of their own, so any orchestrator goes with any stack.
3. **A puddle and a pond start on DBOS and phlo-transform.** Both run without a server. A lake keeps Dagster and dbt.
4. **A pond is a puddle's lake behind two services.** The catalogue goes in the PostgreSQL every stack already has, in a schema of its own, which is what lets several processes write. The files go in SeaweedFS. Selecting it for a pond does not make it the default store elsewhere.
5. **`DUCKLAKE_CATALOG: postgres` means the project's own PostgreSQL.** The address, user and generated password come from the project, so none of them is written down a second time.
6. **A move exports under the old stack's settings and imports under the new one's.** Two stacks can keep their tables in the same kind of store in different places, and one enabled object store replaces another, so no single process can read the old tables and write the new ones. The tables travel as Parquet files in the project. Each half runs where the project's assets run on that stack: in the orchestrator's container, or on this machine.
7. **A move keeps the orchestrator and the SQL engine.** Those are the project's choice, not the stack's.

## Consequences

- phlo-transform has to run on a user's machine, so its engine is published for macOS and Windows as well as Linux, in the same pinned image, and downloaded on first use.
- A move needs disk space for one more copy of the tables, and builds the new stack's images before it copies.
- A puddle has no Observatory: that needs Docker.
- `phlo try` runs dbt models on Dagster only, so a puddle or a pond has it when it is started with `--orchestrator dagster --transform dbt`. Elsewhere it says so and runs nothing.

## Alternatives considered

- **Names by size or purpose** (`small`, `team`, `production`). Rejected: production is a claim about how a project is run, not about its parts.
- **One stack with switches.** Rejected: the combinations that are tested would no longer have a name.
- **A second DuckLake store in one process, with other settings.** Rejected: settings, credentials and the enabled store are per process, and every table store would have to support it.
