### Added
- phlo: opt-in sign-in for the stack's query engines (`query_auth: {enabled: true}`, recorded by `phlo services init --query-auth` together with `tls`). Services declare a `query_identity` (user, read or write access, generated password secret) and an engine declares `query_auth`; core hands the engine one identities file
- phlo-trino: with `query_auth` on, Trino accepts only passwords over HTTPS, from the identities `admin`, `phlo-dagster`, `phlo-api` (write) and `superset` (read), with access rules by group and no impersonation. `phlo trino`, the Trino resource, candidates, dbt profiles, the API's Query page and Superset sign in with their own identity, and `phlo secrets rotate` changes each password

### Fixed
- phlo-trino: guardrails and query audit settings under internal TLS rendered over the plain HTTP coordinator properties
