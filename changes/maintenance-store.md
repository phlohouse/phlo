### Fixed

- `phlo operations maintenance` uses the table store the project selects and shows its name. It used to look for Iceberg by name. With a store that does not plan maintenance, such as DuckLake or Delta, it says so.
