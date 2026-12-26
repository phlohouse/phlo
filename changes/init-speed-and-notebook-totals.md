### Fixed
- phlo: `phlo init` checks only the candidate package name with
  `importlib.metadata.distribution` instead of reading metadata for every
  installed distribution.
- phlo-api: notebook table previews serialize finite whole-number `Decimal`
  values (such as DuckDB `sum()` results with polars installed) as JSON numbers
  instead of text.
