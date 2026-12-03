# phlo-oauth2-proxy

Sign-in for every web UI in a Phlo stack.

This package provides three services:

- `oauth2-proxy` checks each request against your identity provider, using
  [oauth2-proxy](https://oauth2-proxy.github.io/oauth2-proxy/).
- `gateway` is a small Traefik that publishes Observatory, the API, Dagster and
  the other web UIs on their usual loopback ports, only through `oauth2-proxy`.
  It needs no access to Docker: `phlo services init` generates its routes from
  the ports each service lists under `sign_in`.
- `dex` is a local identity provider with one generated account, so a
  development stack has a working sign-in with nothing to set up.

## Development

`phlo services init --auth` sets all three up in a development stack. Open
Observatory on `http://localhost:3001` and sign in as `admin@phlo.localhost`
with the password in `PHLO_SIGN_IN_PASSWORD` in `.phlo/secrets/.env`.

## Your own identity provider

Disable `dex` and set the issuer and client in `phlo.yaml`:

```yaml
services:
  dex:
    enabled: false
env:
  OAUTH2_PROXY_OIDC_ISSUER_URL: https://your-idp.example.com
  OAUTH2_PROXY_CLIENT_ID: your-client-id
```

Replace the generated `OAUTH2_PROXY_CLIENT_SECRET` (`phlo secrets set OAUTH2_PROXY_CLIENT_SECRET`) with
your identity provider's client secret. Regenerating the stack keeps it.

See `docs/guides/secure-the-stack.md` for the full walkthrough, including the
API settings and the Traefik ingress.
