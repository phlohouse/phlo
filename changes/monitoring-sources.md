### Added
- Monitoring tools plug in through a new `monitoring_source` capability. A package registers what its tool offers: links into its UI (`MonitoringLinks`) and reading the logs it collected (`LogReader`). ClickStack, Loki, Grafana and Prometheus each ship one
- phlo-clickstack: `/api/v1/logs` reads run and asset logs from ClickStack, with nothing to configure once `phlo services add clickstack` has run
- phlo-api: the log endpoints take a `store` parameter to choose the log store when a project runs more than one, and `/api/v1/logs/connection` names the store that answered
- phlo-api: `grafana`, `loki` and `prometheus` extras, added to the API image when the project runs that service

### Changed
- Core and the API no longer name Grafana, Loki, Prometheus or ClickStack. Dashboard, log and metric links come from the monitoring sources the project runs, so a project shows every dashboard it has (ClickStack and Grafana together) instead of the first one found, and no link to a tool it does not run
- phlo-api: `/api/v1/logs` answers 503 `backend_unavailable` when the project has no log store, and 400 naming the choices when it has several and none was chosen. It used to assume Loki at `http://loki:3100`
- phlo-loki: the LogQL query code moved from phlo-api into phlo-loki. Filter values are now escaped before they reach LogQL
- phlo-prometheus: the metric in a query link is URL-encoded

### Removed
- phlo-api: the `loki_url` query parameter on the log endpoints, which existed only to be refused. The log store address is server-side configuration and no parameter can set it
- `DefaultObservabilityBackend` no longer takes `grafana_url`, `prometheus_url` or `loki_url`
