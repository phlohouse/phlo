# ADR 0115: Fivetran connections as ingestion assets

## Status

Accepted (2026-12-10).

- Decision owner: Phlo project maintainers
- Follows the connector-managed pattern of `phlo-airbyte` and the ingestion provider contract in [ADR 0111](0111-validate-workflows-with-their-ingestion-provider.md).

## Context

Many teams already pay Fivetran to extract SaaS and database sources. Phlo could not see those syncs: downstream models ran on their own schedule, a failed sync went unnoticed in phlo, and lineage stopped at the landed tables. Fivetran is a hosted service with a REST API; it keeps connector credentials and writes straight to its destination, so phlo never handles the rows.

## Decision

1. **One opt-in package, one decorator.** `phlo-fivetran` adds the ingestion provider `fivetran`, so a connection is declared with `@phlo.ingest.fivetran("<connection id>", ...)` and becomes one asset, `fivetran_<name>`. Core names nothing Fivetran-specific; `phlo.ingest` resolves the provider by name.
2. **Phlo never changes a connection.** Unlike Dagster's integration, which switches a connection's schedule to manual when it triggers a sync, phlo only reads connection state and asks for syncs. Schedule, schema and pause state stay Fivetran's.
3. **Who starts syncs is an argument.** `schedule="phlo"` (default) starts a sync per run (`cron=`, `phlo materialize`, downstream runs). `schedule="fivetran"` leaves syncs to Fivetran and uses `RunSpec.watch`: a sensor reads the connection's last completed sync time and starts a run that records that sync without starting another.
4. **Fail closed.** Fivetran has no job ids; a sync is finished when the later of `succeeded_at` and `failed_at` moves past the value read before the sync, and succeeded when `succeeded_at` is the later. A paused or not connected connection is never synced, an unknown `sync_state` fails the run, a failed sync fails it with Fivetran's reason, and a sync still running at `max_runtime_seconds` fails it naming its state. A running sync is joined unless `force=True`.
5. **Tables are declared or discovered.** `tables=` (as `schema.table` destination names) gives the asset its `output_tables` lineage up front and is checked against the connection's enabled tables before every sync. Omitted, each run records the enabled tables. The Sources page form fills `tables=` from Fivetran when the project's secrets are set; `phlo fivetran tables --dbt-source` prints dbt sources whose `phlo_asset_key` points at the asset.
6. **Credentials are project secrets.** `api_key` and `api_secret` must be `${NAME}` references (default `${FIVETRAN_API_KEY}` and `${FIVETRAN_API_SECRET}`); a plain value is refused and a missing secret fails naming `phlo secrets set`.
7. **Policies by declaration.** The provider declares `IngestionSupport(policy_application="none")`, so the shared resolver refuses `pii`, `on_schema_change` and `approve` with its usual message. `retention` is shared code and applies to the declared tables.
8. **Sources page and API.** The package declares the `fivetran.source` contribution and its authoring provider; phlo-api gains a `fivetran` extra, picked up automatically when the package is installed.

## Consequences

- Tested against a fake of Fivetran's REST API served over HTTP, built from Fivetran's API reference. It has not run against a real account, so the package is preview.
- A connection is one asset, not one asset per table: phlo's grouped execution cannot carry `cron` or a watch, and one sync lands every table at once. dbt sources link through `phlo_asset_key`.
- Querying landed tables needs a destination a phlo query engine reads; Fivetran's cloud cannot reach a laptop-only stack.

## Alternatives considered

- **Wrap `dagster-fivetran`.** Rejected: it ties the package to the Dagster adapter, and by default it changes the connection's schedule.
- **Switch the schedule to manual on trigger.** Rejected: phlo does not change user configuration silently; the run warns instead.
- **One asset per table in a run group.** Rejected for now: group members cannot carry `cron` or a watch, so each table would sync the connection separately.
