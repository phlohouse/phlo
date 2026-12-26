### Added
- transforms: `phlo migrate stack`, `phlo migrate stacks` and `phlo dbt portability` look up the
  column types of your tables, and list SQL that means something else on Trino because of them: adding
  days to a date as `date + 1`, comparing a date or a number with text, rounding halves, and numbers
  and times written as text.
- metrics: a day, week, month, quarter or year of a time with a time zone starts at midnight in the
  project's `timezone`, on DuckDB, Trino and ClickHouse alike. It was midnight UTC, or in the
  column's own zone on ClickHouse.
- metrics: a query stops with an explanation when a joined table has several rows with the same key,
  because rows would be counted more than once.

### Fixed
- transforms: with phlo-transform, a test file with a mistake in it only fails that test. It stopped every
  model of the project.
- ai functions: a `LIMIT` inside a query, without an order or with equal rows in it, keeps the same
  rows while phlo asks the model and when it runs the query. Some rows had no answer on Trino.
- ai functions, ask phlo: a provider of your own (`own`) at an address on the internet asks for
  `send_texts` like the others. Only one on this computer or in your network does not need it.
- try: stopping `phlo try run`, also with a termination signal, stops the engine that builds the
  model, and the run no longer shows as going on.
- try: numbers inside a list or a struct that differ only in the last digits no longer count as a
  change.
- try: rows with an empty key column are matched with the live ones, instead of counting as removed
  and added.
- metrics: a filter such as `ordered_at__day >= '2026-07-01'` works on Trino, which does not compare
  a time with text.
- clickhouse: a query without rows still shows its columns.
- clickhouse: `AT TIME ZONE` works in queries and in the definitions of metrics.
- metrics: `phlo.semantic` no longer has `rewrite_semantic_sql`. `rewrite_query_sql` and `compile_for`
  are now awaited, because they look at the tables.
