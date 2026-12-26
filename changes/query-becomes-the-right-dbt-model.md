### Fixed
- phlo-dbt: "Make it a table" no longer turns a `WITH` into the `ref()` of a model with the same
  name, prefers a source whose schema matches over a model with the table's name, keeps quoted table
  names, and keeps `{{` in a text as text
- phlo try: say what is wrong without a Python traceback when the run cannot start, such as with
  `--partition` for a model that has no partitions
