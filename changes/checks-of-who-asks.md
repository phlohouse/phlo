### Security
- phlo-api: with OIDC sign-in, a person's email address counts for roles and access rules only when
  the sign-in service has checked it, as with other kinds of sign-in.
- phlo-api: changes of access, and of the project's changes and tries, go only through their own
  routes, which check more. Turning `api.second_factor` off needs the second factor.
- phlo-duckdb: `access_policies` and rules about tables hold for a query whose `WITH` shares its
  name with a table or view.
- phlo-api: a preview of a table asks for the right to query that table, as the Query page does.
- phlo-api: the rows of a try follow the access rules as they are now, and the rules about its table.

### Fixed
- phlo-duckdb: a query may write `schema.table.column` for a table with hidden columns or rows.
