# ADR 0078: Optional S3 destination for backup sets, with encryption and object lock

## Status

Accepted (2026-12-03).

- Decision owner: Phlo project maintainers
- Builds on ADR 0069 (whole-lakehouse backup).

## Context

ADR 0069 writes a backup set to a local directory and tells the operator to copy it off the host. Hardening that copy (encryption at rest, immutability so ransomware or a mistaken delete cannot remove it) is the operator's job. Phlo is a framework: hardening is opt-in, the default stays as it is, and an explicit user choice is warned about, not refused.

## Decision

1. **One opt-in block.** `backup.remote` in `phlo.yaml` with `endpoint`, `bucket`, optional `region`, `prefix`, `encryption` and `object_lock`. Absent, nothing runs and `phlo backup create` is unchanged. There is no default endpoint.
2. **Credentials stay out of `phlo.yaml`.** `BACKUP_REMOTE_ACCESS_KEY` / `BACKUP_REMOTE_SECRET_KEY` (or `AWS_*`), read from the environment or the 0600 `.phlo/secrets/.env`, or from files named by `*_FILE` variables.
3. **Upload after create.** With the block set, `create` uploads the finished set (`--no-upload` skips it); `push` retries. A failed upload keeps the local set and exits non-zero. Objects are `<prefix>/<id>/<file>`, manifest last, so a partial upload is never listed.
4. **Encryption.** `sse-s3` or `sse-kms` with a `key_id` (https only, as S3 requires). Phlo reads the manifest object back and warns if the store does not report encryption. A store that cannot encrypt rejects the upload and the error names the fix, so the operator's explicit request is honoured rather than silently dropped.
5. **Object lock.** For a missing bucket Phlo creates it with object lock and default retention, and sets retention on each object. For an existing bucket without lock (lock cannot be enabled later), it warns with the fix and uploads without retention: warn, do not refuse, and do not create a different bucket.
6. **Same-host destinations are allowed with a warning.**
7. **Restore from remote.** `list`, `verify` and `restore` take `--remote`; the set is downloaded into `.phlo/backups` and the existing verification and restore run on it unchanged.
8. **No pruning.** Phlo neither prunes local nor remote sets, so retention cannot make a Phlo operation fail.
9. **S3 client.** The `minio` SDK, now a core dependency. It speaks S3 to AWS and compatible stores and handles multipart uploads and object-lock calls.

## Consequences

- Default projects gain a dependency but no behaviour.
- Governance mode can be bypassed by credentials with the bypass permission; compliance mode cannot. The docs say which to choose.
- `phlo doctor --security` gains `backup.remote_hardening` (info when off or unprotected, ok when encryption or object lock is on).

## Alternatives considered

- **Encrypt local sets with a Phlo-held key.** Rejected here: it adds key management and gives no immutability.
- **Shell out to `mc` or `aws` in a container.** Rejected: credentials on a command line or a mounted config, and another image to pull.
- **Refuse when the bucket lacks object lock.** Rejected by the opt-in rule: warn and explain.
