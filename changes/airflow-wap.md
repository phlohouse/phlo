### Added
- phlo-airflow: Write-Audit-Publish and `approve=` on Airflow. `phlo materialize` stages the selection on one staging ref, tasks verify the sealed launch before writing, and the `phlo_platform_wap` DAG publishes a batch once every run succeeded and its blocking checks passed (holding `approve=` assets for `phlo wap approve`); `phlo_platform_wap_cleanup` removes old staging refs.

### Changed
- phlo: WAP launch, verification, promotion and cleanup moved from phlo-dagster to `phlo.orchestrators.wap`; orchestrators supply a `WapRunStore`.
- phlo: the WAP evidence profile requires the terminal evidence of the orchestrator that ran the batch (`dagster.terminal` or `airflow.terminal`), not always Dagster's.

### Fixed
- phlo: run reconciliation no longer fails on catalog changes stored with a publisher's outcome (`promoted`, `rejected_quality`, `skipped_quality_evidence_unavailable`); they read as the merge result, so promoted WAP runs finish.
- phlo: a WAP run that merged and cleaned up but was not yet reconciled is retried instead of staying `promotion_pending`.
