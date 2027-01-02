# ADR 0240: Each engine gives a person what their role allows

## Status

Accepted (2027-01-02)

- Decision owner: phlo project maintainers
- Applies to `phlo.security.accounts`, `query_auth.identity_provider`, `phlo services init --auth`, `phlo authz sql` and `sync`, the `gap` of `AccessPolicySurface`, and Trino's rules in `phlo_trino.access_control`.
- Builds on [ADR 0185](0185-hide-data-by-role-and-more-with-sql.md) and [ADR 0239](0239-a-label-hides-a-column-and-all-made-from-it.md). Changes two points of [ADR 0116](0116-opt-in-query-engine-sign-in.md): people no longer use the `admin` identity or a list of their own, and `--auth` turns on query sign-in.

## Context

phlo knew who has which role, and Observatory kept to it. Trino did not know roles. A rule such as "hide personal data except from admins" hid nothing from someone who connected to Trino with a BI tool. People who signed in to Trino were in a second list, with only `read` or `write`, which could disagree with their role.

A rule that holds in one program only is hardly a rule. There were also two switches: one for the web pages, and one for queries, which few people would find.

## Decision

1. **Core works out who may see what, and names no engine.** `phlo.security.accounts` gives, for each sign-in name, the tables that its roles may read and change, and the rules that hide something from it. It uses the same files and the same test as Observatory.
2. **Each engine enforces it in its own way.** An engine that has users of its own turns these accounts into its own rules, through the `access_policy_enforcer` capability. Trino writes them into its rules file. DuckDB needs none, because phlo says who reads each time.
3. **One switch.** `phlo services init --auth` turns on sign-in for the web pages and for each chosen engine whose service declares `query_auth`. Someone can still turn off query sign-in. A plain project has neither.
4. **One list of people.** `query_auth.identity_provider.people` is gone. A role in `access/roles.yaml` is what counts.
5. **Rules about people come first and are complete.** In Trino, each person's rules end with one that refuses everything else, so a rule for a service can never add to them. Nobody gets the rights of a service by being listed under its name.
6. **When unsure, an engine gives less.** A rule with a condition, or with a pattern that an engine could read too broadly, gives nothing outside Observatory. A table of which something is hidden can only be read. A program without a role is limited by every rule about roles.
7. **An engine says what stays open, in its own words.** `AccessPolicySurface.gap` says who still sees hidden data, and how to stop that. Observatory and `phlo authz sql` show that text unchanged. Where nobody signs in at all, core says so.

## Consequences

- A change with `GRANT` or `REVOKE` reaches Trino within 15 seconds and needs no restart. After editing the files, `phlo authz sync` or `phlo services init` applies the change.
- Someone whose role comes only from a group at the sign-in service gets nothing from Trino, because phlo learns of the group only when they sign in to Observatory.
- Trino has one answer for each person, so it uses the project's default environment and all of a person's roles together.
- `--auth` also turns on encrypted traffic, because Trino takes passwords only that way. Programs on the host have to trust phlo's certificate.
- Copies of data that leave the engine, such as tables in PostgreSQL, still have hidden data left out for everyone. They do not differ for each person, and a copy made before a rule keeps the old values until it is made again.

## Alternatives considered

- **Send every query through the API.** Rejected: BI tools speak to the engine, and would lose its drivers and its speed.
- **Grants in the engine.** Rejected: Trino takes none for Iceberg and Delta tables.
- **A group file with phlo's roles.** Rejected: Trino uses the first rule that matches, so someone with two roles would get the rules of one.
- **Keep the list of people next to the roles.** Rejected: two lists that say who may see what will differ one day.
