### Added

- phlo: `phlo services init --secure` turns on the hardened set in one go: internal TLS, query sign-in, and the `phlo.yaml` settings each installed service declares in a new `hardening:` block (MinIO encryption at rest, the Trino query audit log). Settings the project already has are kept. Off by default (#1536).

### Changed

- phlo: `phlo doctor --security` reports security options left off (Trino and Nessie sign-in, plain-HTTP Trino, internal TLS, Postgres TLS, MinIO encryption and audit logging, the Trino query audit log, web UI sign-in, HTTP authorization, plaintext secrets) as warnings when the project is regulated or `PHLO_ENVIRONMENT` is not a development one, not only when ports are exposed. A developer's loopback stack still reports them as info. Providers use the new `AdvisorContext.severity_for_gap()`.
