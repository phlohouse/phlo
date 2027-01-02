# ADR 0241: phlo names the copies that a new rule has overtaken

## Status

Accepted (2027-01-02)

- Decision owner: phlo project maintainers
- Applies to `phlo.security.copies`, `ExportContext.select`, `phlo_trino.publishing`, `phlo authz sql` and `sync`, and **Who can see it** in Observatory.
- Builds on [ADR 0240](0240-engines-give-each-person-what-their-role-allows.md).

## Context

An export or a table copied to PostgreSQL leaves out what the rules hide when it is made. No engine applies rules to it afterwards. Someone who hid a column later was told that it was hidden, while every earlier copy still showed it.

## Decision

1. **Whatever makes a copy records what it left out.** The record has the tables and columns read, what was shown instead of each column, and the row filter. `.phlo/copies/` has one record for each copy and partition, and making the copy again replaces it.
2. **Core compares the records with the rules.** It knows no engine and no destination. A package that makes copies calls `note_copy`.
3. **phlo says it where the rule is made.** `phlo authz sql` names the copies that the change has overtaken. `phlo authz sync` and **Who can see it** name all of them. Each comes with the command that makes the copy again.
4. **phlo makes and deletes nothing by itself.** Making a copy again sends files to other people, and an earlier file can be a record that someone needs.
5. **A copy of an audited run counts once the run is published**, because the earlier files are the ones in use until then.

## Consequences

- Copies made before this version have no record until they are made again.
- A file that a query of one's own wrote has no record, as no rule applied to it either.
- A rule that only changes what is shown instead of a column also counts as newer than the copy.

## Alternatives considered

- **Keep this in the manifest of an export.** Rejected: copied tables have none, and a retry that finds another manifest fails.
- **Make the copies again at once.** Rejected: see point 4.
