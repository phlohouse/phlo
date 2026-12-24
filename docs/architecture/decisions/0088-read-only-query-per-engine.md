# ADR 0088: Notebook SQL runs on the selected query engine's read-only path

## Status

Accepted (2026-12-05). Amended by [ADR 0158](0158-change-data-and-access-with-sql.md): SQL that changes tables takes a path of its own.

- Decision owner: Phlo project maintainers
- Builds on ADR 0082 (declared capabilities, not engine names).

## Context

Observatory notebooks ran SQL cells through the Query page's Trino preview coordinator, and the API, the run kinds, the stored cell engine and the UI all said "Trino". A project on ClickHouse (or any other engine) could not use SQL cells. The Query page's guarantees (one read-only statement, bound to one environment's catalog, budgeted rows, bytes and time) belong to each engine's isolation, so they cannot be reused by quoting another engine's dialect.

## Decision

1. **A new capability family, `read_only_query`.** An engine plugin returns a `ReadOnlyQuerySpec` named like its `query_engine`. Its provider implements `ReadOnlyQueryEngine`: `scope`, `validate`, `run`, plus `sql_dialect` and `display_name`.
2. **Selection follows the query engine.** `resolve_read_only_query()` takes the selected `query_engine` and returns the read-only path with the same name. No path means a clear refusal naming the engines that have one. There is no fallback, because running a person's SQL on an engine nobody chose would be a silent change of isolation.
3. **Each engine owns its isolation.** Trino's path is the existing preview coordinator, registered by phlo-api because that is where the coordinator's configuration lives. ClickHouse's path validates the statement with its own dialect, runs with the server's `readonly=1` and byte and time limits, and serves only the project's default environment, because ClickHouse has no refs.
4. **Stored notebooks keep working.** A cell's engine `trino` is read as it is (a schedule's signature covers it) and means "the lakehouse engine"; new cells say `lakehouse`. The run kind `trino` is accepted as `sql`.
5. **Defaults do not move.** A Trino project runs the same coordinator with the same validation and budgets.

## Consequences

- The notebook list reports the selected engine's name and whether SQL cells can run, and the UI labels cells with it.
- Promotion of a cell to a dbt model parses with the engine's dialect.
- The Query page and the catalog browser still used the Trino preview coordinator; ADR 0091 moved them onto this contract.

## Alternatives considered

- **Move the Trino preview code into phlo-trino.** Rejected for now: the coordinator is configured through phlo-api settings and used by the Query page, readiness and asset previews.
- **Run SQL in the kernel with an engine client.** Rejected: kernels hold no credentials and no network access by design.
