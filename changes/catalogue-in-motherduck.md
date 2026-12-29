### Added
- phlo: `phlo storage use motherduck` moves the catalogue of a puddle or a pond
  to MotherDuck with the history of its tables, and `--back` brings it back.
  The files stay in your bucket and DuckDB still works on your machine.
  Observatory's Storage page does the same with **Use MotherDuck**
- phlo: `phlo connect` gives the recipes for a lakehouse whose catalogue is in
  MotherDuck, and `phlo storage show` says that it is there

### Fixed
- phlo-duckdb: queries read tables whose files are in a bucket over HTTPS, such
  as Cloudflare R2. DuckDB was not allowed to read the computer's certificates
