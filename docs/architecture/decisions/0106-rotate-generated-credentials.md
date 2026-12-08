# ADR 0106: Rotate generated credentials from service declarations

## Status

Accepted (2026-12-08).

- Decision owner: Phlo project maintainers
- Builds on ADR 0071 (secrets encrypted with SOPS and age) and the generated, file-mounted credentials of #984.
- Roadmap: Phase 1, `phlo secrets rotate`.

## Context

`phlo services init` generates every credential the stack needs, and the services receive them as files. Changing one by hand is easy to get wrong: several services keep the credential in their own data after the first start (the PostgreSQL role, Superset's and Grafana's admin users, Superset's encrypted connection secrets, OpenMetadata's MySQL accounts and admin, Polaris's root principal), so a new value in the project's secrets alone locks every client out. Others are read only at start, and some must never be replaced because data depends on them (the PII hashing key, the electronic signature key).

## Decision

1. **Each service declares how a secret rotates.** Under a generated secret in its manifest's `env_vars`, a service declares `rotate:`:
   - `restart`: the service reads the value when it starts.
   - `apply: module:function` (and optionally `verify:`): the service keeps the credential in its own data, so `apply` changes it in the running service; called with the values swapped, it changes it back. `verify` checks the new value once the stack has restarted.
   - `refuse: <reason>`: replacing the value would break data phlo cannot repair.
   - `impact:` tells people what rotation does to them (signs everyone out, a new admin password).
   A generated secret without a declaration is not rotated. Core names no service: it reads these declarations, so a plugin's service rotates the same way.
2. **One order.** `phlo secrets rotate [NAMES]` writes the new values to the project's secrets (encrypted under a new data key when encryption is on), keeping each old value under `PHLO_ROTATION_PREVIOUS__<NAME>` in the same store; runs every `apply` in service dependency order while the stack still runs; recreates the running services so every client gets the new values; waits until they are healthy; runs every `verify`; then drops the old values. Services never receive the old values.
3. **Fail closed, undo on failure.** Any failure, including unhealthy services after the restart, changes each applied credential back in reverse order, restores the old values and recreates the services again. If changing a credential back fails, both values and the run's record (`.phlo/state/secret-rotation.json`, names only) are kept, further rotations are blocked, and `phlo secrets rotate --rollback` retries the undo. Secrets set in the shell, secrets without a value, and credentials kept by a service that is not running are not rotated.
4. **Values stay off command lines.** `apply` and `verify` pass credentials to containers on standard input; PostgreSQL gets a SCRAM verifier computed by phlo, never the password.

## Consequences

- Rotating the default stack recreates its running services: a short outage, which `--dry-run` describes first.
- Credentials issued elsewhere (`generate: false`, or an identity provider's client secret) are changed where they are issued and set with `phlo secrets set`.
- Credentials a service issued itself are rotated to the project's generated value. The Polaris writer and reader principals are reset through Polaris's management API and saved to `.phlo/polaris-principals.json` for the catalog clients. The generated preview Trino's per-environment passwords are derived from `PHLO_V1_PREVIEW_PASSWORD_KEY`, and rotation re-derives the API's password files and the server's hashes before the restart. Existing passwords are kept until the first rotation, so a restart never changes them under a running server.
- Native development processes must be stopped first, since a rotation cannot restart them.
