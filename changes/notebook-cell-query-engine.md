### Added
- phlo-api, phlo-observatory: each notebook SQL cell can pick which installed query engine it runs on, so a notebook can read Trino and ClickHouse (or any engine with a read-only path) side by side; cells that pick none keep running on the selected engine
