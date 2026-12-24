# ADR 0171: Phlo is AGPL-3.0-or-later, with a contributor agreement and commercial licences

## Status

Accepted (back-filled 2026-12-24).

- Original decision: July 2026, applied to every package in December 2026
- Evidence: [`197e3774`](https://github.com/phlohouse/phlo/commit/197e3774ac09f3fc4c1a73b3687277ac763c54e4) (2025-11-26, first licence removed); [#647](https://github.com/phlohouse/phlo/pull/647) (2026-07-28); [#1619](https://github.com/phlohouse/phlo/pull/1619) (2026-12-17)
- Decision owner: Phlo project maintainers

## Context

The repository had no licence from November 2025 to July 2026. Without one, nobody else may use or change the code.

**No document records why AGPL was chosen over another licence.** The README says that those who want to use Phlo in a proprietary product or service without following the AGPL can ask for a commercial licence.

## Decision

1. **Phlo is licensed under AGPL-3.0-or-later.** That includes every `phlo-*` package in this repository. #647 changed only the main package. Until #1619 the others said MIT, from the template they were made with, or Apache-2.0 in the case of `phlo-catalog-plugin`.
2. **A contribution comes under the same licence.** For a large one, Phlo may ask for a signed agreement, `CLA.md`, that lets it offer the work under other licences too.
3. **Commercial licences are possible** for those who cannot follow the AGPL.
4. **The separate projects have their own licences.** `stencil` is MIT. `phlo-observe`, `phlo-transform` and `phlo-catalog` are Apache-2.0.
5. **A project or plugin made with Phlo belongs to its author**, who chooses the licence.

## Consequences

- Someone who offers a changed Phlo as a service has to publish the changes, or buy a licence.
- Some organisations do not allow AGPL software.
- Code of others may only be bundled if its licence fits, and keeps its notice.

## Alternatives considered

- None are recorded.

## Related

- [Contributing](https://github.com/phlohouse/phlo/blob/main/CONTRIBUTING.md)
