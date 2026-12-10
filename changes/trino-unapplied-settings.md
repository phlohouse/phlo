### Removed
- phlo-trino: the `TRINO_AUTH_TYPE`, `TRINO_LDAP_*`, `TRINO_OAUTH2_*`, `TRINO_HTTPS_ENABLED`, `TRINO_HTTPS_KEYSTORE_PATH` and `TRINO_ACCESS_CONTROL_*` settings, which phlo never applied to Trino. Setting one now stops `phlo services init` and `phlo services start` with the supported route (`phlo services init --tls` for HTTPS, `access_policies` for access control); the security advisor no longer reports them as hardening (#1465)

### Added
- phlo: a service manifest can list `unsupported_env` settings with what to use instead; setting one is an error rather than silently ignored
