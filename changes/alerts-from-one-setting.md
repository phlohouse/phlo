### Added
- phlo: turn on alerts with one opt-in `alerts:` key in phlo.yaml (`alerts: ${ALERTS_URL}`); the stack alerts on failed runs, failed quality checks, runs held for approval, failed `phlo backup create` and unhealthy or recovered services (ADR 0104)
- phlo: `alert_destination` and `alert_source` capability families, so plugins choose destinations by URL and add alert sources without changes to core
- phlo: services can declare `project_code_networks`, and a service with `enabled_by` and no `companion_of` joins the stack whenever its phlo.yaml key is set
- phlo-alerting: Slack, PagerDuty, SMTP email and generic JSON webhook destinations chosen by URL, a `service_health` alert source, and the opt-in read-only `alerts-docker` proxy
- phlo-dagster: `phlo_alerts` sensor, registered and running whenever phlo.yaml sets `alerts`

### Changed
- phlo: `phlo[defaults]` and `phlo[ducklake]` include phlo-alerting, now in the supported core
- phlo-alerting: `phlo alerts test`, `list` and `status` use the phlo.yaml destinations, and `test` exits non-zero when delivery fails
