### Security
- phlo, phlo-duckdb: check every table that a query reads, whichever way it names it, and refuse
  functions in the place of a table where phlo cannot tell what they read
