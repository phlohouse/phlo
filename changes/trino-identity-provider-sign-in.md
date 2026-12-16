### Added

- Opt-in sign-in to Trino through the stack's identity provider:
  `query_auth.identity_provider` in phlo.yaml lets people use the Trino web UI
  and CLI with OAuth 2.0 and lets tools send the provider's tokens (JWT).
  Access is granted to the people listed under `identity_provider.people`;
  service identities and `query_auth.users` keep their passwords. Off by
  default.
