# ADR 0076: Opt-in TLS inside the generated stack

## Status

Accepted (2026-12-03). Off by default; a plain `phlo init` and `phlo services init`
render exactly as before.

- Decision owner: Phlo project maintainers

## Context

Services in the generated Compose stack talk to each other in plain text on the
project network. That is a fair default for one machine, but a project that wants
encrypted traffic between its own services (or to run beyond a laptop) had no
supported way to ask for it: `TRINO_HTTPS_ENABLED`, `POSTGRES_SSL_MODE` and
`MINIO_SERVER_URL` existed as environment knobs that wired nothing. Phlo is a
framework: hardening is opt-in, never refused, and generated defaults stay safe.

## Decision

1. **One source of truth.** `tls: {enabled: true}` in `phlo.yaml`.
   `phlo services init --tls` records it there (as `--profile` records
   `services.enabled`), so `services add`, `services upgrade` and a re-init keep
   it. Generation turns it into `PHLO_TLS_ENABLED=true` in the project
   environment; clients read only that.
2. **A local CA and per-service certificates.** `.phlo/certs/` (git-ignored,
   keys `0600`) holds `ca.crt`, `ca.key`, a PEM bundle and a Java truststore (the
   CA plus the public roots, so pointing a client at it keeps the internet
   reachable) and `<service>/server.{crt,key}`. Leaves are 825 days and carry the
   Compose service name, `localhost` and `127.0.0.1` as subject alternative names;
   the CA is 10 years. Generation uses `cryptography`, which core already depends
   on through `PyJWT[crypto]`; there is no new dependency.
3. **Rotation.** `phlo services init --tls --force` reissues every leaf and keeps
   the CA, so trust a user has imported survives. A missing CA is recreated (and
   every leaf with it). `phlo doctor --security` reports TLS off as `info` and
   certificates expiring within 30 days as `warn`.
4. **Files, not images or environment.** Compose file secrets are bind mounts that
   ignore `uid`/`mode`, and a content secret cannot carry a private key without
   putting it in an env file. A generated one-shot `phlo-tls-setup` service copies
   `.phlo/certs` (read-only) into the named volume `phlo-tls`, giving each key to
   its service's user at `0400`; each service mounts only its own `subpath`. The CA
   key is never copied. The volume is excluded from `phlo backup`; it is rebuilt
   from `.phlo/certs`.
5. **A declarative overlay.** A service's `service.yaml` carries a `tls:` block
   (`certificate`, `client`, `owner`, `compose` overlay, replacement `files`) that
   `phlo.plugins.compose.tls` applies only when TLS is on. Providers describe their
   own TLS wiring; core owns the certificates, the mounts and the setup service.
6. **Ports stay put.** Trino serves HTTPS on 8080 (plain HTTP off), MinIO on
   9000/9001, Nessie on 19120 (HTTP off; its management port stays HTTP) and
   PostgreSQL on 5432, so host ports, Traefik labels and published URLs keep their
   numbers; only the scheme changes.
7. **Clients.** Containers that call these services get the CA mounted and the
   standard variables (`SSL_CERT_FILE`, `REQUESTS_CA_BUNDLE`, `AWS_CA_BUNDLE`,
   `PGSSLMODE=verify-full`, `PGSSLROOTCERT`). The Python settings in `phlo-trino`,
   `phlo-nessie`, `phlo-minio`, `phlo-iceberg`, `phlo-postgres` and `phlo-dbt` pick
   `https` and verify against the CA (`.phlo/certs/ca.crt` on the host).

## Scope and limits

In scope: PostgreSQL, MinIO, Nessie and Trino as servers; Dagster, `phlo-api` as
clients. Left plaintext, on purpose and listed in the guide: `phlo-api`'s and
Observatory's own listeners, PostgreSQL still **accepts** plain connections (so
services without TLS support keep working; the stack's clients use
`verify-full`), Nessie's metrics port, and optional services that reach these over
`http://` (Superset, Grafana, Prometheus, Traefik routes, `trino-preview`,
OpenMetadata, Polaris, Hasura). Trino answers a request without a server name
(an IP address) with its own self-signed internal certificate, so clients connect by
host name.

## Consequences

- Default renders are byte-identical; there is nothing to configure to stay off.
- Turning TLS off needs `phlo services init --force` so Trino's bundled files are
  rewritten.
- Optional services outside the scope above need their own wiring before they can
  share a TLS stack; the guide lists them.
