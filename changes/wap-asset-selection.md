### Added
- phlo-dagster: with WAP enabled, `phlo materialize --select` and the new `phlo backfill --select` launch a whole asset selection (groups, tags, `+asset`, lists) as one Dagster run on one `pipeline-run-*` branch, published as one commit. The selection is resolved against the launching Dagster endpoint before the branch is created and sealed in the launch manifest; workers and promotion refuse a run whose assets differ.

### Fixed
- phlo-dagster: a WAP `phlo materialize` of an unpartitioned asset no longer sends the default partition to Dagster.
