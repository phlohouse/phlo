# ADR 0140: Three stacks named puddle, pond and lake

## Status

Accepted (2026-12-22). Amended 2026-12-29: `puddle` is the default.

- Decision owner: phlo project maintainers
- Applies to `phlo.cli.templates.stacks`, the `phlo` extras of the same names, `phlo.operations.stack_move` and `phlo.operations.stack_copy`.
- Builds on [ADR 0089](0089-local-stack-ducklake-duckdb.md) (DuckLake and DuckDB), [ADR 0136](0136-dbos-as-an-orchestrator-without-services.md) and [ADR 0139](0139-dbos-worker-in-the-lakehouse-stack.md) (DBOS), and replaces points 1 and 3 of [ADR 0138](0138-move-between-stacks-with-one-command.md) (moves).

## Context

`phlo init` offered two stacks named after what they are made of, `ducklake` and `lakehouse`. The names did not say which to pick, and there was nothing between a project on one laptop and a lakehouse with a dozen containers. A team sharing one machine had to run Trino, Nessie and Dagster, or share a SQLite file.

## Decision

1. **The names say how much there is to run.** `puddle` is for one person without Docker, `pond` for a small team sharing one machine, `lake` for many people and tools at once. `lake` is what `lakehouse` was. `puddle` is the default (amended below). `phlo init` prints the one-line description of the stack it used and lists all three in its help.
2. **A stack is one entry of data.** It states its extra, providers, SQL dialect, services, settings and the orchestrator and SQL engine it starts with. The commands name no engine or store. The extra has the stack's name, and orchestrators have extras of their own, so any orchestrator goes with any stack.
3. **A puddle and a pond start on DBOS and phlo-transform.** Both run without a server. A lake keeps Dagster and dbt.
4. **A pond is a puddle's lake behind two services.** The catalogue goes in the PostgreSQL every stack already has, in a schema of its own, which is what lets several processes write. The files go in SeaweedFS. Selecting it for a pond does not make it the default store elsewhere.
5. **`DUCKLAKE_CATALOG: postgres` means the project's own PostgreSQL.** The address, user and generated password come from the project, so none of them is written down a second time.
6. **A move exports under the old stack's settings and imports under the new one's.** Two stacks can keep their tables in the same kind of store in different places, and one enabled object store replaces another, so no single process can read the old tables and write the new ones. The tables travel as Parquet files in the project. Each half runs where the project's assets run on that stack: in the orchestrator's container, or on this machine.
7. **A move keeps the orchestrator and the SQL engine.** Those are the project's choice, not the stack's.

## Amendment (2026-12-29): a new project is a puddle

`phlo init` makes a puddle unless it is told otherwise. It is the stack that works on a machine with nothing but uv, the one the course uses, and one command moves it to a bigger stack when somebody needs that. A lake asked a newcomer for Docker, 8 GB of memory and several minutes before the first row.

- **A template can name its stack and its SQL engine.** The dbt templates bring dbt to any stack, because phlo-transform would not run their models. Templates that need services, such as `sling-replication`, start as a lake. What the user names wins.
- **An option that a puddle cannot follow is refused, not reinterpreted.** `--object-store` and `--wap` need a lake, and the error says to add `--stack lake`. Choosing the lake for the user would start a dozen services nobody named.
- **`phlo[defaults]` still installs a lake on Dagster.** Projects made before this have it in `pyproject.toml`, and would lose their packages at the next `uv sync`. New projects name their stack: `phlo[lake,dagster]`.

## Amendment (2026-12-31): dbt comes only with the stacks that use it

A puddle and a pond build models with phlo-transform, but their extras also installed dbt. That was 42 packages, including a 176 MB program that nothing on a puddle or a pond ran. `phlo[puddle]` and `phlo[pond]` now leave dbt out. `phlo init` adds the `dbt` extra when the user or the template picks dbt, and `phlo migrate stack` adds it when a project that uses dbt leaves the lake.

## Consequences

- phlo-transform has to run on a user's machine, so its engine is published for macOS and Windows as well as Linux, in the same pinned image, and downloaded on first use.
- A move needs disk space for one more copy of the tables, and builds the new stack's images before it copies.
- A puddle has no Observatory unless its user adds one ([ADR 0141](0141-services-without-containers.md)).

## Alternatives considered

- **Names by size or purpose** (`small`, `team`, `production`). Rejected: production is a claim about how a project is run, not about its parts.
- **One stack with switches.** Rejected: the combinations that are tested would no longer have a name.
- **A second DuckLake store in one process, with other settings.** Rejected: settings, credentials and the enabled store are per process, and every table store would have to support it.
