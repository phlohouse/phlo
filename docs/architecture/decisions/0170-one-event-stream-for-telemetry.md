# ADR 0170: One stream of events for logs, metrics and traces, and monitoring tools as add-ons

## Status

Accepted (back-filled 2026-12-24). Amends [ADR 0040](0040-centralized-logging-layer.md).

- Original decision: March and September 2026
- Evidence: [#278](https://github.com/phlohouse/phlo/pull/278) (2026-03-07); [#282](https://github.com/phlohouse/phlo/pull/282), [#283](https://github.com/phlohouse/phlo/pull/283) and [#285](https://github.com/phlohouse/phlo/pull/285) (2026-03-08, OpenTelemetry and ClickStack); [#286](https://github.com/phlohouse/phlo/pull/286) (2026-03-08, `phlo-metrics` moved into the core); [#962](https://github.com/phlohouse/phlo/pull/962) (2026-09-22, `phlo-observe`); [#1448](https://github.com/phlohouse/phlo/pull/1448) and [#1451](https://github.com/phlohouse/phlo/pull/1451) (2026-12-10)
- Decision owner: Phlo project maintainers

## Context

Phlo sent logs, hook events, metrics and OpenTelemetry data along separate paths. #962 describes the effect: the same operation had different names in each, and the parts could not be matched with certainty.

## Decision

1. **`phlo-observe` is the one event layer.** A log line, a metric and the start or end of a step are all events with the same identifiers for the run, the asset and the attempt.
2. **The other forms are made from those events**: the readable output in the terminal, the run history and what is sent with OpenTelemetry.
3. **`phlo-observe` knows nothing about Phlo.** It is a separate project. What a run or a load is stays in Phlo.
4. **Telemetry never stops a run.** If a receiver is down, the work goes on.
5. **A monitoring tool is a package.** ClickStack is the one that is supported, because logs, metrics and traces are in one place. Prometheus, Loki and Grafana still exist as preview packages.
6. **Observatory finds logs and links through a capability**, `monitoring_source`, so it is not tied to one tool.

## Consequences

- One identifier leads from a failed run to its log lines and its traces.
- Phlo works without any monitoring tool, because the run history is its own ([ADR 0114](0114-run-journal-and-run-tree.md)).
- Evidence for audits is separate and strict. It does not go through this stream ([ADR 0048](0048-blessed-run-evidence-composition.md)).
- A change to the shape of events needs a release of `phlo-observe` first.

## Alternatives considered

- **Keep separate paths.** Rejected in #962.
- **Prometheus, Loki and Grafana as the standard set.** That is three tools to run and to connect.

## Related

- [Observability](../../concepts/observability.md) and [Add observability](../../guides/add-observability.md)
