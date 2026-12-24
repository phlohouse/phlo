# ADR 0167: One family of decorators for each stage, with policies as arguments

## Status

Accepted (back-filled 2026-12-24).

- Original decision: November 2025 (first decorators), May 2026 (families)
- Evidence: [#20](https://github.com/phlohouse/phlo/pull/20) (2025-11-20); [#512](https://github.com/phlohouse/phlo/pull/512) and [#513](https://github.com/phlohouse/phlo/pull/513) (2026-05-18); [#1714](https://github.com/phlohouse/phlo/pull/1714) (2026-12-23)
- Decision owner: Phlo project maintainers

## Context

At first a project had one decorator for a load and one for a check, `@phlo_ingestion` and `@phlo_quality`. Both were tied to one library, dlt and Pandera. A second way to load, with Sling, needed a decorator of its own, and there was no pattern for its name.

## Decision

1. **Each stage has one family, and the provider is the last part of the name**: `phlo.ingest.dlt`, `phlo.ingest.sling`, `phlo.quality.pandera`. The package of a provider adds its own name to the family.
2. **Stages without a choice of provider have one decorator**: `phlo.publish`, `phlo.observe`, `phlo.contract`, `phlo.access` and `phlo.export`.
3. **A policy is an argument and not another decorator.** Examples are `on_schema_change`, `pii`, `retention`, `approve` and `rejected_rows`. A load then says everything about itself in one place.
4. **Every provider understands a policy in the same way.** One that cannot carry it out refuses it, and does not ignore it.
5. **A decorator that does nothing is removed.** `phlo.transform.sql` never ran its SQL and was removed in #1714. The earlier ones went under [ADR 0065](0065-deprecation-and-removal-schedule.md).

## Consequences

- To change the provider of a load, change the last part of the name and the arguments that belong to that provider.
- A new policy has to be built for each provider that can carry it out.
- Signatures get long.

## Alternatives considered

- **One decorator for each library**, as in `@phlo_ingestion`. Replaced in #512.
- **A decorator for each policy, stacked on the load.** No discussion is recorded. `retention` and `approve` were both built as arguments ([ADR 0083](0083-opt-in-data-retention.md), [ADR 0093](0093-approval-before-publish.md)).

## Related

- [Python API](../../reference/python-api.md)
