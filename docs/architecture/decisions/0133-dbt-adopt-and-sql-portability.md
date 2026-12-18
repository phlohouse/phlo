# ADR 0133: Adopting dbt projects and one SQL portability check for every engine

## Status

Accepted (2026-12-18).

- Decision owner: Phlo project maintainers
- Applies to `phlo-dbt` (`phlo dbt adopt`, `phlo dbt portability`), `phlo-duckdb` (`phlo duckdb portability`) and `phlo.sql_portability`.

## Context

Most teams that could use Phlo already run dbt on a warehouse: Snowflake, BigQuery or Databricks. Their projects name warehouse databases, use the warehouse's SQL dialect and rely on its adapter defaults. Phlo only had a DuckDB-to-Trino check (`phlo duckdb portability`), and nothing that moved a project in. Moving one by hand showed three ways it goes wrong quietly: SQL that parses on the new engine but means something else (Trino's `CAST(text AS DATE)` rejects the timestamp text Snowflake and DuckDB accept; `GROUP BY ALL` means something else on Trino), incremental models that change behaviour because adapters default to different strategies, and models that, once sources and models share one catalogue, write over the raw table they read.

## Decision

1. **One engine-neutral check.** `phlo.sql_portability` works on sqlglot dialect names and knows no Phlo engine. `check_sql(read, write)` reports a statement when the source and target readings differ, the target cannot read it, it calls a function the target writes another way, or it uses syntax the target lacks. `port_sql` rewrites a statement only when the result checks clean on the target; otherwise it leaves the file and lists it. `phlo duckdb portability` is this check read as DuckDB and written as Trino.
2. **Targets come from capabilities.** The target dialect is the engine Phlo runs dbt on (`resolve_dbt_runtime_config`), or the `sql_dialect` its query-engine capability declares. An engine may offer `sql_function_names()`; DuckDB does, so its own aliases are not reported. Dialect facts (which dialects accept `::`, `GROUP BY ALL` or lenient date casts, adapter default incremental strategies) describe SQL languages and live in the check, not in engine plugins.
3. **Adopt copies and adapts, never edits the original.** `phlo dbt adopt` copies the project without build output or credentials, removes warehouse databases from sources and model configs (keeping comments, and checking each YAML edit loads as intended), optionally points sources at one schema, ports SQL, keeps the old adapter's incremental strategy, and reports what needs a hand rewrite. The source dialect comes from the project's own profile (`type` only) or `--from`.
4. **Models never write over their sources.** Adopt gives a model or seed its own schema when it shares a name with a source table in the schema Phlo builds in and sets no schema of its own; only those resources change, and `phlo-dbt` refuses, as a required setup error, to load any project whose model, seed or snapshot relation is also one of its sources' relations.
5. **Jinja blocks are not rewritten.** `{{ }}` expressions survive a rewrite as placeholders that must each come back exactly once; files with `{% %}` blocks are checked with the blocks removed and listed for a hand rewrite.

## Consequences

- An existing dbt project moves into any Phlo stack with one command and a short, explicit list of hand rewrites.
- `phlo dbt portability --to trino --to duckdb` checks a project against several engines, which also covers moving between Phlo stacks.
- The check is static: a function that exists on both engines but behaves differently for some column type is still only found at run time.
- A project that already wrote a model over a source table now fails to load until it gives the model its own schema or name.

## Alternatives considered

- **Run every statement on the target engine (EXPLAIN).** Rejected as the default: it needs the stack running and every upstream table to exist. `phlo materialize` remains the final check.
- **Rewrite inside `{% %}` blocks.** Rejected: sqlglot moves comments and clauses, so a block marker's position cannot be preserved reliably.
- **Map warehouse databases to lakehouse catalogues.** Rejected: one lakehouse catalogue serves all sources and models, and dbt's default (`target.database`) already routes sources to a write-audit-publish branch.
