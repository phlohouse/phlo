### Changed
- phlo-dlt: `partitioned_sql_resource` hands each fetched batch to DLT as an Arrow table typed the way DLT types rows, instead of one Python dict per row. DLT normalizes Arrow without a per-row pass: a 250k-row Postgres partition's extract fell from 8.4 s to 1.0 s and its whole run from 12 s to 4.8 s. Column hints (including text columns from the validation schema) are honoured; a batch Arrow cannot hold as DLT would (nested values, mixed types) goes to DLT as rows, and so does the rest of the partition. `run_partitioned_sql_batches` and `column_hints` are exported

### Fixed
- phlo-dlt: date, decimal and other object-typed validation schema columns were forced to text when staging rows, so the load failed against the table the contract created (`string -> date32`)
- phlo-dlt: staged files from one load that mixed Arrow and row items could not be combined (`_dlt_load_id` dictionary vs string)
