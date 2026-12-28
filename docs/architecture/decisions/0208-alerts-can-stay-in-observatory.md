# ADR 0208: Alerts can stay in Observatory, and turning them on restarts nothing

## Status

Accepted (2026-12-27).

- Decision owner: Phlo project maintainers
- Builds on ADR 0104 (alerts from one setting) and changes its point 4.
- Applies to `phlo.alerts`, phlo-alerting, phlo-dagster, phlo-dbos, phlo-airflow, phlo-api and Observatory.

## Context

Alerts went to a chat, by email or to a web address. Someone without one of those at hand could not turn them on, although Observatory was open in front of them. The bell there showed only failed loads and incidents, so broken checks, unusual loads, missing files, failed backups and services that were down went unseen.

Turning alerts on also restarted the services that run loads, because the orchestrator read the setting once, when it started. That cut off a load that was going on.

## Decision

1. **`observatory` is a place like any other.** It goes in `alerts.to`, alone or beside addresses. phlo-alerting provides it as an `alert_destination`, so every source and every orchestrator sends to it without knowing of it.
2. **Each alert is a file.** The destination writes it to `.phlo/state/notices`, and phlo-api reads the folder. Whatever raises an alert can write there: a container, the worker of a project without containers, or a command such as `phlo backup create`, which must be able to report while services are stopped. Files go after 7 days.
3. **One list behind the bell.** `/api/v1/notifications` puts alerts beside failed loads and incidents. A failed run that the list shows already as a failed load is not repeated. Alerts about the same thing are one item, which goes quiet when a recovery arrives. Whose tables concern someone is decided as for failed loads. Who has read what is kept per person, as it was.
4. **The setting is read each time.** The `phlo_alerts` sensor is always registered and looks at `phlo.yaml` on each tick, and so does `phlo worker`. Without `alerts` it does nothing. Airflow needs no change: it reads its DAG files again all the time, so the DAG that sends alerts comes and goes with the setting. So `observatory` and `events` count at once. A new address still restarts the services, because they get its secret when they start.
5. **The browser's own notifications are each person's choice.** They are off, are kept in that browser, and work while Observatory is open in a tab.

## Consequences

- Alerts work in a new project with one button, without an account anywhere else.
- `alerts-docker` starts beside the running services, and those that run project code are joined to its network without a restart.
- When the computer is off, nobody is told. For that, alerts need a place outside it and a heartbeat.

## Alternatives considered

- **A table in PostgreSQL.** Rejected: a failed backup, or a database that is down, could not be reported there.
- **phlo-api collects the alerts itself.** Rejected: the orchestrator does that already, and a second collector would disagree with it about what is new.
- **Web Push, which works with no tab open.** Rejected for now: it needs a service of the browser's maker on the internet, a key pair and a list of who subscribed, and a lakehouse may have no way out.
