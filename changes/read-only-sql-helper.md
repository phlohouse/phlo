### Security
- phlo: `validate_read_only_sql`, which `safe_query`, `query_scalar` and `query_exists` use, now accepts only
  statements that read. It used to let `CALL`, `COPY`, `ATTACH`, `SET` and `INSTALL` through

### Fixed
- phlo: `validate_read_only_sql` no longer refuses a `SELECT` with a word such as `update` in a string, a comment, a
  quoted name or a function name, nor `SHOW CREATE TABLE`
- phlo: `limit_sql` keeps its `LIMIT` when the query ends in a `--` comment
- phlo: the check for SQL that changes data, in the engines' command lines, skips names in backticks
