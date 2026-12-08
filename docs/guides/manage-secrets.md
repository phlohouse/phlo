# Manage secrets

Every credential a Phlo lakehouse uses is generated per project by `phlo services init`. By default they live in `.phlo/secrets/.env` (mode `0600`, ignored by Git), which is all a local or internal lakehouse needs. When you want to commit them with the project, or keep them off disk in plaintext, turn on encryption with [SOPS](https://getsops.io) and [age](https://age-encryption.org). This guide shows how to read and change them, turn encryption on, and share encrypted secrets with a teammate or a server.

## How encryption works

Encryption is off until you turn it on with `phlo secrets encrypt` (or `phlo services init --encrypt-secrets` for a new project). Then:

- `.phlo/secrets.sops.env` holds the values, each encrypted with a key that is itself encrypted to one or more age public keys (recipients). Commit it with the project.
- The age private key stays in your user configuration, where the `sops` command looks too: `~/.config/sops/age/keys.txt` on Linux, `~/Library/Application Support/sops/age/keys.txt` on macOS, `%AppData%\sops\age\keys.txt` on Windows, or `$XDG_CONFIG_HOME/sops/age/keys.txt`. `SOPS_AGE_KEY_FILE` or `SOPS_AGE_KEY` override it.
- When you turn encryption on and this machine has no age key, phlo creates one and tells you where. **Back it up**: without it, nobody can start the lakehouse or restore its backups.
- Phlo decrypts the values in memory when it needs them. No plaintext copy is written to disk: Compose receives them through its environment, and services that run project code receive them as a file Compose copies into the container.
- The file is tamper-evident. A value changed without the key is rejected.

You do not need the `sops` or `age` commands. If you have `sops`, `sops decrypt .phlo/secrets.sops.env` and `sops edit .phlo/secrets.sops.env` work on the same file.

## Check where your secrets are

```bash
phlo secrets status
```

The output names the file, the recipients and which of them is this machine. `phlo doctor` also reports whether this machine can read the secrets.

## Read and change secrets

```bash
phlo secrets list                       # names only
phlo secrets get GRAFANA_ADMIN_PASSWORD # one value, for example to sign in
phlo secrets set GITHUB_TOKEN           # prompts without echoing
printf '%s' "$TOKEN" | phlo secrets set GITHUB_TOKEN --stdin
phlo secrets unset GITHUB_TOKEN
```

Then run `phlo services start`: Compose recreates the containers that read the secrets, so they get the new values.

Commit `.phlo/secrets.sops.env` after a change. Only the changed values differ in the diff.

To run another tool with the secrets in its environment, the way `sops exec-env` does:

```bash
phlo secrets exec -- docker compose -f .phlo/docker-compose.yml config
```

`phlo secrets export` prints every value as `NAME=value` lines for scripts. It is plaintext: pipe it where it is needed rather than into a file.

## Give a teammate or a server access

Ask them for their age public key (`age1...`). They can create one with `age-keygen`, or by running `phlo services init` in any project on their machine and then `phlo secrets status`, which lists this machine's key. Then:

```bash
phlo secrets recipients add age1...
git commit .phlo/secrets.sops.env -m "chore: share lakehouse secrets with a teammate"
```

They can now start the lakehouse from a clone of the project.

To take access away:

```bash
phlo secrets recipients remove age1...
```

The file is re-encrypted under a new key, so the removed key cannot open new versions. It may still hold an older copy, so rotate the credentials it could read with `phlo secrets rotate` (below).

## Rotate credentials

`phlo secrets rotate` replaces the generated credentials with new ones, in the project's secrets and in the services:

```bash
phlo secrets rotate --dry-run            # what would change, and what it does to users
phlo secrets rotate                      # every generated credential
phlo secrets rotate POSTGRES_PASSWORD    # or only some
```

Each service says how it takes a new value. Some keep the credential in their own data, so phlo changes it there first: the PostgreSQL role, the Superset and Grafana admin users, Superset's stored connection secrets, OpenMetadata's MySQL accounts and admin user, the Polaris root, writer and reader principals (saved for the catalog clients in `.phlo/polaris-principals.json`), and the Query page's preview Trino passwords (derived from `PHLO_V1_PREVIEW_PASSWORD_KEY`). Then the running services are recreated with the new values, phlo waits until they are healthy and checks the new credentials work and the old ones do not. Expect a short outage while the services restart. Encrypted secrets are re-encrypted under a new data key.

If any step fails, phlo changes every credential back, puts the old values back in the secrets and restarts the services again. If even that cannot finish, it keeps both values and tells you; fix the cause and run `phlo secrets rotate --rollback`.

Some credentials are not rotated, and the dry run says why:

- A key that data depends on, such as `PHLO_PII_HASH_KEY` (hashed rows would no longer join) and `PHLO_SIGNATURE_HMAC_KEY` (recorded signatures would no longer verify). Change them deliberately with `phlo secrets set`.
- A credential issued elsewhere: your identity provider's client secret, a keystore password you supplied, or the password of a preview Trino you provisioned yourself. Change it there, then set it with `phlo secrets set`.
- A credential kept by a service that is not running: start it first.
- A value set in your shell, which overrides the project's secrets.

Rotating `SUPERSET_SECRET_KEY` or `OAUTH2_PROXY_COOKIE_SECRET` signs people out. Admin passwords change too: read them with `phlo secrets get`.

## Turn encryption on

To encrypt a project's plaintext `.phlo/secrets/.env`:

```bash
phlo secrets encrypt
phlo services start
```

The plaintext file is deleted once the encrypted one is written. If the project's Compose file was generated by an earlier phlo, the command asks you to run `phlo upgrade apply` (or `phlo services init --force`) first.

`phlo secrets decrypt` turns encryption off again and writes `.phlo/secrets/.env` with mode `0600`.

## Backups and upgrades

A backup holds the encrypted file, not plaintext, together with the data the credentials protect. `phlo restore` checks that an age key on this machine opens the backup's secrets before it changes anything. Restoring on a new machine therefore needs the project's age key there first.

`phlo upgrade apply` keeps the encrypted file as it is.

## When this machine has no key

Commands that need a credential stop with a message that names the file's recipients and where phlo looked for a key. Copy the project's key (the `AGE-SECRET-KEY-1...` line) into the key file, or point `SOPS_AGE_KEY_FILE` at a file that holds it.

## Related

- [Secure the stack](secure-the-stack.md) for how credentials reach each service.
- [Back up and restore](back-up-and-restore.md).
- [ADR 0071](../architecture/decisions/0071-secrets-encrypted-at-rest-with-sops-and-age.md) for the design.
