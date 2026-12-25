### Security
- phlo-api: a token that names its scopes goes no further than them on every route. Changing something
  takes `lakehouse:operate`, `project:write` or `admin`, as the reference says.
- phlo-api, phlo-mcp: the project's configuration is shown without the secrets that are written out in
  it.
- phlo-api: a refusal to read or change one table is in the audit log too, when that is on.

### Fixed
- phlo-api: the tokens of `PHLO_API_TOKENS` work beside a sign-in service, as the reference says.
- phlo-api: an incident opens again when its problem comes back after somebody resolved it.
- phlo-api: with `PHLO_PROJECT_NAME` set, people who are not administrators see the pages again.
- phlo-api: operators and developers can sign for what they may do, such as resolving an incident.
- phlo-api: whoever uploads a CSV file can also review and remove it.
- phlo-api: a change to a table made from files is refused before it is saved, and two changes at once
  no longer lose one of them.
- phlo-api: audit records name the project's roles, not the groups of the sign-in service.
- phlo-api: odd claims in a token, impossible notebook paths and NUL characters give a clear refusal
  instead of an error of the server.
