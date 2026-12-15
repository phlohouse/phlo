### Fixed

- pgweb, PostgREST, Hasura, Grafana, the postgres exporter and phlo-observer now reach PostgreSQL with `sslmode=verify-full` against the stack's CA when internal TLS is on; before, they connected in plain text (pgweb with `sslmode=disable`). A service's `tls` block can now override its file-delivered credentials (`secret_env`), such as a connection URL.
- `phlo doctor --security` no longer reports Postgres TLS as fine while services still reach it without verifying the CA: `postgres.tls` names them.
- PostgREST and Hasura serve published marts to anonymous callers; they now declare `sign_in`, so `phlo services init --auth` puts them behind the sign-in gateway like the other web UIs.
- `auth.web_ui_without_sign_in` is now judged from each service's own `sign_in` ports rather than a fixed list of service names, and reports a service whose port the gateway does not front even when oauth2-proxy is in the stack. Superset, which has its own login, is no longer reported.
