# ADR 0134: Warehouses are named connections that each engine reads through one capability

## Status

Accepted (2026-12-18).

- Decision owner: Phlo project maintainers
- Applies to `connections:` in `phlo.yaml`, `phlo.connections`, the `connection_type` capability, `phlo-snowflake`, `phlo-bigquery`, `phlo-databricks`, and `phlo-sling`'s `connection://` export destination ([ADR 0119](0119-deliver-exports-to-named-destinations.md)).

## Context

Snowflake, BigQuery and Databricks are the most common primary platforms in the companies phlo targets, and phlo tested none of them as a source or a destination. Sling could already reach them, but only through connections each user wrote as environment variables in Sling's own format, with the credential inline. dlt needed its own credentials in its own format, and export delivery had no warehouse destination beyond Postgres and ClickHouse. Each engine would have needed the same warehouse described three times.

## Decision

1. **Name each outside database once.** `connections:` in `phlo.yaml` maps a name to a `type` and its settings. Credentials are `${NAME}` references to project secrets, resolved by the same lookup as alerts and exports. `sling:` holds extra Sling properties, passed through as written.
2. **A capability per type, no type in core.** `connection_type` providers (`check`, `sling_connection`, `sqlalchemy_engine`, `probe`) turn a connection into what each engine needs. `phlo.connections` resolves a name, refuses unknown names, uninstalled types, missing secrets and settings the type rejects before anything connects, and never puts a credential in a message.
3. **Engines take the name.** Sling: `source_conn`/`target_conn` and `phlo sling run` accept it; phlo puts the resolved connection in Sling's environment, replacing any variable of the same name, and carries `use_bulk: false` into writes, which Sling otherwise reads only from target options. dlt: `phlo.connections.sqlalchemy_engine(name)` is its `credentials`. Exports: `connection://<name>/<schema>` loads each tabular output with Sling, streamed as Arrow so no file reader is downloaded.
4. **Exactly one way to sign in, chosen by the user.** Each type demands one credential setting. BigQuery uses ambient Google credentials only with `application_default: true`. A Databricks service principal gets an OAuth token minted for Sling, which signs in with tokens only.
5. **Proven against emulators under the vendors' host names.** A TLS front signed by the project's CA answers as `*.snowflakecomputing.com`, `bigquery.googleapis.com` (with Google's token service) and `*.cloud.databricks.com`, in front of fakesnow, goccy's BigQuery emulator and a DuckDB-backed Thrift emulator of the Databricks SQL warehouse protocol. Drivers take their production code paths. Bulk paths the emulators lack are turned off with `sling:` settings in the tests.

## Consequences

- One declaration serves Sling, dlt, exports and `phlo connections test`; another package can add a type (Redshift, an outside Postgres) without core changes.
- The three packages ship as preview: real accounts, and each vendor's bulk loading through stages, volumes and buckets, are not yet tested.
- `phlo-snowflake` now has two ways to configure Snowflake: `SNOWFLAKE_*` settings for its query engine, and `connections:` for reading and delivering. They answer different questions (where queries run, where data comes from or goes) and may name different accounts.
- Extra CA certificates in `.phlo/certs/*.crt` now join the TLS trust bundle every service uses, not only the Dagster containers' store, so a corporate proxy's CA reaches the API too.

## Alternatives considered

- **A warehouse table-store or query-engine capability.** Rejected for this step: reading and delivering do not need phlo to own tables in the warehouse, and each would be a far larger surface.
- **Sling connections only.** Rejected: dlt and the probe would still need their own credentials.
- **Per-engine settings blocks (`sling.connections`, `dlt.credentials`).** Rejected: the same warehouse would be described several times, and secrets would be spread across them.
