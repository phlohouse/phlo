# ADR 0108: Secrets in an external secret manager

## Status

Accepted (2026-12-09).

- Decision owner: Phlo project maintainers
- Builds on [ADR 0071](0071-secrets-encrypted-at-rest-with-sops-and-age.md) (one secrets store, SOPS and age), [ADR 0106](0106-rotate-generated-credentials.md) (rotation) and [ADR 0069](0069-whole-lakehouse-backup-and-in-place-restore.md) (backups).

## Context

A project's generated credentials live in the project: plaintext `.phlo/secrets/.env` by default, or SOPS and age when opted in. Teams that already run a secret manager want the credentials there, with its access control, audit and versioning, rather than in a file each machine holds. ADR 0071 left room for this behind the same store. The `secret_backend` capability family existed but had no contract and no implementation.

## Decision

1. **Opt-in from one key.** `secrets: {provider: <name>, ...}` in `phlo.yaml` keeps the secrets in a secret manager. Absent, nothing changes: a plain `phlo init` keeps plaintext secrets. The other keys of the block are the backend's own settings, validated by the backend; credentials are refused there because `phlo.yaml` is committed.
2. **A small backend contract.** `phlo.capabilities.secrets.SecretBackend`: `validate`, `describe`, `read` and `write` the whole set, and `revision`/`read_revision` for backups. Backends load from the `phlo.secret_backends` entry point group by the name `provider` gives; core names none. Plugins also list it in the `secret_backend` capability family.
3. **One store, a third form.** `phlo.config.project_secrets` gains the `provider` form beside `plaintext` and `encrypted`. Every reader (settings, Compose, preflight, upgrade planning, rotation) goes through the store, so nothing else changes. Callers that asked "is it encrypted?" now ask "is it managed?" (no plaintext file). Two forms at once are refused.
4. **The host reads; containers never do.** phlo fetches the values on the host with the operator's own credential for the manager and hands them to Compose as it does for encrypted secrets. The manager's address and token never enter a container.
5. **Moving is explicit and restartable.** `phlo secrets use <provider> [--set key=value]` writes the values, reads them back, records the block in `phlo.yaml`, then deletes the local files; an interrupted move is finished by running it again. It refuses a location that already holds different secrets. `phlo secrets use file` moves them back. Writing an unchanged set is skipped.
6. **Backups record a version, not values.** A backup records the manager's revision; restore and rollback write that revision back as the newest, so data and credentials match. Restore checks first that the revision still exists, and refuses a local-secrets backup while a manager holds them.
7. **OpenBao first.** `phlo-openbao` implements the contract for OpenBao's KV version 2 engine, which is also HashiCorp Vault's API: token (`BAO_TOKEN`, `VAULT_TOKEN`, `~/.vault-token`) or AppRole sign-in, namespaces, a CA bundle, and check-and-set writes so concurrent writers cannot overwrite each other. It is in `phlo[defaults]` and `phlo[ducklake]`, inert until `phlo.yaml` names it, so a fresh project needs no extra install.

## Consequences

- A project can be shared through Git with no secrets file at all; access is whatever the manager grants.
- `phlo secrets rotate` works unchanged: each step is a new KV version.
- Every command that needs a credential contacts the manager once per process. If it is unreachable, phlo stops, as it does without an age key.
- Old KV versions must outlive backup retention for restore to put them back; the guide says so.
- Cloud secret managers can be added as further backends without core changes.

## Alternatives considered

- **Running OpenBao as a stack service.** Rejected: the stack's credentials would depend on a service inside the stack, and its unseal keys and root token would need a home of their own.
- **One KV entry per secret.** Rejected: a rotation changes several values together, and one entry gives one version to back up and restore.
- **Vault Agent or the CSI driver inside containers.** Rejected for now: it needs per-service changes and a credential in every container; the host-side handoff already exists.
