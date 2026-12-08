### Added
- phlo: the plugin API has a version (`phlo.plugins.base.PLUGIN_API_VERSION`, 1.0); plugins declare the range they support in `PluginMetadata.plugin_api`, and discovery refuses a plugin that declares none or excludes the running version
- phlo: `phlo.deprecation` helpers name the removal release and replacement, and count each use
- phlo: `phlo upgrade plan --allow-untested-path` accepts an upgrade of more than two release lines
- phlo-api: every unversioned route family is also served under `/api/v1` (`/api/v1/config`, `/api/v1/plugins`, `/api/v1/logs`, `/api/v1/service-definitions` and the rest)
- docs: stability and upgrade policy (ADR 0100)

### Changed
- phlo: `phlo upgrade plan` blocks an upgrade more than two release lines ahead and names the release to step through
- phlo-mcp: calls only `/api/v1` routes
- phlo: the local Observatory development identity may read services, observability, maintenance metrics and logs through `/api/v1` (`phlo services upgrade` adds the grants to existing development stacks)

### Deprecated
- phlo-api: `/api/authoring`, `/api/backends`, `/api/config`, `/api/continuity`, `/api/contracts`, `/api/loki`, `/api/maintenance`, `/api/observability`, `/api/plugins`, `/api/registry` and `/api/services`, removed in 0.21.0; responses carry `Deprecation`, `Link` and `Phlo-Removed-In` headers
- phlo-dbt: `phlo dbt publishing scaffold --iceberg-schema`, removed in 0.21.0; use `--physical-schema`
