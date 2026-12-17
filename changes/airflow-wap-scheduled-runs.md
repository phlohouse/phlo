### Added
- phlo-airflow: `cron` and `watch` keep running with WAP enabled. Each cron becomes a `phlo_wap_cron_<hash>` DAG and each watch DAG starts a WAP batch: the DAG prepares the launch, runs the assets' DAGs in order and records the runs, so each trigger publishes as one commit with `schedule:<name>` or `sensor:<name>` as its author. A repeated trigger never launches twice.
- phlo-airflow: `phlo materialize --wait` waits until a WAP batch is published and reports the commit hash, or exits non-zero with the reason.

### Fixed
- phlo-airflow: a WAP batch that started no run is failed instead of published.
