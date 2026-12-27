### Added

- phlo: `to: postgres` under `exports.tables` copies a table to the project's own PostgreSQL, which PostgREST and Hasura read. It needs no address, password or Trino, so it works on a puddle, a pond and a lake. Hidden columns and rows are left out of the copy
- phlo-postgres: `ledger_schema` for `postgresql://` export destinations keeps Phlo's own table of deliveries apart from the exported tables

### Changed

- phlo-postgrest: PostgREST serves a new, changed or dropped table by itself, without `phlo postgrest reload-schema`
