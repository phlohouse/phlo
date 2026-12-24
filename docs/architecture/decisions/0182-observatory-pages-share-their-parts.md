# ADR 0182: Observatory pages are built from shared parts, with a list beside its details

## Status

Accepted (back-filled 2026-12-24).

- Original decision: December 2026
- Evidence: [#1698](https://github.com/phlohouse/phlo/pull/1698), [#1716](https://github.com/phlohouse/phlo/pull/1716) and [#1722](https://github.com/phlohouse/phlo/pull/1722) (2026-12-23)
- Decision owner: Phlo project maintainers

## Context

Pages drew their own tables, buttons and messages, so three tables on three pages looked like three designs. They also used a lot of space. In a project with 1,276 runs, the page of runs showed none without scrolling.

## Decision

1. **A page uses the parts in `components/ui`** and draws nothing itself. A lint rule fails if a page contains a raw table, button, field or message.
2. **A page with many things shows a list on the left and the chosen one on the right.** On a phone it shows one at a time.
3. **Small marks in the list show how things went lately.** Larger charts belong in the details.
4. **Pages are dense.** The first screen shows what the page is for.

## Consequences

- A change to a part changes every page.
- A page that needs something new adds it to the shared parts first.
- Pages of extensions are outside the rule, but can use the same parts.

## Alternatives considered

- **A style guide without a check.** The parts existed before, and pages still drew their own.

## Related

- [ADR 0042](0042-observatory-extension-manifests-and-native-ui-plugins.md) and [ADR 0142](0142-failed-runs-grouped-by-cause.md)
