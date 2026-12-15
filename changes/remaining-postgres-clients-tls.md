### Fixed

- Polaris and its bootstrap, phlo-catalog, and Airbyte (server, bootloader and Temporal) now reach PostgreSQL with `sslmode=verify-full` against the stack's CA when internal TLS is on, instead of in plain text. A test now fails for any packaged service that depends on Postgres without a `tls` block.
- Airbyte: its database migrations failed with `type "public.actor_type" does not exist` once the database had a schema named after the database user (phlo creates `phlo`), because they ran in that schema. Airbyte's JDBC URLs now pin `currentSchema=public`.
