### Added
- phlo-transform: `phlo try` matches a phlo-transform model's rows on its `@key`, or the `key` of an
  incremental model, without `--key`

### Fixed
- phlo-ducklake: a puddle whose tables are already in Parquet files moves to a pond, instead of
  stopping because those files are still on disk
- phlo-transform: after an upgrade phlo uses the engine it is pinned to, not the one an older phlo
  installed in `.phlo/bin`. `phlo transform install --from-source` builds to the same place
- phlo: `phlo connect` and the Observatory show `<POSTGRES_PASSWORD>` in a pond's catalogue address
  instead of an internal placeholder
- phlo: a stack whose Observatory was removed with `phlo services remove observatory` starts, instead of
  asking for the Observatory's ports
- phlo-transform: a try refuses a `PHLO_TRANSFORM_TRINO_ENDPOINT` that names another server than the
  project's Trino, because the try's copies are not there
