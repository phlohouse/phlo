### Fixed

- `on_schema_change` with `freeze`, `discard_columns` or `discard_rows` accepts a data frame for a table with required columns. Before, `freeze` refused every load after the first one, and `discard_columns` emptied the required columns and then failed. Empty values in a required column are still refused
- `phlo secrets key` says what to do when the key file is damaged or cannot be read. Before, it stopped with a Python error
