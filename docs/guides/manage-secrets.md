# Manage secrets

Phlo generates a password for every service it runs and keeps them all in one file, `.phlo/secrets/.env`. Only you can read that file, and git ignores it. On your own machine that is all you need.

To share a project with other people, choose one of these:

- [Encrypt the file](#turn-encryption-on), so that you can commit it to git.
- [Keep the secrets in OpenBao or HashiCorp Vault](#keep-secrets-in-openbao-or-vault), if you already run one.

## Check where your secrets are

```bash
uv run phlo secrets status
```

The output names the file, the recipients and which of them is this machine. `phlo doctor` also reports whether this machine can read the secrets.

## Read and change secrets

```bash
uv run phlo secrets list                       # names only
uv run phlo secrets list --details             # what each is for, its age, and what reads it
uv run phlo secrets get GRAFANA_ADMIN_PASSWORD # one value, for example to sign in
uv run phlo secrets set GITHUB_TOKEN           # prompts without echoing
printf '%s' "$TOKEN" | uv run phlo secrets set GITHUB_TOKEN --stdin
uv run phlo secrets unset GITHUB_TOKEN
```

Phlo keeps a value exactly as you give it, with its spaces, quotes and `$` signs. A value has one line: store a certificate or a key file as one line of base64.

Then run `uv run phlo services start`, which restarts the services that use what you changed. Or add `--apply` to `set` or `unset`: Phlo then restarts only what reads the secret, and puts the old value back if one of them does not start. If the file is encrypted, commit it.

Observatory does the same under **Lakehouse**, **Passwords and keys**. An admin can add a key there, swap a password for a new one, and turn encryption on. The page shows names and ages, never a value.

To run another program with the secrets as environment variables:

```bash
uv run phlo secrets exec -- docker compose -f .phlo/docker-compose.yml config
```

`phlo secrets export` prints every name and value, for use in scripts. Do not save the output to a file.

## Rotate credentials

To rotate a password is to replace it with a new one. Do this when someone leaves, or when a password may have leaked. Phlo changes it in the file and in the services:

```bash
uv run phlo secrets rotate --dry-run            # what would change, and what it does to users
uv run phlo secrets rotate                      # every generated credential
uv run phlo secrets rotate POSTGRES_PASSWORD    # or only some
```

The services that read them restart, and so do those that run your own code. Expect them to be away for a short time. Phlo then checks that the new passwords work and the old ones do not.

If a step fails, Phlo puts the old passwords back. If it cannot, it says so. Fix the cause and run `uv run phlo secrets rotate --rollback`.

Some credentials are not rotated, and the dry run says why:

- `PHLO_PII_HASH_KEY` and `PHLO_SIGNATURE_HMAC_KEY`. Data you already stored depends on them. With a new hash key, new rows no longer match old ones. Change them only on purpose, with `phlo secrets set`.
- A password that someone else gave you, such as an API key. Get a new one there, then store it with `phlo secrets set`.
- A password of a service that is not running. Start it first.
- A value you set in your terminal, which Phlo uses instead of the stored one.

Rotating `SUPERSET_SECRET_KEY` or `OAUTH2_PROXY_COOKIE_SECRET` signs people out. Admin passwords change too: read them with `phlo secrets get`.

## Turn encryption on

To encrypt a project's plaintext `.phlo/secrets/.env`:

```bash
uv run phlo secrets encrypt
uv run phlo services start
```

The first command writes `.phlo/secrets.sops.env`, which you can commit, and deletes the readable file. `--recipient` adds someone else's key at the same time. If your machine has no key yet, Phlo makes one and tells you where it is.

**Back up that key**, outside the project. Without it, nobody can start the services or restore a backup.

To turn encryption off again, run `uv run phlo secrets decrypt`.

### How encryption works

Phlo uses [SOPS](https://getsops.io) and [age](https://age-encryption.org). You do not need to install either.

- `.phlo/secrets.sops.env` holds the values in encrypted form. The names stay readable.
- Each person or server has a key of its own, in two parts. The public part starts with `age1` and is safe to share. The private part stays on that machine: in `~/.config/sops/age/keys.txt` on Linux, `~/Library/Application Support/sops/age/keys.txt` on macOS, or `%AppData%\sops\age\keys.txt` on Windows.
- Phlo decrypts the values only when it needs them, and does not write them to disk.

If you have the `sops` program, `sops edit .phlo/secrets.sops.env` works too.

## Give a teammate or a server access

This needs [encryption](#turn-encryption-on). On their machine, in a clone of the project, this shows its public key, and makes one if it has none:

```bash
uv run phlo secrets key
```

The key starts with `age1` and is safe to send. Add it on a machine that can already read the secrets:

```bash
uv run phlo secrets recipients add age1...
git commit .phlo/secrets.sops.env -m "chore: share lakehouse secrets with a teammate"
```

Adding someone never takes access away from anyone else. They can now start the lakehouse from a clone of the project.

To take access away:

```bash
uv run phlo secrets recipients remove age1...
```

They cannot open new versions of the file, but they may still have an old copy. So [change the passwords](#rotate-credentials) as well.

## Keep secrets in OpenBao or Vault

[OpenBao](https://openbao.org) and HashiCorp Vault are servers that store secrets. If you use one, Phlo can keep a project's secrets there and none in the project.

You need a KV version 2 secrets engine, which OpenBao has at `secret/` by default, and permission to read, create and update one entry in it. Sign in, then move the secrets:

```bash
export BAO_ADDR=https://bao.example.com:8200
bao login                     # or: export BAO_TOKEN=...
uv run phlo secrets use openbao --set address=$BAO_ADDR
uv run phlo services start
```

phlo copies the secrets to `secret/phlo/<project name>`, reads them back, records the choice in `phlo.yaml` and deletes `.phlo/secrets/.env` (or `.phlo/secrets.sops.env`):

```yaml
secrets:
  provider: openbao
  address: https://bao.example.com:8200
```

You can also add that block before `phlo services init`, and the generated credentials go straight to OpenBao. Commit `phlo.yaml`: a teammate with access to the same entry runs `bao login` and the project works on their machine with no secrets file.

| Setting | Default | Meaning |
| --- | --- | --- |
| `address` | `BAO_ADDR` or `VAULT_ADDR` | Server URL; required |
| `mount` | `secret` | KV v2 mount |
| `path` | `phlo/<project name>` | Entry under the mount |
| `namespace` | none | OpenBao or Vault namespace |
| `auth` | `token` | `token` or `approle` |
| `token_file` | `~/.vault-token` | Token file used when `BAO_TOKEN` and `VAULT_TOKEN` are unset (`bao login` writes it) |
| `role_id`, `approle_mount`, `secret_id_file` | `BAO_ROLE_ID`, `approle`, `BAO_SECRET_ID` | AppRole sign-in, for servers and CI |
| `ca_cert` | `BAO_CACERT` or `VAULT_CACERT` | CA bundle for the server's certificate |

Never put a token in `phlo.yaml`. Phlo refuses it.

This policy gives one project the access it needs:

```hcl
path "secret/data/phlo/my-lakehouse" { capabilities = ["create", "read", "update"] }
```

Good to know:

- Each change is a new version in OpenBao, so you can go back. Two people changing secrets at once cannot overwrite each other.
- Two projects cannot use the same entry by mistake. Phlo refuses an entry that holds other secrets.
- To move the secrets back into the project, run `uv run phlo secrets use file`. OpenBao keeps its copy.
- You do not need `phlo secrets encrypt` with OpenBao.

## Backups and upgrades

A [backup](back-up-and-restore.md) includes the secrets, because the data cannot be opened without them. If they are encrypted, they are encrypted in the backup too. To restore it on another machine, copy the project's key there first.

With OpenBao or Vault, a backup only notes which version of the secrets it belongs to. Set `max_versions` in OpenBao high enough to keep the versions your oldest backup needs.

## When this machine has no key

A command that needs a secret then stops and says where it looked for the key. Copy the line that starts with `AGE-SECRET-KEY-1` from someone who has it into that file, or set `SOPS_AGE_KEY_FILE` to a file that holds it. Better, let them [give your machine access](#give-a-teammate-or-a-server-access) with a key of its own.

## Related

- [Secure the stack](secure-the-stack.md) for how credentials reach each service.
- [Back up and restore](back-up-and-restore.md).
- [ADR 0071](../architecture/decisions/0071-secrets-encrypted-at-rest-with-sops-and-age.md) for the design.
- [ADR 0109](../architecture/decisions/0109-secrets-in-an-external-secret-manager.md) for secret managers.
