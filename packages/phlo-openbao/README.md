# phlo-openbao

Keeps a Phlo project's secrets in [OpenBao](https://openbao.org) or HashiCorp Vault instead of a file in the project.

Out of the box, `phlo services init` generates every credential the stack needs and writes them to `.phlo/secrets/.env`. That is all a local or internal lakehouse needs. Use this package when your organisation already runs OpenBao or Vault and you want the secrets there: nothing secret is stored in the project, a teammate signs in with `bao login` instead of copying a file, and every change is versioned on the server.

It is opt-in. A plain `phlo init` project does not use it, even though `phlo[defaults]` installs it.

## Install

`phlo[defaults]` already includes it. On its own:

```bash
uv add phlo-openbao
```

OpenBao speaks the Vault HTTP API, so the same package works with HashiCorp Vault.

## Quick start

You need a KV version 2 secrets engine (the OpenBao dev server mounts one at `secret/`) and a token that can read, create and update the project's entry.

```bash
export BAO_ADDR=https://bao.example.com:8200
bao login                                    # or: export BAO_TOKEN=...
phlo secrets use openbao --set address=$BAO_ADDR
phlo services start
```

`phlo secrets use openbao` copies the project's secrets to `secret/phlo/<project name>`, reads them back to check, records the choice in `phlo.yaml` and deletes the local secrets file:

```yaml
secrets:
  provider: openbao
  address: https://bao.example.com:8200
```

Commit `phlo.yaml`. Anyone with access to the same entry can then run the project after `bao login`, with no secrets file.

You can also add the block to `phlo.yaml` before `phlo services init`. The generated credentials then go straight to OpenBao and never touch the disk.

To move back to a file, run `phlo secrets use file`. OpenBao keeps its copy.

## Try it locally

```bash
docker run --rm -d --name bao -p 8200:8200 \
  -e BAO_DEV_ROOT_TOKEN_ID=dev-root quay.io/openbao/openbao server -dev -dev-listen-address=0.0.0.0:8200
export BAO_ADDR=http://127.0.0.1:8200 BAO_TOKEN=dev-root
phlo secrets use openbao --set address=$BAO_ADDR
phlo secrets list
```

The dev server keeps everything in memory, so use it only to try the flow.

## Settings

All settings live in the `secrets:` block of `phlo.yaml`, next to `provider: openbao`.

| Setting | Default | Meaning |
| --- | --- | --- |
| `address` | `BAO_ADDR` or `VAULT_ADDR` | Server URL. Required. |
| `mount` | `secret` | The KV version 2 mount. |
| `path` | `phlo/<project name>` | The entry under the mount. |
| `namespace` | none | OpenBao or Vault namespace, when the server uses them. |
| `auth` | `token` | `token` or `approle`. |
| `token_file` | `~/.vault-token` | Token file read when `BAO_TOKEN` and `VAULT_TOKEN` are unset. `bao login` and `vault login` write it. |
| `role_id` | `BAO_ROLE_ID` or `VAULT_ROLE_ID` | AppRole role id, for `auth: approle`. |
| `approle_mount` | `approle` | AppRole auth mount. |
| `secret_id_file` | none | File holding the AppRole secret id, read when `BAO_SECRET_ID` and `VAULT_SECRET_ID` are unset. |
| `ca_cert` | `BAO_CACERT` or `VAULT_CACERT` | CA bundle that signs the server's certificate. A relative path is relative to the project. Without it the system trust store is used. |

Credentials never go in `phlo.yaml`, because it is committed. phlo refuses `token`, `secret_id` or `password` there. Unknown settings are refused too, so a typo does not silently fall back to a default.

### Signing in

- **People:** `auth: token` (the default). phlo uses `BAO_TOKEN`, then `VAULT_TOKEN`, then the token file that `bao login` writes.
- **Servers and CI:** `auth: approle`. Give the role id in `phlo.yaml` or `BAO_ROLE_ID`, and the secret id in `BAO_SECRET_ID` or a file named by `secret_id_file`.

There is no default credential. Without one, any command that needs a secret stops and says where phlo looked.

### Policy

A token for one project needs only this:

```hcl
path "secret/data/phlo/my-lakehouse" { capabilities = ["create", "read", "update"] }
```

phlo also asks `sys/internal/ui/mounts/<mount>` to check the mount is KV version 2. If the token cannot read that, phlo skips the check.

## How it behaves

- The project's secrets are one KV entry. Every change (`phlo secrets set`, `phlo secrets rotate`, a new service's credentials) writes one new version. Writing the same values again adds no version.
- Writes use check-and-set. If someone else wrote a new version since phlo read the entry, phlo overwrites nothing and asks you to run the command again.
- `phlo secrets use openbao` refuses an entry that already holds different secrets, so two projects cannot share one by mistake.
- phlo refuses a KV version 1 mount, where its version 2 requests would write somewhere else.
- Containers get their secrets from phlo as usual. The server address and your token never reach a container.
- `phlo secrets encrypt` (SOPS and age) does not apply while OpenBao holds the secrets.

## Backups, restore and upgrades

A backup records the KV version that was current, never the values. `phlo restore` and `phlo upgrade rollback` write that version back as the newest one, so the restored data and its credentials match. They check first that the server still has the version, so keep the mount's `max_versions` high enough to cover your backup retention. Each rotation adds a few versions.

## Troubleshooting

| Message | Fix |
| --- | --- |
| `OpenBao has no address` | Set `secrets.address` or `BAO_ADDR`. |
| `no OpenBao token on this machine` | Run `bao login` or set `BAO_TOKEN`. |
| `OpenBao refused the request (permission denied)` | The token needs `create`, `read` and `update` on `<mount>/data/<path>`. Sign in again if it has expired. |
| `... is a KV version 1 mount` | Enable a version 2 engine: `bao secrets enable -path=secret kv-v2`. |
| `... changed while phlo was writing it` | Someone wrote a new version at the same time. Run the command again. |
| `... no longer has version N` | The backup's version was deleted or is beyond `max_versions`. |

## Support

`phlo-openbao` is a supported package in the v1 core profile. See [package support](../../docs/reference/package-support.md).

More: the [Manage secrets guide](../../docs/guides/manage-secrets.md#keep-secrets-in-openbao-or-vault) and [ADR 0109](../../docs/architecture/decisions/0109-secrets-in-an-external-secret-manager.md).
