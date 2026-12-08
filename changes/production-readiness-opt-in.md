### Changed
- phlo: production readiness (`phlo services preflight --production`, and the production `phlo services start`) checks only the hardening a project turned on: sign-in, TLS, signed audit, managed backend grants and separate workload identities. Anything left off is reported as `not_enabled`, with a warning where it matters, and passes; anything turned on is checked and fails closed. A fresh `phlo services init --production` stack now passes
- phlo: the backend readiness check covers the selected services whose providers register a readiness adapter, instead of a fixed list of backends

### Added
- phlo: `phlo services preflight --production --live` runs the runtime attestation against the running stack: it fetches the identity provider's signing keys and compares phlo-managed grants on each selected backend with the RBAC policy
- phlo: `phlo support status` names the release gates that have not passed yet and points to `phlo services preflight --production` for the deployment

### Fixed
- phlo: `phlo services preflight` and the production start load provider plugins first, so the backend readiness check no longer reports every adapter missing
- phlo-trino: backend readiness compares managed Trino grants like the other backends, and no longer needs `TRINO_ROLE`
- phlo: the static readiness stage no longer contacts the identity provider while loading plugins, so an unreachable JWKS is reported by the live stage instead of crashing the preflight
- phlo: backend readiness adapters (Postgres, MinIO, Nessie, Trino, Polaris) report a backend phlo has never synced grants to as `not_applicable` instead of drift, and no longer require container-only credential variables on the operator host
- phlo-nessie: the live Nessie check honours `NESSIE_HOST` instead of always calling localhost
