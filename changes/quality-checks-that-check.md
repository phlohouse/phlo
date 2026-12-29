### Fixed
- phlo-pandera: the checks that compare two tables run on every query engine; they only worked on Trino
- phlo-pandera: comparing two tables reads the source for the same days as the checked table, and finds groups that only
  one of them has
- phlo-pandera: `MultiAggregateConsistencyCheck` without `group_by` compares each total with its own column
- phlo-pandera: `CountCheck(min_rows=...)` and the comparisons fail on an empty table instead of being skipped
- phlo-pandera: a failure of a check with `blocking=False` is a warning, so a staged table is still published, and a
  `SchemaCheck` follows `blocking` too
- phlo-pandera: `warn_threshold` is a share of the bad rows, as documented, not of the failed checks
- phlo-pandera: a table without `_phlo_partition_date`, such as one that a model builds, is checked without `full_table=True`
- phlo-pandera: a `query` with `OR`, `GROUP BY`, `LIMIT` or `UNION` is read for the right days
- phlo-pandera: `FreshnessCheck` reads times without a zone as UTC on every computer
- phlo-pandera: two checks of the same kind on one table each keep their result
- phlo-pandera: a `SchemaCheck` runs beside the schema of a load and beside another `SchemaCheck` of the same table. It is
  named after its function, `pandera_contract_<function>`; the shared name dropped one of the two, or stopped Dagster
- phlo-pandera: two files whose check functions have the same name for one table are refused; only the last one ran
- phlo-pandera: `phlo schema validate` counts missing descriptions and constraints as suggestions in its last line
- phlo-transform: `phlo transform run --ref dev` builds into the branch on Trino. It is refused where the query engine has
  no such branch, as in a puddle; both built into the live tables
- phlo-trino: a session on a branch names the catalogue of that branch
- phlo: `phlo.quality.rules` takes `phlo.ref(...)` as its table for every rule
- phlo: `phlo.ref("dlt_orders")` names the table with its schema, `"raw"."orders"`; it said only `"orders"`

### Removed
- phlo-pandera: `target_table` and `hash_algorithm` of `ChecksumReconciliationCheck`, and `group` of `phlo.quality.pandera`,
  which did nothing
