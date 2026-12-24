# ADR 0168: The same rules always decide which provider is used

## Status

Accepted (back-filled 2026-12-24).

- Original decision: March 2026
- Evidence: [#296](https://github.com/phlohouse/phlo/pull/296) (2026-03-15); [#1654](https://github.com/phlohouse/phlo/pull/1654) (2026-12-22, object store follows its service)
- Decision owner: Phlo project maintainers

## Context

[ADR 0041](0041-capability-primitives-and-orchestrator-adapters.md) lets several packages offer the same capability, such as two query engines. Phlo took the first one that it found. With two installed, the answer depended on the order in which Python listed them.

## Decision

Phlo takes the first of these that gives an answer:

1. the name in the call itself
2. the tag `phlo/capability/<type>` of the run
3. the choice of the asset
4. the setting `PHLO_DEFAULT_CAPABILITIES`
5. `capabilities.defaults` in `phlo.yaml`
6. the only provider that is installed
7. for an object store, the one whose service `phlo.yaml` enables
8. the default of the family, such as Trino for queries, if it is installed

If none gives an answer, nothing is picked, and the caller says what is missing. A name that is not installed is an error, and Phlo does not take another one in its place.

## Consequences

- The same project gives the same result on every computer.
- Installing a second provider does not change a project that has the default one.
- Code asks for a capability by its type and never for a package by its name.

## Alternatives considered

- **Take the first one found.** The old behaviour, replaced because it was not predictable.

## Related

- [Plugins and capabilities](../../concepts/plugins-and-capabilities.md)
