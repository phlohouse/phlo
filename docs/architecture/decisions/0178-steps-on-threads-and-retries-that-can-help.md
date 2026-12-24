# ADR 0178: A run shares a few warm processes, and only retries what a retry can fix

## Status

Accepted (back-filled 2026-12-24).

- Original decision: December 2026
- Evidence: [#1471](https://github.com/phlohouse/phlo/pull/1471) (2026-12-10); [#1488](https://github.com/phlohouse/phlo/pull/1488) (2026-12-11); [#1512](https://github.com/phlohouse/phlo/pull/1512) (2026-12-12); [#1528](https://github.com/phlohouse/phlo/pull/1528) (2026-12-14)
- Decision owner: Phlo project maintainers

## Context

Dagster gives every step a process of its own. Each process imported Phlo and loaded all definitions again before its work began. In a measurement with 25 small loads and 50 models, Dagster used 69 seconds of processor time, most of it for starting up. The services used about 13.

Loads were also tried again after every error, three times by default. A load with bad data failed the same way each time, cost 90 seconds more, and ended with a message that pointed to an unreliable source.

## Decision

1. **Steps run on threads**, up to 16 at once, in the process of the run. When many are ready, a few more warm processes take a share. Most steps wait for a service, so threads are enough.
2. **Dagster still executes each step**, so events, retries and checks are recorded as before.
3. **On macOS there are no extra processes**, because DuckDB crashed in them.
4. **The two older ways remain** as settings, `PHLO_FORCE_IN_PROCESS_EXECUTOR` and `PHLO_FORCE_MULTIPROCESS_EXECUTOR`.
5. **Only an error that is known to be temporary is tried again**, such as a lost connection, a timeout or an HTTP 5xx. Everything else ends the asset at once, also an error that Phlo does not know. #1471 still retried unknown errors. [#1488](https://github.com/phlohouse/phlo/pull/1488) changed that a day later, because such a retry mostly repeats the same failure.
6. **A workflow can say it itself** by raising `RetryableError` or `NonRetryableError`.

## Consequences

- Runs with many small steps are much faster.
- Code in assets has to be safe to run beside other code in one process.
- A thread cannot be killed. When a run is cancelled, a step that hangs in a call is left behind and ends with the process.
- An unreliable source with an error that Phlo does not know has to raise `RetryableError`, or it is not tried again.
- The rule for retries is in the core, so it holds on every orchestrator.

## Alternatives considered

- **One process for each step.** Dagster's own way, kept as a setting.
- **One process for all steps.** Python then uses one processor only.

## Related

- [ADR 0161](0161-dagster-assets-as-the-first-orchestrator.md) and [Retries without duplicates](../../concepts/retries-without-duplicates.md)
