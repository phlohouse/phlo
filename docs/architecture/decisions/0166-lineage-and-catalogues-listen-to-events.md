# ADR 0166: Lineage and outside data catalogues listen to events and are optional

## Status

Accepted (back-filled 2026-12-24).

- Original decision: October 2025 to March 2026, extended in December 2026
- Evidence: [`5690b402`](https://github.com/phlohouse/phlo/commit/5690b4022cf32ecdae3b0db7213b30aa2717536c) (2025-10-10, Marquez replaced by DataHub); [#12](https://github.com/phlohouse/phlo/pull/12) (2025-10-14, DataHub removed); [#18](https://github.com/phlohouse/phlo/pull/18) (2025-11-06, OpenMetadata added); [#268](https://github.com/phlohouse/phlo/pull/268) (2026-03-03, lineage of columns); [#1453](https://github.com/phlohouse/phlo/pull/1453) (2026-12-10, phlo-catalog)
- Decision owner: Phlo project maintainers

## Context

Within its first six weeks the project used Marquez, DataHub and OpenMetadata in turn. **No reason is recorded for any of these changes.**

[ADR 0033](0033-hook-based-capability-plugins.md) later gave packages a way to listen to what a run does.

## Decision

1. **Phlo keeps its own lineage.** `phlo-lineage` stores which table came from which, down to columns that it reads from dbt's manifest.
2. **A data catalogue from outside is a package that listens to events.** Loads, models and checks report what they did, and do not know who is listening.
3. **A catalogue that is down does not stop a run.** The failure is logged.
4. **None of them is part of the default stack.** OpenMetadata and phlo-catalog are two packages for the same place.

## Why this makes sense (written afterwards)

No reason was written down at the time. The ones below were worked out on 2026-12-24, from the code, the first commits and a comparison with the alternatives. They explain why the choice makes sense, and are not a record of what was thought then.

For dropping Marquez:

- **It shows lineage only.** The notes that came with DataHub also name owners, documentation and lineage of columns as what the new tool adds.
- **It needed code in the loads.** A sensor and a separate asset sent the events for Airbyte.

For dropping DataHub:

- **It was too big for the stack.** It added 9 of the 22 services in the Compose file, among them Kafka, MySQL and OpenSearch. DataHub's own guide names 8 GB of memory as its tested setup.
- **There was little to look up.** One source and a handful of tables do not need a catalogue with a search engine. Dagster showed the lineage already.
- **It went out together with Airbyte**, in the change that brought the stack down to what a small team can run.

What speaks against it: without a catalogue, someone who is not an engineer has no page to look up a table and its owner. OpenMetadata came back as an option for that three weeks later, and today Observatory and phlo-catalog do it too.

## Consequences

- Another catalogue can be added without changing a load.
- When a catalogue was down, it misses what happened in that time until it is synchronised again.
- The lineage of columns is worked out from SQL, and may be incomplete where the SQL cannot be read.

## Alternatives considered

- **Marquez and DataHub.** Both were used and removed. See the reasons above.

## Related

- [ADR 0143](0143-tables-found-by-team-and-map.md) and [ADR 0151](0151-assets-say-which-tables-they-read.md)
