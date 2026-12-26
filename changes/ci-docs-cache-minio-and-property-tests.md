### Changed
- ci: cache `docs-site/.next/cache` (written on `main`, restored on PRs), validate `changes/*.md` release notes in `quality / source and file contracts` without triggering a full docs site build, and pull the pinned `phlo-minio` image on PRs unless `packages/phlo-minio/` or `.github/actions/build-minio-image/` changed
- tests: speed up `packages/phlo-pandera/tests/test_cli_schema_generate_behaviour.py` and `packages/phlo-dbt/tests/test_asset_full_refresh.py`, and add Hypothesis property-based tests for schema codegen, grouped dbt full-refresh DAG scheduling, and CI shard balancing
