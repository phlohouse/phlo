# ADR 0162: Ingestion stages files first and then merges them by key

## Status

Accepted (back-filled 2026-12-24).

- Original decision: October and November 2025
- Evidence: [#12](https://github.com/phlohouse/phlo/pull/12) (2025-10-14, dlt added, Airbyte removed); [#13](https://github.com/phlohouse/phlo/pull/13) (2025-10-21, rows appended to Iceberg); [#17](https://github.com/phlohouse/phlo/pull/17) (2025-11-06, merge by key); [`62bde89e`](https://github.com/phlohouse/phlo/commit/62bde89e5f5b13de07874c57006a1d975664f176) (2025-11-10, article `docs/blog/05-data-ingestion.md` that explains the two steps)
- Decision owner: Phlo project maintainers

## Context

The first loads went through Airbyte. #12 removed it and added dlt, a Python library that reads a source and writes files. **The pull request gives no reason for the swap.**

A source can fail halfway, and a load is often run again. If rows go straight from the source into the table, a failure leaves half a load, and a second run stores the same rows twice.

## Decision

1. **A load has two steps.** dlt reads the source and writes Parquet files to a staging area. Then the table store writes those files to the table in one commit.
2. **The default is to merge by `unique_key`.** A row with a known key takes the place of the old one, and other rows are added. Running a load again gives the same table.
3. **Other ways to write are an argument**, `merge_strategy`: `append`, `replace` and, since October 2026, `history` ([ADR 0176](0176-a-write-never-changes-a-schema-silently.md)).
4. **The table store does the second step**, not dlt. dlt therefore needs no knowledge of Iceberg, and another store can take its place.

## Why this makes sense (written afterwards)

No reason was written down at the time. The ones below were worked out on 2026-12-24, from the code, the first commits and a comparison with the alternatives. They explain why the choice makes sense, and are not a record of what was thought then.

For dlt in place of Airbyte:

- **It adds no services.** Before #12 the Compose file had 22 services, and 7 of them were Airbyte's. dlt is a library that runs inside the load.
- **A load is code in the project.** It can be reviewed, tested and versioned with the tables that it fills. A connection in Airbyte is set up on a page, and lives in Airbyte's own database.
- **The rows pass through Phlo.** It can check them against the contract, hide personal data and refuse the load before anything is stored. Airbyte writes to the destination by itself.
- **A source without a ready connector is a small Python function.**

What speaks against it: Airbyte has many more ready connectors, and people who do not write Python can use it. Phlo can therefore start the syncs of an Airbyte that you run. That one is outside the stack also because Airbyte no longer supports Docker Compose ([ADR 0129](0129-airbyte-runs-outside-the-stack.md)).

## Consequences

- A failed load can be repeated without cleaning up first.
- A load needs room for its files twice for a short time.
- A source that has no key cannot be merged and has to choose `append` or `replace`.
- Phlo owns the merge, so its speed and its handling of competing writers are Phlo's to look after.

## Alternatives considered

- **Write to the table directly.** Rejected in the article, because an interrupted load could leave a damaged table.
- **Keep Airbyte in the stack.** Removed in #12. Phlo can now start syncs in an Airbyte that you run yourself ([ADR 0129](0129-airbyte-runs-outside-the-stack.md)).

## Related

- [Control how rows are written](../../guides/control-how-rows-are-written.md)
- [ADR 0110](0110-files-as-a-first-class-source.md), [ADR 0115](0115-fivetran-connections-as-ingestion-assets.md) and [ADR 0132](0132-change-tracking-merge-policy.md)
