### Fixed
- phlo, phlo-iceberg, phlo-trino: a `retention` `snapshots` window shorter than 7 days is honoured with a warning instead of refused, since it is the user's explicit choice; Trino lowers the Iceberg connector's `expire_snapshots_min_retention` for that expiry only. Other maintenance calls still refuse below the floor
