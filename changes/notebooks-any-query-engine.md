### Added
- phlo-api: run Observatory notebook SQL on the selected query engine through a declared `read_only_query` capability instead of assuming Trino
- phlo-clickhouse: add a read-only notebook query path with server-side row and time limits and cancellation

### Changed
- phlo-api: label notebook SQL cells with the selected query engine; stored `trino` cells keep working and keep their schedule signatures
