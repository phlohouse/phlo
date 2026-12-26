### Changed
- phlo-delta, phlo-clickhouse, phlo-ducklake: a `Decimal` field becomes a real decimal
  column, `decimal(38, 9)` or the precision and scale that the field sets, as in Iceberg. It
  used to become a floating-point column, which rounds amounts. A table created before keeps
  its column: load into a new table, or declare the field as `float`

### Fixed
- phlo-delta, phlo-clickhouse: a number with more digits than its decimal column has is
  refused. It was rounded before
- phlo-delta: `phlo migrate schema` can add decimal columns
- phlo-dlt, phlo-pandera: a `Decimal` field accepts fractions, and whole and floating-point
  numbers that fit its column. The contract check refused every value with decimals unless the
  field set a scale
