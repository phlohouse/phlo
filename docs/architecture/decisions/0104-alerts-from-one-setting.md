# ADR 0104: Alerts from one setting

## Status

Accepted (2026-12-08). ADR 0208 changes point 4: the watcher is always registered and reads the setting on each tick.

- Decision owner: Phlo project maintainers
- Builds on ADR 0082 (declared capabilities, not engine names) and ADR 0086 (opt-in, off by default).
- Roadmap: Phase 3 "alerting on by one config line", pulled forward for v1.

## Context

`phlo-alerting` could post to Slack, PagerDuty and email, but only after an operator set up to eight `PHLO_ALERT_*` environment variables, and its run-failure sensor was never registered, so a failed run alerted nobody. The production guide told operators to watch Dagster runs, checks, backups and services by hand.

## Decision

1. **One opt-in key.** `alerts: <url>` in `phlo.yaml` turns alerting on; a list sends to several places, and `alerts: {to, events}` limits the events. Absent, nothing changes and nothing is added to the stack. A URL may reference project secrets as `${NAME}` so credentials stay out of `phlo.yaml`. (`events`, not `on`: YAML reads a bare `on` key as `true`.)
2. **Destinations are capabilities chosen by URL.** A new `alert_destination` family: each provider scores how specifically it recognises a URL (`match`), validates it (`check`) and delivers (`send`). The highest score wins; a tie or no match is a configuration error. `phlo-alerting` provides Slack (by host), PagerDuty (`pagerduty://`), email (`smtp://`, `smtps://`) and a generic JSON webhook (any `http(s)://`). Core names none of them.
3. **Sources are capabilities too.** A new `alert_source` family reports what only a plugin can observe, as events plus state for the next look. `phlo-alerting` provides `service_health`. Approvals are read in core from the WAP evidence (`pending_approvals`).
4. **Watcher in the orchestrator daemon.** The orchestrator plugin runs the watcher; for Dagster that is the `phlo_alerts` sensor, registered only when `alerts` is set and running by default. It reads failed runs and failed checks from the event log, approvals and every alert source, starting from now (no history replay). The CLI sends `backup_failed` itself.
5. **Fail closed, at-least-once.** A missing `${NAME}`, an unrecognised URL or a malformed one fails before anything is sent. Every destination is tried; any failure fails the tick, and the cursor advances only after full delivery, so an alert may repeat but is not lost. Errors show only a URL's scheme and host.
6. **Container health through a read-only proxy.** `alerts-docker` (HAProxy over the Docker socket, allowing only `/_ping` and the container list) joins the stack only when `alerts` is set (`enabled_by: alerts` with no `companion_of`, now meaning an opt-in service). Its network is internal; services that run project code join it through the new `project_code_networks` service key. It carries a runtime waiver like the other socket proxies.
7. **Default install.** `phlo-alerting` moves into `phlo[defaults]` and `phlo[ducklake]` (and to `blessed_core` in the support manifest) so the key works in a fresh `phlo init` project with no extra install.

## Consequences

- One line, one secret, `phlo services init`, restart: alerts on failed runs and checks, held approvals, failed backups, and unhealthy and recovered services.
- Third-party packages can add destinations (Teams, Opsgenie) or sources (freshness, cost) without changes to core.
- If the orchestrator daemon itself is down nothing in the stack can alert; operators should still check the stack from outside.
- The older `PHLO_ALERT_*` variables still configure the `alerting` alert sink used by other integrations; they no longer need to be set for alerts.

## Alternatives considered

- **Apprise or another notification library.** Rejected: a large dependency for four destinations, and its URL handlers would not be phlo capabilities.
- **A separate watcher container.** Rejected: a second long-running process with the project's code and secrets, when the orchestrator daemon already runs one.
- **Probing service ports from the watcher.** Rejected: an open port is not health; Docker's own health checks are the source of truth.
