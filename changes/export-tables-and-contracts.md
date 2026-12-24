### Added
- phlo: `exports.tables` in `phlo.yaml` exports a table as CSV or Parquet, or copies it to a database, without Python
- phlo: `@phlo.export` takes `reads`, the tables that the function reads, and `metadata`
- phlo-transform: `phlo transform contract MODEL` writes a contract from the columns that the model has

### Changed
- phlo: a database table that an export fills is called `<export>` when the output has the export's name, in place of `<export>_<output>`
