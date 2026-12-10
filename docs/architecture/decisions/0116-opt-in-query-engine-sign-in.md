# ADR 0116: Opt-in sign-in for the stack's query engines

## Status

Accepted (2026-12-10).

- Decision owner: Phlo project maintainers
- Builds on [ADR 0080](0080-internal-tls.md) (internal TLS) and [ADR 0086](0086-opt-in-sign-in-for-web-uis.md) (opt-in sign-in for web UIs). Follows #1465, which removed the Trino sign-in settings phlo never applied.

## Context

Trino in a generated stack takes the user name a client sends and checks nothing. Any program that reaches the port can act as anyone, and `access_policies` rules keyed on a user name can be bypassed by naming another user. The `TRINO_AUTH_TYPE`, `TRINO_LDAP_*` and `TRINO_OAUTH2_*` settings looked like a fix but were never applied (#1465).

Hardening in phlo is a user choice: off for a plain `phlo init`, one switch to turn on, nothing extra to set up. The stack's own services (Dagster and dbt, the API, Superset, the CLI) are the clients that need identities, and phlo already generates and rotates their credentials.

## Decision

1. **One switch.** `query_auth: {enabled: true}` in `phlo.yaml`, recorded by `phlo services init --query-auth`, which also records `tls`. Passwords never cross the network in clear text, so generation refuses `query_auth` without `tls`, and clients refuse to send a password over HTTP.
2. **Services declare identities, engines declare that they check them.** A service manifest's `query_identity` names its user, its access (`read` or `write`) and the generated secret that holds its password. A query engine's manifest declares `query_auth` with the path where it reads the identities. Core gathers the identities of the services in the stack into one root-only Compose config for the engine and gives each client its user and password only when the switch is on. Core names no engine; an engine without `query_auth` cannot be used with the switch on.
3. **Trino hashes at start-up.** Trino's entrypoint turns the identities file into a PBKDF2 password file and a group file (`phlo_read`, `phlo_write`) owned by the Trino user, then starts with `http-server.authentication.type=PASSWORD`. File access rules give write identities ownership of catalogs, schemas and tables, read identities `SELECT` only, and everyone else nothing. No identity may act as another. `access_policies` rules come first.
4. **Every client signs in as itself.** Dagster and dbt as `phlo-dagster`, the API as `phlo-api`, Superset as `superset` (read), and the CLI and people as `admin`. Each password is a generated secret that `phlo secrets rotate` changes.

## Consequences

- A plain project is unchanged: no files, settings or passwords take effect until the switch is on.
- Sign-in for people through the identity provider (OAuth2 or LDAP) is not included; people use the `admin` identity. It can be added as another source of identities later.
- Turning the switch on for an existing stack needs `phlo services init --query-auth` and a restart; Superset's registered connection is updated in place.
- An engine plugin opts in by declaring `query_auth` and turning the identities file into its own sign-in.
