### Added
- ci: add a scale benchmark that runs Phlo at its documented scale envelope on a live stack every night, and on demand, and fails when a step exceeds its budget (`scripts/benchmarks/scale_envelope.py`)

### Fixed
- phlo-dlt: ingestion sources that yield Arrow tables or pandas DataFrames now load; DLT did not add its `_dlt_load_id` and `_dlt_id` columns to them, so every table store refused the merge
- phlo-iceberg, phlo-ducklake: accept dictionary-encoded columns, as DLT stages them, as their plain value type
- phlo, phlo-dagster: contract refresh before `phlo materialize` discovers capabilities once instead of once per table, refreshes only the ingestion tables a list of asset keys names, and no longer runs again in every step process; with 300 assets each step had spent about two and a half minutes on it
