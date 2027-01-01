# ADR 0171: phlo is AGPL-3.0-or-later, with a contributor agreement and commercial licences

## Status

Accepted (back-filled 2026-12-24).

- Original decision: July 2026, applied to every package in December 2026
- Evidence: [`197e3774`](https://github.com/phlohouse/phlo/commit/197e3774ac09f3fc4c1a73b3687277ac763c54e4) (2025-11-26, first licence removed); [#647](https://github.com/phlohouse/phlo/pull/647) (2026-07-28); [#1619](https://github.com/phlohouse/phlo/pull/1619) (2026-12-17)
- Decision owner: phlo project maintainers

## Context

The repository had no licence from November 2025 to July 2026. Without one, nobody else may use or change the code.

**No document records why AGPL was chosen over another licence.** The README says that those who want to use phlo in a proprietary product or service without following the AGPL can ask for a commercial licence.

## Decision

1. **phlo is licensed under AGPL-3.0-or-later.** That includes every `phlo-*` package in this repository. #647 changed only the main package. Until #1619 the others said MIT, from the template they were made with, or Apache-2.0 in the case of `phlo-catalog-plugin`.
2. **A contribution comes under the same licence.** For a large one, phlo may ask for a signed [contributor agreement](../../contributing/cla.md) that lets it offer the work under other licences too.
3. **Commercial licences are possible** for those who cannot follow the AGPL.
4. **The separate projects have their own licences.** `stencil` is MIT. `phlo-observe`, `phlo-transform` and `phlo-catalog` are Apache-2.0.
5. **A project or plugin made with phlo belongs to its author**, who chooses the licence.

## Why this makes sense (written afterwards)

No reason was written down at the time. The ones below were worked out on 2026-12-24, from the code, the first commits and a comparison with the alternatives. They explain why the choice makes sense, and are not a record of what was thought then.

- **Improvements come back.** Under the AGPL, someone who changes phlo and offers it to others over a network has to share the changes. The GPL asks for that only when the program itself is handed over, and phlo is mostly used over a network.
- **Nobody else can sell a closed phlo.** MIT and Apache-2.0 allow a company to offer a changed version as a service and to give nothing back. For a project with one maintainer that is a real risk.
- **It leaves room for income.** Those who cannot accept the AGPL can buy another licence. That works because one party holds the rights, which is what the contributor agreement is for.
- **It is still open source.** Licences such as the SSPL or the BSL protect more, but the Open Source Initiative does not accept them.
- **The smaller projects have open licences because they are parts.** `phlo-observe` or `stencil` are only useful if others can build them into their own programs.

What speaks against it: some companies do not allow AGPL software at all, so fewer people will try phlo at work or contribute to it.

## Consequences

- Someone who offers a changed phlo as a service has to publish the changes, or buy a licence.
- Some organisations do not allow AGPL software.
- Code of others may only be bundled if its licence fits, and keeps its notice.

## Alternatives considered

- **MIT or Apache-2.0, the GPL, and the SSPL or BSL.** No comparison was recorded at the time. See the reasons above.

## Related

- [Contributing](https://github.com/phlohouse/phlo/blob/main/.github/CONTRIBUTING.md)
