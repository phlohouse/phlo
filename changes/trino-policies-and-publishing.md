### Fixed
- phlo-trino: a mask or filter for a table or column that `phlo.yaml` writes with capitals now works. Trino's own names have none, so the rule matched nothing and the real values were readable
- phlo-trino: a table published to Postgres hides everything that any of its policies hides, not only the first one
- phlo-trino: a grant for some columns is refused. It was given for the whole table
- phlo-trino: publishing replaces the rows of a table whose columns did not change, so its views, grants and indexes stay. If the columns changed and views are in the way, the error names them
- phlo-trino: `varbinary` columns can be published
- phlo-trino: `DESCRIBE`, `VALUES`, `EXPLAIN`, and `CREATE SCHEMA` on a branch, work while `main` is protected
- phlo-trino: `read_dataframe(schema_class=...)` converts columns written as `Series[int]` or `Optional[int]`
- phlo-trino: `DECIMAL '1.10'` keeps its digits in SQL from the Query page and in changes. It was sent as `1`
- phlo: `EXPLAIN ANALYZE` of a statement that changes data counts as a change
