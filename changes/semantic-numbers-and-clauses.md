### Fixed
- semantic layer: `OFFSET` in `FROM semantic.metrics` works, and clauses that phlo left out without a
  word (`GROUP BY` something else, `DISTINCT ON`, `QUALIFY`, a sample, `NULLS FIRST`, `LIMIT` in
  percent) are refused
- semantic layer: columns come in the order of the `SELECT`, a table alias works, and names can be in
  any case
- semantic layer: a count is 0 instead of empty where one of two tables has no rows, a division by
  zero in a derived metric is empty instead of infinite, and grouping by a foreign key keeps the
  values that the other table does not have
- phlo semantic validate: refuse broken SQL, aggregates and subqueries in expressions, unknown or
  repeated inputs of a derived metric, fields that a metric's type does not read, and unknown keys
- phlo semantic query: return more than 1,000 rows when `--limit` asks for them
- phlo query, phlo semantic query and phlo try: `--json` stays valid JSON with infinite numbers
- phlo change live: refuse a metric that cannot be asked for, such as one that filters on a dimension
  that is not there
- phlo semantic query and compile: refuse options beside `--sql` instead of ignoring them
