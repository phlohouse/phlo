# ADR 0239: A label hides a column and all that is made from it

## Status

Accepted (2027-01-02)

- Decision owner: phlo project maintainers
- Applies to `labels` and the key `label` of `access_policies`, `SET LABEL`, `ALTER LABEL ... HIDE`, `SHOW LABELS`, `phlo.column_origins`, `phlo.security.labels`, the page Personal data in Observatory, and the column lineage of dbt models.
- Builds on [ADR 0084](0084-access-policies-column-masks-and-row-filters.md) and [ADR 0185](0185-hide-data-by-role-and-more-with-sql.md). Changes two points of [ADR 0191](0191-suggest-what-to-hide-and-let-a-person-decide.md): hiding what phlo suggests is now a label, and a column with a space in its name can be hidden.

## Context

A mask is about one column of one table. A model that reads the column makes another table, and nothing there is hidden until someone writes a second rule. In a lakehouse where a name goes through raw, silver and gold, that is three rules, and the next model is open from its first build until someone thinks of it.

ADR 0191 turned down rules for tags as a second way to say the same. That was right for one table. It left out the tables that are made from it, which a rule for each table cannot cover before they exist.

phlo did know which column comes from which, but by name only: `contact` made from `email` was lost. That is the column one would most like to find.

## Decision

1. **A label says what is in a column, and one rule hides the label.** `labels` names columns, and an entry of `access_policies` can have `label` in place of `table`. A label by itself hides nothing. A project has no labels until someone writes one.
2. **A label follows the column through the SQL of the models.** phlo reads each model's SQL and works out which columns each of its columns is made from, whatever they are called. A column that only decides which rows there are, in `where`, `join` or `group by`, does not pass its label on. `length(name)` does, because phlo cannot know what is still personal. A person can stop a label at one column, with `without`.
3. **Where phlo cannot follow, it says so.** A model in Python, or one whose SQL depends on the database, goes by equal names, and is named with the reason wherever labels are shown. If the models cannot be read at all, nobody is shown anything, and nothing is built.
4. **Engines do not know of labels.** phlo turns a rule about a label into ordinary rules for each table, so each engine with the `access_policy_enforcer` capability keeps to it without a change of its own.
5. **An engine that reads rules from files has them before the table is built.** phlo writes them and waits until they count, for as long as the engine says. Otherwise a new table would be open for some seconds.
6. **A column stays hidden until its table is built again.** A changed model makes another column, and the table still has the old one. phlo writes down which columns have had a label, in `.phlo/labels-seen.json`.
7. **Hidden means nothing at all.** A label covers columns of every type, so the column is empty in its own type. A mask for the column itself goes first, for whoever wants `***`.
8. **Transformation tools give the SQL.** Each provider returns what its models would run. phlo fills in dbt's macros from the manifest and does not run dbt for it. `phlo lineage column import-dbt` uses the same reading.

## Consequences

- Assets in Python that read a labelled table and write another are not followed, and phlo cannot name them: nothing says which columns they use.
- A label can cover more than it has to, such as the length of a name. That is the safe side, and `without` corrects it.
- A model that gives an old column name another meaning is taken at its word before the table is built again.
- Running dbt without phlo builds tables that Trino has no rules for until phlo writes them.
- The Trino that programs use knows phlo's roles only as far as `query_auth` does, as with every rule about roles.

## Alternatives considered

- **Tags on tables in the catalogue.** Rejected: Nessie, DuckLake and Delta each keep them differently or not at all, and they would not be in Git.
- **Copy masks to new tables at build time.** Rejected: it writes rules that nobody asked for into the project's files, and they stay when the model changes.
- **Ask dbt to compile for each change.** Rejected: it needs the database and takes seconds, and the answer is needed each time someone reads a table.
- **Follow conditions too.** Rejected: nearly every table would then be hidden, because most join or filter on a customer.
