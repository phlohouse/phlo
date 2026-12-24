# ADR 0184: Tools connect through what the stack has

## Status

Accepted (2026-12-24).

- Decision owner: Phlo project maintainers
- Amends [ADR 0118](0118-connect-tools-outside-the-stack.md), which added `phlo connect` and the Connect page.

## Context

ADR 0118 was written when every stack had Trino. It matched tools to endpoints by capability, but each BI tool and SQL client had one recipe, for Trino. On a puddle and a pond, which have DuckLake and no Trino, all of them said "this stack has no Trino SQL endpoint". Most can open a DuckLake with a DuckDB driver.

DuckLake has no server. A tool opens the catalogue and the files itself, and has to be given both. A puddle fits in one address, `ducklake:sqlite:<path>`. A pond does not: it also needs a password, a schema and keys for its bucket, and most tools have one field.

## Decision

1. **A tool has a route for each protocol it can use.** `ConnectClient.routes` maps a protocol to a recipe, a description and a link. A tool takes the first route whose endpoint the stack declares. No protocol is the default one.
2. **Packages add routes to tools that phlo knows.** A `connect_client` with a known name adds its routes, ahead of the ones that are there. Before, it replaced the tool.
3. **Power BI, Tableau, Metabase, DBeaver, JDBC, Python and DuckDB have a DuckLake route.** Each opens the lake read-only.
4. **A lake that does not fit in an address is saved once, as a DuckDB secret.** The recipe starts with SQL that creates persistent secrets. Their name has the project's name and a mark of its address, because all projects of a person share one place for secrets. The tool then opens that name.
5. **A tool that cannot connect says what it needs and what would help.** Looker needs a SQL server. PyIceberg, Spark, Databricks and Snowflake read Iceberg only. The advice is a lake stack, or an export where phlo has one for the tool.
6. **DuckLake endpoints warn that phlo's rules do not apply.** Roles, column masks and row filters are enforced by phlo's own queries, and these tools read the files. The endpoint of a puddle also says that it works on one computer only.

## Consequences

- The steps on a lake stack are unchanged.
- The connectors for Power BI, Tableau and Metabase are made by MotherDuck, not by the tools' vendors.
- DuckDB stores persistent secrets unencrypted in the user's home folder. The recipe says so.
- A tool's DuckDB must be as new as the lake's catalogue. The recipe names the version that the project uses.
- JDBC addresses turn off streamed results: with them on, a second query on the same connection fails while the first is open.
- Checked live on a puddle and a pond: Python, JDBC, Metabase and DuckDB, and DBeaver on a puddle. Writes were refused. Tableau's SQL was run through JDBC, and Power BI's address through the ODBC driver on Linux. Power BI and Tableau themselves were not run.

## Alternatives considered

- **Put Trino in the smaller stacks.** Rejected: a puddle has no containers, and a pond is meant to be small.
- **Serve DuckDB over the PostgreSQL protocol.** Not now: it would let phlo enforce its rules for outside tools, and Looker could connect. It is a new service with a sign-in of its own, so it needs a decision of its own.
- **Put the password in the address.** Rejected: tools show and log addresses, and the bucket's keys have no place in one.
