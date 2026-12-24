# 3. Define a severity policy for quality checks (blocking vs warn)

Date: 2025-12-14

## Status

Accepted

Amended (2026-12-24): what blocks is now decided in one place, `CheckSeverity` in `phlo.capabilities.specs` ([#817](https://github.com/phlohouse/phlo/pull/817), [#818](https://github.com/phlohouse/phlo/pull/818)). Only `error` and `critical` block. `warning` and `info` do not, and an unknown word counts as `info`. The mapping of Pandera and dbt checks below is unchanged.

## Context

Not all quality failures should have the same impact:

- Contract/schema violations are typically correctness failures and should block downstream work.
- Some tests (e.g., anomaly/drift) are informative and should be warn-only.

We need a uniform policy so check producers and consumers agree on semantics, and so automation can
rely on consistent status meaning.

## Decision

Adopt a shared severity mapping:

- Pandera contract failures are **ERROR** (blocking).
- dbt tests are **ERROR** for `not_null`, `unique`, and `relationships`; other test types default to
  **WARN**.
- dbt tags can override:
  - `tag:blocking` forces **ERROR**
  - `tag:warn` or `tag:anomaly` forces **WARN**

## Consequences

- Users get sensible defaults without needing to annotate every test.
- Teams can still override per-test behavior via tags.
- Consumers (Observatory, sensors) can treat WARN and ERROR differently without custom heuristics.
