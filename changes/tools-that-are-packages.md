### Added
- phlo: `phlo services tools`, `add` and `remove` cover tools that are only a package: Airbyte, Fivetran, Files, Sling, Snowflake, BigQuery, Databricks, OpenTelemetry and the MCP server (ADR 0197)
- phlo-observatory: the Tools page lists those tools, adds and removes them, and links to the guide for each

### Changed
- phlo-observatory: the Tools page counts the tools that cannot work in the project apart from those you can add, and says where to change what is not on the list

### Fixed
- phlo: a project whose phlo comes from GitHub gets its other phlo packages from there too, instead of older ones from PyPI
