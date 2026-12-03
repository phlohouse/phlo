# ADR 0078: Opt-in Trino query audit log through the HTTP event listener

## Status

Accepted (2026-12-03). Builds on ADR 0076 (provider-generated service files).

- Decision owner: Phlo project maintainers

## Context

Nothing records who ran which SQL against the lakehouse. What exists today
covers other questions:

- The API's operation journal (`.phlo/audit/operations.jsonl`) records the
  Query page's attempts, not notebooks, Superset, dbt, Dagster or the Trino
  CLI, and not duration, rows or errors.
- The Trino usage bundle (`phlo_trino/usage`) posts completed events to the API,
  which keeps only table inputs and discards SQL and user. It needs the API,
  catalog changes and a service credential.
- The compliance audit chain is for regulated mode and records governance
  decisions, not queries.

Trino can report every query itself. Phlo's Trino 483 image ships these event
listeners: `http`, `kafka`, `mysql`, `openlineage` and `loki`.

## Options considered

| Listener | Needs | Verdict |
| --- | --- | --- |
| `mysql` | A MySQL server. The default stack has none (OpenMetadata's is optional and private to it). | New database service. |
| `kafka` | Kafka, an optional service. | Not in the default stack. |
| `loki` | Loki, in the optional observability profile. | Not in the default stack. |
| `openlineage` (console) | Nothing, but it writes lineage events to the container log. It lacks the SQL text and user in a usable form and is lost with the container. | Not an audit trail. |
| `http` to the API | The API, a service credential and a new endpoint. The API is optional and the usage endpoint refuses SQL by design. | Couples audit to an optional service. |
| `http` to a small sink | One small container. | Chosen. |

## Decision

1. **Opt-in by one key.** `trino.audit_log` in `phlo.yaml` (`true`, or a mapping
   with `retention_days`). Without it nothing is generated: the Trino and preview
   files are the bundled ones and no extra service joins the stack.
2. **Capture with Trino's built-in `http` event listener**, completed events
   only, on the main Trino and on the read-only `trino-preview` server behind
   Observatory's Query page and notebooks. The listener registration is
   rendered through the ADR 0076 hook; the preview bootstrap also gets one
   `cp` line so its tmpfs configuration contains the listener file.
3. **Land events in a `trino-audit` companion service** (a pinned
   `python:3.13-alpine` running a standard-library script, read-only
   filesystem, no capabilities, no published port). It reduces each event to
   one JSON line (time, engine, user, principal, source, query type, tables, SQL,
   duration, CPU time, rows and bytes read, rows returned and written, peak
   memory, state, error) and appends it
   to `.phlo/audit/trino/queries-YYYY-MM-DD.jsonl`, a bind mount owned by the
   operator. Plain files need no credentials, no schema and no extra client;
   they survive container recreation, backups copy them, and `phlo audit
   queries` reads them directly.
4. **A service can be gated on a `phlo.yaml` key.** `enabled_by` on a companion
   service declares the dotted key; the companion joins the stack only when it
   is set. `phlo services init`, `add` and `upgrade` apply it. Starting an
   already generated stack is unaffected.
5. **Retention is optional.** `retention_days` makes the sink delete daily files
   older than that; unset, files are kept forever.
6. **`phlo audit queries`** filters by `--user`, `--since`, `--status` and
   `--limit`, and `phlo doctor --security` reports `trino.query_audit_log`
   (`info` when off, `ok` when on).

## Consequences

- Delivery is best effort. Trino retries three times; while the sink is down
  or restarting events are lost, and there is no tamper evidence. It is an
  operational log, not the regulated-mode audit chain.
- The sink listens on the project's internal network without a credential, so
  any container in the stack could add a record. The log shows what Trino and
  well-behaved services reported; do not treat it as proof against a
  compromised container.
- Preview queries carry the preview identity Trino sees (a per-environment
  `phlo_api_preview_*` user), not the Observatory user. The API's own journal
  names that person.
- Full SQL text, including literals, is stored. The files are mode `0700` in
  `.phlo/audit/trino`; treat them like the project's other secrets.
- A later destination (Postgres, Loki, an object store) only needs a different
  sink; Trino's configuration does not change.
