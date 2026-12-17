### Added
- phlo-airflow: Write-Audit-Publish and `approve=` on Airflow. `phlo materialize` stages the selection on one staging ref, tasks verify the sealed launch before writing, and the `phlo_platform_wap` DAG publishes a batch once every run succeeded and its blocking checks passed (holding `approve=` assets for `phlo wap approve`); `phlo_platform_wap_cleanup` removes old staging refs.

### Changed
- phlo: WAP launch, verification, promotion and cleanup moved from phlo-dagster to `phlo.orchestrators.wap`; orchestrators supply a `WapRunStore`.
