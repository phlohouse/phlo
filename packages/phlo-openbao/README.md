# phlo-openbao

Keeps a Phlo project's generated credentials in [OpenBao](https://openbao.org) or HashiCorp Vault (KV version 2) instead of the project directory.

```bash
bao login
phlo secrets use openbao --set address=https://bao.example.com:8200
```

That writes the secrets to `secret/phlo/<project name>`, records this in `phlo.yaml` and deletes the local secrets file:

```yaml
secrets:
  provider: openbao
  address: https://bao.example.com:8200
```

Settings: `address`, `mount` (default `secret`), `path` (default `phlo/<project name>`), `namespace`, `auth` (`token` or `approle`), `token_file`, `role_id`, `approle_mount`, `secret_id_file`, `ca_cert`. Tokens come from `BAO_TOKEN`, `VAULT_TOKEN` or `~/.vault-token`; never from `phlo.yaml`.

See the [Manage secrets guide](https://github.com/phlohouse/phlo/blob/main/docs/guides/manage-secrets.md#keep-secrets-in-openbao-or-vault).
