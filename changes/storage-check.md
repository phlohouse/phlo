### Fixed
- phlo-iceberg: checking what old versions a table would lose says that their size is not known, instead of 0
- phlo: `phlo storage` and `phlo retention` work in this process on a stack without containers
- phlo: `phlo storage tidy` takes a table's name without its schema when only one table has that name
