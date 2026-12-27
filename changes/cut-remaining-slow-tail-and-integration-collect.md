### Changed

- Cached per-request source asset authorization and detail lookups in `GET /api/v1/metric-models` so listing large metric collections resolves each unique source asset once instead of once per metric.
- Skipped `tests/integration` directory collection in `conftest.py` before importing heavy service dependencies when `-m "not integration"` is active, and consolidated overlapping Dagster repository checks in `test_asset_check_inventory.py` into a single `WorkspaceProcessContext` (`12.64 s` → `3.25 s`).
