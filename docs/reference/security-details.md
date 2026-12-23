# How the security options work

This page describes what each security option changes in the services, for operators who need the details. To turn the options on, follow [Secure the stack](../guides/secure-the-stack.md).

## How credentials reach the containers

When phlo runs Compose, it reads the project's secrets (decrypting them in
memory when they are encrypted) and gives them to Compose through its
environment; it writes no extra plaintext copy.
The generated Compose file never puts those values in a
service's `environment`, so `docker inspect` and `docker compose config
--no-interpolate` do not show them:

- Postgres and MinIO read their passwords from Compose secrets through their
  images' own `*_FILE` variables. PostgREST reads its database URI from a file
  and oauth2-proxy reads its client and cookie secrets from files.
- Trino reads the object-store keys from an AWS credentials file.
- Every other service that needs a credential declares it under `secret_env`.
  Compose copies those variables into a file only the service's user can read,
  and a small wrapper exports them just before the image's own entrypoint runs.
  The values then exist only in that process's environment.
- Dagster and the Phlo API run project code, so they also receive every
  project secret as a file Compose copies in, read by the same wrapper. A source
  credential such as `GITHUB_TOKEN` reaches workflows without extra steps.
- As with a Compose `env_file`, neither file replaces a variable the container
  already sets, so a value from one of your override layers still wins.

Commands that Phlo runs inside a container, such as `phlo services exec`, the
dbt commands and `phlo services preflight`, load the same credentials first.
A plain `docker exec` does not, so prefer `phlo services exec`.

`phlo upgrade apply` moves an existing project to this layout: it regenerates
the Compose file and recreates the containers, and keeps the credentials where
they are, encrypted or not. When a newer release adds a credential, `phlo
services start` generates it into the project's secrets. When you change a credential, run `phlo
services start` again so Compose recreates the affected containers with the
new value.

The notebook kernel host runs on a read-only root filesystem, where Compose
cannot copy a file. The one-shot `phlo-notebook-kernels-token-setup` service
receives `PHLO_NOTEBOOK_GATEWAY_TOKEN` as a Compose secret and writes it,
root-only, to a volume the kernel host mounts read-only. The host's entrypoint
then moves the token into a private file before any kernel starts.

OpenMetadata ships one admin password (`admin`) and one token-signing key pair
in every copy of its image. Phlo replaces both: `openmetadata-setup` generates
this installation's key pair before the server first starts, and
`openmetadata-admin-setup` changes the admin password to the generated
`OPENMETADATA_PASSWORD` once the server is healthy. Until that step finishes,
the server accepts the built-in password, so its port is published on the
loopback interface only.

## Encrypted traffic

`tls: {enabled: true}` in `phlo.yaml` does the following:

- Generates a local CA and one certificate per service in `.phlo/certs/` (git-ignored;
  private keys are mode `0600`). Each certificate names the Compose service,
  `localhost` and `127.0.0.1`.
- Mounts the certificates into containers from a named volume that a one-shot
  `phlo-tls-setup` service fills from `.phlo/certs`, giving each key to the user its
  service runs as. A service mounts only its own directory; the CA key never leaves
  `.phlo/certs`, and nothing is baked into an image.
- Serves **PostgreSQL** (`ssl=on`), **MinIO** (API and console), **Nessie** (API port;
  its metrics port stays HTTP) and **Trino** (HTTPS on its usual port, plain HTTP off) over TLS.
- Makes the stack's own clients use it: Dagster (and its code server and daemon),
  Trino's catalogs to MinIO and Nessie, Nessie to PostgreSQL (`sslmode=verify-full`)
  and MinIO, and the `phlo-api` container reaching Trino, Nessie and PostgreSQL.
  Python clients in `phlo-trino`, `phlo-nessie`, `phlo-minio`, `phlo-iceberg`,
  `phlo-postgres` and `phlo-dbt` switch to `https` and verify against the CA when
  `PHLO_TLS_ENABLED` is set; libpq clients get `PGSSLMODE=verify-full`.

It does not cover these. Leave them as they are, or set them up yourself:

- PostgreSQL still **accepts** plain connections, so a client you add that does not
  speak TLS keeps working. Every client the stack ships (pgweb, PostgREST, Hasura,
  Grafana, the postgres exporter, phlo-observer, Polaris and phlo-catalog) connects with `verify-full`;
  `phlo doctor --security` names any service in the stack that reaches PostgreSQL
  without verifying the CA (`postgres.tls`).
- `phlo-api`'s own listener (port 4000) and Observatory stay plain HTTP.
- Optional services that call Trino, MinIO or Nessie over `http://` (Superset, Grafana,
  Prometheus scraping MinIO, Traefik routes to the TLS services, `trino-preview`,
  OpenMetadata, Polaris, Hasura) are not switched. Remove them from a TLS stack or
  point them at the HTTPS endpoint with the CA yourself.
- Connect to Trino by host name (`localhost` or `trino`), not by IP address: a request
  without a server name gets Trino's own self-signed internal certificate.

### When certificates expire

Leaf certificates are valid for 825 days and the CA for 10 years.
`phlo services init --tls --force` reissues every leaf certificate and keeps the CA, so
a CA you imported stays trusted; recreate the stack's containers afterwards
(`phlo services restart`). The CA is only regenerated when `.phlo/certs/ca.crt` or
`ca.key` is missing, which also reissues every leaf. `phlo doctor --security` reports
internal TLS off as `info` and any certificate expiring within 30 days as `warn`
(`tls.internal`).

## The sign-in gateway

A service declares the container ports of its web UI under `sign_in`
in its service definition. When the stack includes the `gateway` service,
`phlo services init` removes those ports from the service and publishes them
through the gateway instead, on the same host ports and on loopback only. Each
request passes oauth2-proxy first: a browser without a session is sent to the
identity provider's sign-in page, a script may send the provider's access token
as `Authorization: Bearer <token>`, and anything else gets `401`. The optional
Traefik ingress applies the same sign-in middlewares to every route it builds,
and it does not start without oauth2-proxy.

Behind the gateway by default: Observatory (`3001`), the API (`4000`), Dagster
(`10006`) and the MinIO console (`10002`), plus pgweb, Grafana, Prometheus,
Loki, Alloy, PostgREST and Hasura when you add them. PostgREST and Hasura serve
published marts to anonymous callers, so without the gateway anyone who can reach
their ports reads those marts. `phlo doctor --security` lists every service whose
`sign_in` ports are still published without the gateway
(`auth.web_ui_without_sign_in`). Services with their own login (Superset,
OpenMetadata, ClickStack) and the data ports that programs
use (PostgreSQL, the S3 API, Trino, Nessie) are not behind the gateway; they
keep their own generated credentials and stay on loopback. Trino has none
unless you turn on [query sign-in](../guides/secure-the-stack.md#sign-in-for-the-query-engine).

## Query sign-in through your identity provider

Trino uses the provider and client oauth2-proxy uses
(`OAUTH2_PROXY_OIDC_ISSUER_URL`, `OAUTH2_PROXY_CLIENT_ID` and its secret) and
adds its callback, `https://localhost:<TRINO_PORT>/oauth2/callback`, to the
bundled Dex. With your own provider, register that callback for the client.
`principal` names the token claim that becomes the Trino user (`email` by
default). Without OIDC discovery, Trino uses `OAUTH2_PROXY_LOGIN_URL`,
`OAUTH2_PROXY_REDEEM_URL` and `OAUTH2_PROXY_OIDC_JWKS_URL`, which `--auth` sets
for Dex; set `discovery: true` when Trino can reach your provider's issuer URL.

Access is granted per person: only the people listed get read or write access,
and anyone else who signs in may do nothing. Trino does not read group claims
from the provider's tokens, so list each person. `access_policies` rules still
apply on top.

## Sign-in for the API

Set provider-specific values with `phlo secrets set NAME` (or in `.phlo/overrides/.env` for values that are not secret) and keep the mode declaration in project configuration:

```bash
PHLO_AUTHENTICATION_PROVIDER=jwt
PHLO_AUTH_JWT_ISSUER=https://identity.example.com/realms/phlo
PHLO_AUTH_JWT_AUDIENCE=phlo-observatory
PHLO_AUTH_JWT_JWKS_URL=https://identity.example.com/realms/phlo/protocol/openid-connect/certs
PHLO_AUTHORIZATION_MODE=required
```

Set `authentication.provider: jwt` in `phlo.yaml` too, or omit the YAML provider
when the deployment supplies it through the environment. Nonempty provider
selections must agree; conflicts fail startup. For a private issuer CA, mount its
certificate and set `PHLO_AUTH_JWT_CA_FILE` to the container path. Configure the
same issuer, client, and trusted CA on oauth2-proxy.

Set `PHLO_AUTH_JWT_AUDIENCE` to one of the `aud` values that the issuer puts in
the forwarded access token. This is often the client ID, but not always. A
Cloudflare Access OIDC SaaS application has been observed to set `aud` to the
OAuth callback URL, such as `https://observatory.example.com/oauth2/callback`.
Decode a forwarded token to confirm the value for your issuer. If the audience
does not match, sign-in through oauth2-proxy succeeds but phlo-api returns
`401 Unauthorized`, for example on `GET /api/v1/me`. phlo-api logs a warning,
`authentication_failure` with `reason_code=invalid_token`, that does not name
the audience. The mismatch detail appears only in `oidc_token_rejected` at debug
level.

The API verifies authentication before authorising the route and environment.
Use the `jwt` provider for forwarded OIDC bearer tokens. The `static` provider
and the signed-header `proxy` provider have different credential contracts;
neither is a substitute for JWT verification in this flow.

## Observatory behind your own proxy

Protect Observatory with your authenticated ingress. Its server-side API client forwards
the incoming `Authorization: Bearer <credential>` header to phlo-api. If that header
is absent or is not a bearer header, the client forwards `X-Auth-Request-Access-Token`
as a bearer token instead. phlo-api independently verifies that credential and
authorises each operation against the canonical policy and selected environment.

Configure `PHLO_API_URL` on the Observatory server. Keep the API behind the same
trusted network boundary and configure its authentication provider to verify the
forwarded tokens, including issuer and audience where applicable. Strip
caller-supplied proxy headers at ingress before setting trusted headers.

The generated `proxy` profile routes `observatory.<TRAEFIK_DOMAIN>` through the
same oauth2-proxy forward-auth middleware as the API. Its `/oauth2/` paths go to
oauth2-proxy, not the UI. For browser sign-in on this host, configure the issuer's
registered redirect URI and `OAUTH2_PROXY_REDIRECT_URL` to
`https://observatory.<TRAEFIK_DOMAIN>/oauth2/callback`. The existing API-host
callback remains the default for API-only deployments. Cross-host cookie sharing
is not automatic. Configure it explicitly only for trusted sibling hosts.

When the ingress serves one fixed hostname instead of a wildcard domain, set
`OBSERVATORY_HOST` to that hostname. The Observatory and `/oauth2/` routes then
match it, and the default redirect allow-list includes it. The default
`OAUTH2_PROXY_REDIRECT_URL` uses the API host over HTTP; when browsers sign in on
the Observatory host, set it to `https://<OBSERVATORY_HOST>/oauth2/callback` and
register the same URL with the identity provider. Set `PHLO_API_HOST`
the same way for a dedicated API hostname. Do not give both the same value:
the two routers would then match the same requests. Observatory reaches the API
over the internal network, so a browser-only deployment can leave the API on its
default name.

When a TLS-terminating proxy forwards plain HTTP to Traefik, set
`TRAEFIK_TRUSTED_IPS` to that proxy's source address as Traefik sees it, for
example `TRAEFIK_TRUSTED_IPS=172.20.0.1/32`. Traefik then keeps the proxy's
`X-Forwarded-Proto: https` for oauth2-proxy and the API. By default Traefik
trusts no forwarded headers and replaces them. Traefik builds the sign-in
return URL from its own plain HTTP connection, so also set
`OAUTH2_PROXY_SIGN_IN_QUERY=/oauth2/sign_in`. oauth2-proxy then returns the
browser to `/` on the original `https` origin instead of an `http` URL.

## Default passwords in production

`phlo services init --production` refuses bundled default passwords
(`POSTGRES_PASSWORD=phlo`, `MINIO_ROOT_PASSWORD=minio123`) and the same password
reused across services; unset passwords are generated independently. User names
such as `phlo` and `minio` are identifiers and are not checked. If you
accept the risk, `--allow-default-credentials` renders the profile anyway and
prints a warning and records `PHLO_ALLOW_DEFAULT_CREDENTIALS=true`, which makes the
production readiness check report those passwords as a warning instead of a failure.

## What production readiness checks

The production readiness gate (`phlo services preflight --production`, also run by
`phlo services start` in production) checks only the hardening the project turned
on, and fails closed on anything that is on but broken. Hardening that is off is
reported as `off` (with a `WARNING:` where it matters) and does not fail the gate:

| Option | On when | Checked once on |
| --- | --- | --- |
| Sign-in | a selected service serves the Phlo API (it declares `PHLO_AUTHORIZATION_MODE`) and the project has not chosen `--no-auth`, `PHLO_AUTH_DEV_MODE` or `PHLO_AUTHORIZATION_MODE=optional`; production resolves an unset mode to `required` | a verified provider, either a complete OIDC provider (issuer, audience, JWKS URL) or service tokens for machine clients (`PHLO_AUTHENTICATION_PROVIDER=service_token` with `PHLO_AUTH_SERVICE_TOKENS` mapping each token to a subject), plus a registered authorization backend and a loadable RBAC policy; `--live` fetches an OIDC provider's keys |
| TLS | `tls: {enabled: true}` in phlo.yaml (`--tls`) or `PHLO_TLS_ENABLED` | the stack CA and every selected service's certificate are present, issued by that CA and unexpired |
| Signed audit | `PHLO_AUDIT_HMAC_KEY` is set or regulated mode is on | both `PHLO_AUDIT_HMAC_KEY` and `PHLO_SIGNATURE_HMAC_KEY` |
| Managed backend grants | `.phlo/authorization/roles.yaml` exists | every selected backend that registers a readiness adapter; `--live` compares its grants with the policy (a backend phlo never synced to is reported, not failed) |
| Workload identities | any of a workload's credential references is set | every reference of that workload is present, distinct and not a default |

A fresh `phlo services init --production` stack with nothing turned on passes.
Generated credentials, secret-file modes and internal-only backend ports are always
checked, because phlo produces them itself. A protected backend (Postgres, MinIO,
Nessie, Trino) that publishes a host port fails the gate, unless every port it
publishes is bound to loopback (`127.0.0.1` or `::1`): that passes with a warning,
because only processes on the host can reach it.

`phlo services preflight --production --live` is the runtime attestation: run it
against the running stack, from a host that can reach the identity provider and
the backends. If a readiness check fails, `phlo services start` in production refuses.
`phlo services start --allow-unready-production` (or `PHLO_ALLOW_UNREADY_PRODUCTION=true`)
starts anyway: every failed check is printed as a `WARNING:` naming what is missing and
logged as `production_start_unready_allowed`. Production also refuses Compose override layers (`.phlo/overrides/compose.yaml` and
the other layers), because the readiness checks inspect only the generated base.
`phlo services start --allow-compose-layers` (or `PHLO_ALLOW_PRODUCTION_COMPOSE_LAYERS=true`
in phlo.yaml `env:`, an env file or the process environment, which the other `phlo
services` commands also read) uses the layers anyway and prints a warning that the
checks do not see them. Run evidence in production needs `PHLO_RUN_EVIDENCE_DB_URL`; an explicit
`PHLO_RUN_EVIDENCE_SQLITE_PATH` is accepted with a warning that evidence is kept in
a local file.

Terminate HTTPS at the trusted ingress and install the issuer's CA where the
proxy and API require it. Do not disable TLS verification. The generated
production profile removes direct API and UI host-port mappings while retaining
their authenticated ingress routes. Review resolved Compose overrides too;
publishing a separate UI port would bypass the browser session gate.

Ordinary `phlo services start` honours the saved provider and enabled services.
Without a caller session it reports infrastructure startup and
`verification_required`, not authenticated dashboard readiness. Sign in through
the configured ingress and inspect `/api/v1/readiness?env=<configured-id>`.
All orchestration and incident checks must be `ready`; disabled query preview
does not block the dashboard. A local authenticated deployment with loopback
API/UI ports can use its existing `PHLO_AUTHZ_TOKEN` for the same non-mutating
checks on startup. The token is never saved or forwarded across redirects.
Protected external deployments require verification through their real ingress
session, not a development identity.

There is no shared Observatory token or browser `authToken` setup. Do not put
service credentials in browser code. An unauthenticated API response remains
HTTP `401`, and an authenticated policy denial remains HTTP `403`.
