# ADR 0205: Tools ask the project's query engine, and phlo's API answers for one without a server

## Status

Accepted (2026-12-27).

- Decision owner: Phlo project maintainers
- Applies to the role `sql_endpoint`, phlo-superset, phlo-trino, phlo-api and the discovery of services.
- Amends [ADR 0188](0188-one-tool-in-a-container-beside-processes.md): Superset works on a puddle too.

## Context

Superset worked only with Trino. Its manifest named Trino, its driver and its address. A puddle and a pond answer with DuckDB, which has no server: it is a library that opens the lake inside the program that uses it.

Superset can open DuckDB files itself. In phlo that would put DuckDB, its extensions and the passwords of the catalogue and the bucket into Superset's container. Access policies would not hold there, because DuckDB has no users. On a puddle the catalogue is a file that one program at a time may have open for writing, so a chart could hold up a load.

## Decision

1. **A tool asks for a role.** Superset requires `sql_endpoint` and names no engine. A provider says which query engine it answers for, how to reach it, and which driver that takes.
2. **The project's engine decides.** The role is bound when services are discovered, from the capability default `query_engine`. A lake with Trino asks Trino, also when the API runs there.
3. **phlo-api answers for every engine that no other provider names.** It has the engine open already, and its read-only path applies access policies, limits and the audit log.
4. **One route gives rows.** `POST /api/v1/queries/rows` runs a query and answers with its rows. It changes nothing, keeps nothing, and stops the query when the caller hangs up.
5. **The tool has a token for tables only.** `PHLO_API_READER_<TOOL>` signs a tool in under its own name with the role `analyst`. The routes to run a query and to list tables take it, and every other route refuses it.
6. **On a puddle, a container reaches the API through a socket.** The API stays on loopback, where whoever is at the computer is its user. What comes through the socket needs a tool's token, and the proxy in front of it passes on the three routes only.
7. **Superset gets a small driver.** It writes the SQL of the project's engine and sends it to the API.

## Consequences

- Another engine works in Superset as soon as it has a read-only path in phlo, and one entry in the driver with the name that Superset has for its SQL. DuckDB and ClickHouse have one.
- Everyone in Superset is the user `superset` to phlo. Rules for that user hold for all of them.
- A chart gets 100,000 rows at most, and a query two minutes.
- A service that another one needs now runs in the profiles of both. Compose refused a stack in which Superset, in no profile, needed the API, in the profile `api`.
- A bearer token that nobody knows is refused, also where phlo takes everyone on the computer for its user.

## Alternatives considered

- **Superset opens the lake with DuckDB's own driver.** Rejected for the reasons above. People who want that outside the stack can use `phlo connect`.
- **Speak PostgreSQL's protocol in the API.** Rejected: any tool could connect, but Superset would write PostgreSQL's SQL, which DuckDB and ClickHouse do not take in all places.
- **Copy the tables to PostgreSQL for Superset.** Rejected as the way in: `exports.tables` does that already, for the tables that someone picks.
