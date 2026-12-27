### Added
- phlo-superset: works on a puddle and a pond, where it reads tables through phlo's API, with access
  policies and metrics
- phlo-api: `POST /api/v1/queries/rows` runs a read-only query and answers with its rows
- phlo-api: a tool of the stack can sign in with a token that reads tables and nothing else
- phlo: a service can ask for the role `sql_endpoint`, which the provider for the project's query
  engine fills

### Changed
- phlo-superset: `SUPERSET_TRINO_PASSWORD` is kept only in a project with Trino
- phlo-api: the log says why the query engine could not be asked

### Fixed
- phlo: `phlo services add` gives running services the settings for a new one before its setup, which
  could fail without them
- phlo: a service without a profile can need one that has a profile
- phlo: a bearer token that nobody knows is refused, also in development without sign-in
