# ADR 0082: Components declare capabilities; shared code never checks engine or service names

## Status

Accepted (2026-12-03).

- Decision owner: Phlo project maintainers
- Builds on ADR 0033 (hook-based capability plugins) and ADR 0076 (provider-generated service files).

## Context

Phlo is plug and play: any engine or service that can support a feature should get it, and swapping one provider for another should be a selection change. An audit found shared code that still asked *which* component it was talking to: schema contracts and full refresh checked for `dlt` and `dbt` asset kinds, and service manifests named `minio`, `nessie` and `trino` in `depends_on` and connection strings. RustFS could be installed but nothing used it, and Sling, Airbyte, Kafka and Phlo Transform assets were invisible to contracts.

## Decision

1. **Components declare; shared code reads declarations.** No shared module compares an engine, tool or service name to decide behaviour. A component that does not declare a capability does not get the feature, with an error that says what to declare or enable.
2. **Asset roles** (`phlo.capabilities.asset_roles`): the `asset_type` tag (`ingestion`, `transform`), landed tables in `metadata.table_name` / `metadata.output_tables`, and `phlo/full_refresh: supported` when a run honours whole-table replacement.
3. **Service roles** (`phlo.plugins.discovery.service_roles`): a manifest lists the roles it fills under `provides` (with the values consumers need) and the roles it needs under `requires`. Selection binds each required role to the enabled provider, or the one installed provider marked `default: true`, adds it to `depends_on`, and fills `{{role.key}}` placeholders. Generated Compose holds only concrete names. Copied files read role values from the container environment (`${ENV:S3_ENDPOINT}` in Trino catalogs).
4. **Fail closed on ambiguity.** Two enabled providers of one role, a role without a provider, or a placeholder for an undeclared role fail generation. Only a default provider is chosen implicitly.
5. **Defaults do not move.** The default stack binds the same providers as before; generated Compose differs only in dependency order.

## Consequences

- `object_store` is the first service role: MinIO and RustFS provide it, and Trino, Nessie, Polaris, Dagster and Airbyte require it. `phlo services remove minio` plus `phlo services add --service rustfs` moves the lake to RustFS.
- `phlo services init --force` now keeps the project's `services.enabled` / `services.disabled` lists; before, a re-init brought removed defaults back.
- Further roles (catalog, query engine, metadata database) and capability-based quality, table-store and transform-adapter access follow the same pattern in later changes.
- **Event sources**: `/v1/events` and the service snapshots read `event_source` capabilities (`phlo.capabilities.events`): a run source lists runs and code locations, a ref source reports whether the catalog ref exists. Dagster and Nessie declare them; a stack with a different orchestrator or no catalog feeds events from whatever is installed and never waits on a source nobody declared. The default stack observes the same sources as before.
- Python fallbacks used outside containers (for example a default `http://minio:9000`) remain until host-side role resolution lands.

## Alternatives considered

- **Keep names and add special cases per provider.** Rejected: each new provider would need edits in every consumer.
- **Compose-level aliases (RustFS answering as `minio`).** Rejected: hides the swap, keeps MinIO-named variables and credentials, and cannot express two roles.
- **A project-wide preference key for ambiguous roles.** Deferred: enabling exactly one provider is explicit and needs no new configuration.
