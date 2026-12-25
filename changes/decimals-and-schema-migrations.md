### Changed

- phlo-iceberg: a `Decimal` field becomes a real decimal column, `decimal(38, 9)` or the precision and scale that the field sets. It used to become a floating-point column, which rounds amounts. A table created before keeps its column, and a load says that the types differ: load into a new table, or declare the field as `float`.

### Fixed

- phlo-iceberg: a `Decimal` field accepts decimal, whole and floating-point values that fit without losing a digit. Decimal values used to be refused.
- `phlo migrate schema plan` calls a type change safe only when Iceberg can make it, and says what to do otherwise. Changes such as a date to a timestamp were called safe and then failed.
- `phlo migrate schema apply` refuses to add a required column to an Iceberg table that has rows. It used to add the column as optional without a word.
- phlo-iceberg: a schema migration can widen a decimal column.
