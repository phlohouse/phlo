### Fixed
- phlo: `phlo services stop` also stops the services that run as processes beside containers (`phlo services start --native`)
- phlo-dagster: `phlo materialize` and `phlo backfill` say that they wait for Dagster to start, and stop with its last log lines when it cannot
