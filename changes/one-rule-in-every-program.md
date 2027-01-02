### Added
- phlo-trino: people sign in to Trino with their own account and get what their role allows, with
  the same columns and rows hidden as in Observatory. A role change applies within 15 seconds
- phlo: `phlo services init --auth` also turns on sign-in for the query engine, and encrypted
  traffic for it. `--no-query-auth` leaves out query sign-in
- phlo: `phlo services init --auth` works in a project that has had no sign-in, and keeps the
  roles that you gave others
- phlo: `phlo authz sync` also gives the query engine its new rules after you edit
  the access files
- phlo-observatory: Who can see it lists each person with a role and how much of the table they
  see, for administrators

### Changed
- phlo: `query_auth.identity_provider.people` is gone. Give people a role in `access/roles.yaml`
- phlo: an account under `query_auth.users` can have a role in `access/roles.yaml`
- phlo: `query_auth.identity_provider` is on where people sign in to the web pages
- phlo-observatory: **Who can see it** says plainly when nobody signs in, and how to change that
- phlo: `phlo services upgrade --auth` is gone. `phlo services init --auth --force` adds sign-in,
  also from People and access in Observatory
