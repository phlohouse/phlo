### Added
- release: the nightly and manual release rehearsals qualify the candidate at production scope (`scripts/release_golden_path.py --qualification production`), so they also run the live production readiness preflight on the candidate's stack, the evidence the support manifest's release gates rest on. PR rehearsals keep the scope the manifest requires

### Changed
- phlo: production readiness accepts service tokens (`PHLO_AUTHENTICATION_PROVIDER=service_token` with `PHLO_AUTH_SERVICE_TOKENS`) as a verified sign-in provider, as regulated startup already does
- phlo: a protected backend whose published ports are all bound to loopback passes the readiness port check with a warning instead of failing; ports on any other address still fail
