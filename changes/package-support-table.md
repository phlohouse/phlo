### Added
- docs: generated package support page (`docs/reference/package-support.md`) listing every package as supported, preview or development only, with whether `phlo[defaults]` installs it and its release-set version; regenerated from `registry/support/v1.json` with the other references and at release
- phlo-openbao: full README covering sign-in (token and AppRole), settings, policy, behaviour, backups and troubleshooting

### Changed
- ci: the nightly no longer turns red when no hosted macOS Apple Silicon runner picks up the platform job; it warns instead. A platform job that started and failed or was cancelled still fails the nightly

### Fixed
- docs: the package reference no longer lists a stale `defaults` extra (it missed phlo-alerting, phlo-oauth2-proxy and phlo-openbao); support status now comes from the generated page
