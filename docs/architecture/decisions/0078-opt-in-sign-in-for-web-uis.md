# ADR 0078: Opt-in sign-in for every web UI, with a local identity provider for development

## Status

Accepted (2026-12-03). Keeps the no-login development identity (`dev_user`, static `dev_mode`) as the default and adds sign-in that the operator turns on.

- Decision owner: Phlo project maintainers

## Context

The roadmap's Phase 1 asks for oauth2-proxy in front of Observatory and the API,
with authorisation required on every route. Before this decision:

- A development stack signed every request in as `dev_user` with no login, on
  the strength of the ports being on loopback. Anything that could reach a
  loopback port (another local user, a browser tab, a tunnel) was the admin.
- oauth2-proxy was an optional `proxy` profile behind the Traefik ingress. It
  protected the API and Observatory host names, but each service still published
  its own host port, so Dagster, the MinIO console and the observability UIs had
  no sign-in at all, and the API and Observatory ports bypassed the proxy.
- The API's JWT provider already verified RS256 tokens against an issuer's keys,
  but only for an `https` issuer.

The stack must work with nothing to set up after `phlo init`, and a deployment
must be able to swap in its own identity provider. Phlo is a framework: whether
a lakehouse has sign-in is its operator's decision, not Phlo's.

## Decision

1. **Services declare their web UI ports.** A service definition lists the
   container ports of its browser UI or API under `sign_in`. Observatory, the
   API, Dagster, the MinIO console, pgweb, Grafana, Prometheus, Loki and Alloy do.
   Ports that programs use (PostgreSQL, the S3 API, Trino, Nessie) and services
   with their own login do not.
2. **A sign-in gateway publishes them.** When the stack includes the `gateway`
   service (Traefik with a generated file-provider configuration, no Docker
   socket), `phlo services init` removes each declared port from its service and
   publishes it on the gateway instead, on the same host port and on loopback.
   Every gateway route passes oauth2-proxy's `forwardAuth` first. Browsers
   without a session are sent to the sign-in page; requests with a valid bearer
   token from the identity provider pass; everything else gets `401`. Cookies are
   scoped to the host, so one sign-in covers every port.
3. **The Traefik ingress never runs without sign-in.** It depends on
   oauth2-proxy, and every router built from Docker labels gets the sign-in
   middlewares.
4. **Development uses a real identity provider.** The stack includes Dex with
   one generated account (`admin@phlo.localhost`, password generated into
   `.phlo/secrets/.env`). The API verifies Dex's tokens with the same JWT provider
   a deployment uses, mapped to roles by the token's `sub`. An `http` issuer is
   allowed only on loopback, only with `PHLO_AUTH_JWT_ALLOW_INSECURE_HTTP`, and
   never in production or regulated mode.
5. **The CLI signs in as the local account.** `phlo services start` checks
   readiness with a fresh token from Dex, and CLI calls to loopback gateway ports
   (`phlo status`, `phlo logs`, WAP launches) send one. Nothing writes the token
   to disk.
6. **Upgrades never change it by themselves.** `phlo services upgrade --auth`
   moves a generated no-login development stack to the local sign-in in its
   reviewed plan, giving the local account the roles `dev_user` had; without
   `--auth` a stack keeps what it has.
7. **Deployments bring their own identity provider** by disabling `dex` and
   setting oauth2-proxy's issuer and client and the API's `PHLO_AUTH_JWT_*`.
8. **Sign-in is the operator's choice, and off by default.** `phlo services init`
   sets up the local Observatory without sign-in: the UIs publish their own
   ports and the API treats every request as `dev_user` with the `admin` role.
   `phlo services init --auth` sets up everything above. `--no-auth` asks for
   no sign-in explicitly, also outside loopback development. Phlo never refuses
   it, in production or regulated mode included; it warns that anyone who can
   reach the ports gets admin rights.

## Consequences

- With `--auth`, no web UI in a generated stack is reachable without signing
  in, including in development. The local password is one more thing to find;
  `phlo services start` says where it is.
- Without it, anyone who can reach the UI and API ports is the admin. That is
  the operator's call, and init says so.
- oauth2-proxy, Dex and the gateway are in `phlo[defaults]` and the blessed core.
- The gateway listens on the default host port numbers inside its container, so
  host ports stay configurable through each service's own variable.
- Release acceptance covers both: the fresh journey uses `--auth` and signs in
  through the gateway, in the browser and for API calls; the upgraded journey
  keeps no sign-in.
