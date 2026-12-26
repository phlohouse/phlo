### Changed

- phlo-postgrest: `phlo postgrest generate-views` makes the roles `anon`, `analyst` and `admin` that its views are for

### Fixed

- phlo-postgrest: people with an `analyst` or `admin` token can read the views of models tagged `public`; before, only people without a token could
- phlo-hasura: `phlo hasura sync-permissions` names each permission that it could not set and fails; before, it said that all was synced
- phlo-catalog-plugin: `phlo catalog sync` sends the tables of every table store; before, it sent none from DuckLake
- phlo-catalog-plugin: `phlo catalog sync --prune` stops when the project's tables cannot be listed; before, it could hide all of them in the catalogue

### Removed

- phlo-postgrest: `phlo postgrest setup-auth`, which failed in every project and left two accounts with well-known passwords behind. PostgREST checks tokens itself with `jwt-secret`
