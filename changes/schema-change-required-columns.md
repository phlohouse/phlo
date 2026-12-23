### Fixed

- `on_schema_change` with `freeze`, `discard_columns` or `discard_rows` accepts a data frame for a table with required columns. Before, `freeze` refused every load after the first one, and `discard_columns` emptied the required columns and then failed. Empty values in a required column are still refused
- Commands that need this machine's age key skip a damaged line in the key file, and say what to do when no line can be used. Before, they stopped with a Python error
