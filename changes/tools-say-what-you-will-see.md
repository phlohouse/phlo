### Added

- Observatory's Tools page and `phlo services add` say what you will see once a tool is in, and what to do before it is of use. If that is one command, the page can run it.

### Changed

- The descriptions of all tools say what they do in this project. Each was checked against the code, and most of them by adding the tool.
- Adding Grafana brings Prometheus, Loki, Alloy and the PostgreSQL exporter. Adding Alloy brings Loki, and adding Snowflake, BigQuery or Databricks brings Sling.

### Fixed

- Grafana's charts and logs stayed empty after it was added to a new project, because the tools that collect the data were left out without a word.
- Alloy, Prometheus and Traefik no longer take in the containers of other projects on the same computer.
- The Tools page no longer has a button that opens a web page of Hasura, which is off.
- `scripts/generate_plugin_registry_data.py` keeps the tools that are only a package.
