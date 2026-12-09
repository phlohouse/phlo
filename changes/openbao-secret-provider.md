### Added
- phlo: keep a project's secrets in an external secret manager, opt-in with `secrets: {provider: ...}` in phlo.yaml; `phlo secrets use <provider>` moves them there and `phlo secrets use file` moves them back. Backups record the manager's version and restore puts it back.
- phlo-openbao: new secret backend for OpenBao and HashiCorp Vault (KV v2) with token or AppRole sign-in; included in `phlo[defaults]` and `phlo[ducklake]`.
