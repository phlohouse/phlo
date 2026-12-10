### Fixed
- phlo: generated host overrides list each service's identity settings in one fixed order, so an upgrade from a release without `dagster-code` no longer fails with "Plan is stale or changed" when it re-renders the files in a new process
