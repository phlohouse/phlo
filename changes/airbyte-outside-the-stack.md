### Changed
- phlo-airbyte: phlo no longer runs Airbyte. Airbyte runs only on Kubernetes, so
  the Airbyte containers `phlo services add airbyte` added never ran a sync (ADR
  0129). Connections now sync in an Airbyte you run with `abctl` (or Helm) or in
  Airbyte Cloud, through Airbyte's public API: set `AIRBYTE_API_URL` and the
  `AIRBYTE_CLIENT_ID` / `AIRBYTE_CLIENT_SECRET` project secrets (see
  docs/guides/sync-airbyte-connections.md). Projects that enabled the old
  services: `phlo services stop`, then `phlo services remove airbyte`.

### Removed
- phlo-airbyte: the `airbyte`, `airbyte-temporal`, `airbyte-manifest` and
  `airbyte-bootloader` services, the `airbyte` runtime resource, and the
  `AIRBYTE_HOST`, `AIRBYTE_PORT`, `AIRBYTE_SYNC_TIMEOUT_SECONDS` settings (a
  connection's `max_runtime_seconds` bounds its sync).

### Fixed
- phlo services: `phlo services start` names services that `phlo.yaml` enables
  but no installed package provides any more, and `phlo services remove` can
  remove such a name.
- phlo-airbyte: `phlo airbyte` commands exit non-zero with the reason when
  Airbyte is unreachable or refuses them, instead of crashing.
