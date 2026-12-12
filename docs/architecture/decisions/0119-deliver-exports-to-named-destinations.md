# ADR 0119: Deliver exports to named destinations

## Status

Accepted (2026-12-12).

- Decision owner: Phlo project maintainers
- Builds on ADR 0082 (declared capabilities, not engine names), ADR 0086 (opt-in, off by default) and ADR 0104 (destinations chosen by URL).
- Roadmap: 0.21.0 "deliver data out".

## Context

`@phlo.export` published a complete, checksummed set of files to a local folder and refused any `://` destination. Getting the set to the people who use it (a client's bucket, an SFTP drop box, a warehouse table) needed a hand-written step after every export, with its own credentials and none of the export's guarantees. A contract manufacturer delivers the same export to many clients, each with a different place and credentials, and those differ again between environments.

## Decision

1. **An argument on the existing decorator.** `@phlo.export(deliver_to=[...])` names where each published set goes. No new decorator: one decorator family per stage, policies as arguments. The local publication stays the source of truth; delivery happens after it.
2. **Named destinations in `phlo.yaml`.** `exports.destinations` maps a name to a URL (`to`), a `layout` and the destination's own settings. Code names destinations; configuration says where they are, so one export serves each client and each environment. `${NAME}` in any value is read from the project's secrets. Absent, nothing changes.
3. **Destinations are capabilities chosen by URL.** A new `export_destination` family: `match` (score), `check` (settings), `probe` (connect, write nothing) and `deliver`. The most specific match wins; no match or a tie is a configuration error. Core names no destination. `phlo-core-plugins` provides `file://`, `s3://` (any S3-compatible store) and `sftp://`; `phlo-postgres` and `phlo-clickhouse` provide table destinations. Cloud storage packages can add `gs://` and `az://` the same way.
4. **Fail closed, at-least-once.** Every destination is resolved before the writer runs. Every destination is tried; any refusal fails the run after the others, and the local set stays published for a retry or `phlo exports deliver`. Destinations make a repeated delivery safe: file destinations skip a run whose identical manifest is already there; table destinations record each run in `phlo_export_deliveries`. Errors show only a URL's scheme and host.
5. **Commit order a receiver can trust.** Files first, then the manifest, then `current.json` (`layout: runs`, mirroring the local export) or the manifest last in one replaced folder (`layout: latest`). Files are written whole. Postgres loads every table and the ledger row in one transaction; ClickHouse swaps each table with `EXCHANGE TABLES`.
6. **No silent trust.** S3 needs explicit keys or an explicit `credentials: environment`; SFTP needs the server's host key unless the user sets `verify_host_key: false`, and never uses the SSH agent or `~/.ssh`. Both are user choices, not defaults.
7. **Command line.** `phlo exports destinations` checks settings without connecting, `phlo exports test` connects, `phlo exports deliver` resends the current set (an authorised mutation, `lakehouse.export`).

## Consequences

- One export, many clients: adding a client is a `phlo.yaml` entry and a secret.
- Third-party packages can add destinations (Snowflake, BigQuery, Azure Blob, an HTTP upload) without changes to core.
- Delivery is not exactly-once across destinations: a retry re-sends to every destination, which each destination makes harmless.
- A retried run re-runs the writer, so a delivery-only retry needs a writer that produces the same files for the same run (the local export already required this).

## Alternatives considered

- **fsspec for every file destination.** Rejected for now: a large dependency tree whose URL handlers would not be phlo capabilities, and its SFTP backend does not verify host keys by default.
- **Destination URLs in code.** Rejected: credentials and per-client places would live in workflow code and change between environments.
- **A separate delivery asset downstream of each export.** Rejected: twice the assets, and the delivery could read a newer set than the one the run published.
