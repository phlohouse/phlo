### Added
- phlo: `phlo query` runs a read-only query on any stack, and lists the tables it can read with `--tables`
- phlo-mcp: tools that list and compute the project's metrics, describe tables and run read-only queries

### Changed
- phlo: a rejected query names the kind of error the engine gave

### Fixed
- phlo: `phlo semantic query` works in a project that declares no environments, such as a puddle
