### Fixed
- `ai_` functions: refuse a sample of rows (`USING SAMPLE`, `WHERE random() < 0.1`), which gave
  empty answers because the rows were others when the query ran, and point to
  `ORDER BY random() LIMIT 100`
- `ai_` functions: a run no longer fails when the model's answer to its only new text cannot be read.
  That row gets `NULL` and a warning, as with more texts
- `ai_` functions: work on a field of a column (`payload.body`), and beside a `GROUP BY` of a column
  that has the name of the answer
