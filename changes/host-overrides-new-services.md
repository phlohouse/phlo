### Fixed
- phlo: `phlo services upgrade` and `phlo services start` add the host user to services a newer release brings in (such as `dagster-code`) when a project's `.phlo/overrides/compose.host.yaml` was written by an older release, keeping the file's existing values; before, `dagster-code` could not read the secrets file after an upgrade (#1467)
