### Added
- phlo-observatory: the Tools page lists the tools a lakehouse can have, shows what adding or removing one changes, and does it
- phlo: `phlo services tools` lists the tools in plain words, with how each one stands
- phlo: `phlo services add` and `phlo services remove` take `--check`, which says what would change and changes nothing
- phlo: a service describes itself as a tool with a `tool` block in its `service.yaml` (ADR 0149)
- phlo-api: `/api/v1/host-looks/{kind}` takes a `name`, to look at one thing

### Changed
- phlo: `phlo services add` puts the project back as it was when the new service does not start
- phlo: `phlo services add` starts only what is new, and creates again only the services whose configuration changed
- phlo: `phlo services remove` also removes the helpers that only that service needed

### Fixed
- phlo: a service that keeps crashing, or that could not be inspected in time, no longer counts as started
- phlo-superset: Superset no longer starts on an empty database after its driver failed to install
- phlo-catalog-plugin: `phlo services add catalog` installs the package when it is missing
