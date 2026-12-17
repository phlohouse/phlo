### Fixed
- phlo-dlt: an explicit `table_schema` on `@phlo_ingestion` gets the load columns every row carries (`_dlt_*`, and `_phlo_*` with `add_metadata_columns`), so the first load no longer fails with "Unexpected columns"; `schema_policy="drop_extra"` keeps the schema as written (#1599)
- phlo-dlt: a partitioned ingestion whose source returns no rows for the day is an empty `no_data` load instead of a failed run; `quality_checks` still run on an empty frame, and `allow_empty=False` (or `True` for unpartitioned sources) chooses otherwise (#1600)
