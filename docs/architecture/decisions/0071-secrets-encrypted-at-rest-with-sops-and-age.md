# ADR 0071: Secrets encrypted at rest with SOPS and age

## Status

Accepted (2026-12-03). Builds on generated credentials and file-mounted secrets (#984), [ADR 0069](0069-whole-lakehouse-backup-and-in-place-restore.md) for backups and [ADR 0070](0070-in-place-lakehouse-upgrade.md) for upgrades.

- Decision owner: Phlo project maintainers

## Context

`phlo services init` generates every credential a lakehouse needs. They lived in
`.phlo/secrets/.env`: plaintext, mode `0600` and ignored by Git. That has three
costs:

- The file cannot be committed, so a second machine, a teammate or a rebuilt
  laptop has no copy of the credentials the data volumes were initialised with.
- Every backup holds the credentials in plaintext.
- Anything that can read the project directory can read every credential.

The roadmap names a pluggable secret provider with SOPS and age as the
single-host default. SOPS is a widely used format for encrypted configuration
files that can be committed; age is a small, modern public-key encryption tool.
Requiring the `sops` and `age` binaries would break plug and play: a fresh
`phlo init` must work with nothing else installed.

## Decision

1. **Encryption is opt-in.** Projects keep plaintext `.phlo/secrets/.env` by
   default, so a local or internal lakehouse needs no key. `phlo secrets
   encrypt` (or `phlo services init --encrypt-secrets`) moves them into
   `.phlo/secrets.sops.env`, a SOPS dotenv file encrypted to one or more age
   recipients. It is listed in the shared `.phlo/.gitignore` so it is committed
   with the project. Both forms at once are refused; `phlo secrets decrypt`
   turns encryption off again.
2. **phlo implements the format.** `phlo.config.sops_dotenv` reads and writes
   what `sops` writes for a `.env` path: AES-256-GCM per value with the key name
   as additional data, a data key age-encrypted to each recipient, and an
   encrypted SHA-512 MAC over the values. A file changed without the key is
   rejected. age encryption comes from `pyrage` (bindings to the Rust `age`
   crate). `sops decrypt` and `sops edit` work on the file; phlo refuses SOPS
   features it does not implement (key groups, comment selection) rather than
   half-reading them.
3. **The key stays outside the project.** phlo looks for age keys where `sops`
   does: `SOPS_AGE_KEY`, `SOPS_AGE_KEY_FILE`, then `sops/age/keys.txt` in the
   user configuration directory. When encryption is turned on and no key
   exists, phlo creates one there (mode `0600`) and says to back it up.
4. **No plaintext on disk once encrypted.** One store (`phlo.config.project_secrets`) serves
   every reader: settings classes, `load_project_env`, preflight, ports and
   upgrade planning see the decrypted values as the secrets layer, with the same
   precedence the plaintext file has. When phlo runs Compose it exports the
   values into Compose's environment (a variable already set in the shell still
   wins) and the whole set as `PHLO_PROJECT_SECRETS`, which Compose copies into
   services that run project code as `/run/secrets/phlo-project-secrets.env`.
   Code inside those containers reads that file; the key never enters a
   container. `phlo secrets exec` gives the same environment to any command.
5. **Fail closed.** Without a key that opens the file, every command that needs
   a credential stops and names the recipients and the key file location.
   Restore checks that this machine can open the backup's secrets before it
   changes anything.
6. **Small diffs.** Rewriting unchanged secrets leaves the file byte for byte;
   a change re-encrypts only the changed values, as `sops` does.
7. **Team access.** `phlo secrets recipients add` encrypts the data key to
   another age key. `remove` rotates the data key; the credentials themselves
   still need rotating, because the removed key may hold an older copy.

## Consequences

- Backups and upgrades carry the encrypted file with the data. Restoring a
  backup from before encryption puts its plaintext secrets back and removes
  the encrypted file, so the restored data and credentials always match.
- For an encrypted project, losing the age key loses the credentials. phlo
  says so when it creates the key, and `phlo doctor` reports whether this machine can read them.
- Compose files generated before this change mount `.phlo/secrets/.env`
  directly. `phlo secrets encrypt` refuses until the project is regenerated
  (`phlo upgrade apply` or `phlo services init --force`).
- Scripts that drove Compose with `--env-file .phlo/secrets/.env` use
  `phlo secrets exec -- docker compose ...` instead.
- Other providers (OpenBao/Vault, cloud secret managers) can sit behind the
  same store later; this decision does not add them.
