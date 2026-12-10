### Added
- phlo-clickstack: telemetry works from the first start. `phlo services add clickstack` is the whole setup: the stack gives Dagster and the Phlo API the collector's address and a generated ingestion key, and the API a generated read-only account to serve run traces from. Nothing is set in `phlo.yaml`
- phlo-clickstack: the OpenTelemetry collector ports are published (`CLICKSTACK_OTLP_GRPC_PORT`, default 14317; `CLICKSTACK_OTLP_HTTP_PORT`, default 14318)
- ci: nightly live runs of phlo-clickstack and phlo-otel in a fresh lakehouse

### Changed
- support: phlo-clickstack moves from preview to supported optional; every supported optional package now has a nightly live run
- phlo-clickstack: depends on phlo-otel, the exporter that feeds it
- phlo-api: no longer names ClickStack in its service manifest. It is a client of whichever telemetry service the stack runs (`client_of: [telemetry, observability]`), and its image gets a provider extra for each such service the project runs
- phlo-otel: requires OpenTelemetry 1.36 or newer
- services: a service hands settings to its clients only when it starts with the project. Every installed profile service is rendered into the Compose file, so an installed monitoring package the project never added no longer points Dagster or the API at an address nobody answers. Add it with `phlo services add` (or `phlo services init --profile`) to switch it on

### Fixed
- phlo-otel: log export crashed on every record with OpenTelemetry 1.46 (`LogRecord` no longer takes `trace_id`); trace ids are now passed as a context, which every supported release accepts
- phlo-clickstack: an unset `CLICKSTACK_QUERY_USER` no longer sends an empty user name, which ClickStack rejected

### Security
- phlo-clickstack: the image's `api` and `worker` database accounts, whose passwords are published, are removed. Phlo reads through a read-only account with a generated password
