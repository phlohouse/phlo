# ADR 0191: Suggest what to hide, and let a person decide

## Status

Accepted (2026-12-25)

- Decision owner: Phlo project maintainers
- Applies to `phlo.security.personal_data`, `not_personal_data`, `SHOW PERSONAL DATA`, `phlo authz personal-data`, `/api/v1/admin/personal-data` and the page Personal data in Observatory.
- Builds on [ADR 0084](0084-access-policies-column-masks-and-row-filters.md) and [ADR 0185](0185-hide-data-by-role-and-more-with-sql.md), which hide columns.

## Context

Phlo can hide a column from people, but someone has to know that the column needs it. In a lakehouse with hundreds of tables nobody reads them all, and a column `contact` or `note` does not say that it has email addresses in it. Snowflake solves this with sensitive data classification: it samples a table, names the kind of data and can put tags and masks on by itself.

A program that looks for personal data is wrong in both directions. It misses some, and it takes a template's name for a person's.

## Decision

1. **Phlo suggests, and a person decides.** Nothing is hidden, tagged or changed by a look. There is no setting that hides by itself. A wrong mask breaks reports without anyone having asked for it, and a list that hides by itself would be taken for complete.
2. **Hiding is the masking that exists.** Each suggestion is one `ALTER TABLE ... SET MASK` statement, which goes through the same check, file and audit as one written by hand. There is no second kind of rule and there are no tags.
3. **"Not personal data" is an answer too.** It is kept in `not_personal_data`, in the same file as the table's masks, so it is reviewed and in Git. Without it the same wrong suggestions would come back each time, and people would stop reading them.
4. **Names and values count together.** Values that can be only one thing, such as email addresses or card numbers with a right check digit, count whatever the column is called. Kinds that values alone cannot show, such as a date of birth, need a name that says so, and values that fit. Values that do not fit overrule a name.
5. **It uses rules, and no language model.** Rules run everywhere, cost nothing, give the same answer twice and can say why. A model would have to see the values, which is the thing to protect.
6. **No value leaves the look.** Up to 1,000 rows are read through the engine's read-only path, as the person who asks. What is kept and shown is the kind and how many values fit.
7. **It works on every engine that can answer a query.** It needs only the list of columns and `SELECT`. Whether hiding is offered depends on the engine's `access_policy_enforcer` capability.
8. **Someone has to start it.** Reading values of every table costs on a large lake, so that happens when an administrator asks, one table after the other. Until then names alone count, and the page says so. Opening the access tab of one table reads that table.

## Consequences

- An empty list is no proof. The page and the docs say how far Phlo has looked.
- The first rows of a table are read, not a random sample: engines sample in different ways, and some read the whole table for it. Personal data that is only in later rows can be missed.
- The names that Phlo knows are English. Other languages are found by their values only.
- Columns whose names a rule cannot hold, such as ones with a space, are listed but cannot be hidden.
- Suggestions follow the table: a new column is suggested by its name right away, and by its values after the next look.

## Alternatives considered

- **Hide likely columns by itself.** Rejected, as point 1 says.
- **Look during each load.** Rejected for now: it would slow every load to find what rarely changes. A look on a timetable can come later.
- **Tag columns, and have rules for tags.** Rejected: it is a second way to say the same, and phlo's rules are per table.
- **Use Presidio.** Rejected: it brings language models of hundreds of megabytes for free text, and for whole columns a check of the format does the same.
