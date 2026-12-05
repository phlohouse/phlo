# ADR 0084: Engine-agnostic column masks and row filters, enforced by a query-engine capability

## Status

Accepted (2026-12-03). Builds on ADR 0076 (providers render service files from `phlo.yaml`).

- Decision owner: Phlo project maintainers

## Context

Every query-engine user reads every column and row of every table, including
personal data. Phlo is a framework: hardening is opt-in, a plain `phlo init`
lakehouse stays as it is, an explicit choice is warned about rather than
refused, and core must not name or import an engine; engines plug in through
capabilities. Trino's built-in file-based access control can mask columns
(`mask`) and filter rows (`filter`) per user, but its rules file is easy to get
wrong: Trino applies the first matching table rule only, denies any table no
rule matches, and exposes raw column statistics through hidden metadata tables.

## Decision

1. **Engine-agnostic policy, one top-level key, off by default.**
   `access_policies` in `phlo.yaml` lists tables with `column_masks` (column to
   SQL expression) and/or a `row_filter` (SQL predicate), scoped by `users`
   (restrict these) or `except_users` (restrict everyone else). Core
   (`phlo.security.access_policy`) validates the structure and names the key in
   errors (`access_policies.0.table: ...`); it knows no engine.
2. **A new capability, `access_policy_enforcer`.** An engine declares it with
   `get_access_policy_enforcers` returning `AccessPolicyEnforcerSpec`; the
   provider's `validate(policies)` checks what only the engine can (its SQL
   dialect). When the key is set, service-file planning looks the capability up
   and fails, with a message derived from that lookup, if nothing declares it.
   `phlo doctor --security` reports `data.access_policies`: `info` while unset,
   `warn` when invalid or unenforceable.
3. **`phlo-trino` implements it, for both servers.** Using ADR 0076's
   `file_generator`, the main Trino gets `trino/access-control.properties`
   (`access-control.name=file`) and `trino/access-control.json`. Restricted
   users get `SELECT` only and no `$` metadata tables of the table; everyone
   else keeps all privileges through a closing rule. Rules apply in every
   catalog unless `catalog` is set, so branch catalogs are covered. Two entries
   that could match one user on one table are rejected, since the second would
   never apply.
4. **The preview server gets the same masks.** The read-only `trino-preview`
   behind Observatory's Query page and notebook SQL runs as service identities,
   not as the person at the keyboard, so every identity there is restricted
   whatever `users` says. Its entrypoint merges the generated table rules ahead
   of the rules phlo-api wrote; operator preview provisioning does the same.
5. **Users only.** Phlo knows users. Groups need a group provider Phlo does not
   configure, so a group rule would silently never match and leave data
   readable; Iceberg catalogs have no SQL roles.

## Consequences

- Another engine adopts the feature by declaring the capability; no core change.
- Without authentication a user name is only a claim, so `users` is not a
  security boundary until the engine authenticates; `except_users` fails closed
  for names not listed. The reference says so.
- A restricted user is read-only on that table. Pipelines write as
  `phlo-dagster` and `dagster`; list them in `except_users`.
- Policies do not cover access that bypasses the engine (object storage, Nessie).
- Removing the key and running `phlo services init` deletes the generated files.
